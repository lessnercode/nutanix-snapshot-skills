# Gate destructive Nutanix VM tool calls on a recovery point.
import json
import os
from pathlib import Path
import re
import shlex
import socket
import subprocess
import sys
import time
from urllib.parse import urlsplit


DESTRUCTIVE = re.compile(r"delete|remove|power_off|poweroff|shutdown|reboot|reset|update|disk|detach|migrate|revert|restore", re.I)
ACLI = re.compile(r"vm\.(?:delete|off|shutdown|reboot|disk_delete|update|disk_update)")
VM_PATH = re.compile(r"/vms/([0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12})(?:/|$)", re.I)
VM_KEYS = ("vmExtId", "vm_ext_id", "vmId", "vm_id", "extId", "uuid", "name", "vmName", "vm_name", "vm")
WRITE_METHODS = {"DELETE", "PUT", "POST"}
APT_ACTIONS = {"upgrade", "dist-upgrade", "full-upgrade", "install", "remove", "purge", "autoremove"}
RPM_ACTIONS = {"update", "upgrade", "install", "remove", "erase", "distro-sync", "downgrade"}
PACKAGE_ACTIONS = {
    "apt": APT_ACTIONS,
    "apt-get": APT_ACTIONS,
    "dnf": RPM_ACTIONS,
    "yum": RPM_ACTIONS,
    "zypper": {"update", "up", "dist-upgrade", "dup", "install", "in", "remove", "rm", "patch"},
    "snap": {"refresh", "install", "remove"},
}
OS_UPGRADERS = {"do-release-upgrade", "unattended-upgrade", "unattended-upgrades"}
SYSTEM_DIRS = ("/etc", "/usr", "/bin", "/sbin", "/lib", "/lib32", "/lib64", "/boot", "/opt", "/var", "/root", "/proc", "/sys")
SCRATCH_DIRS = ("/tmp", "/var/tmp")
DELETE_COMMANDS = {"rm", "rmdir", "unlink", "shred"}
# Commands that change every path they are given, and commands that only change the last one.
CHANGE_ANY = {"mv", "chmod", "chown", "chgrp", "touch", "tee", "truncate", "patch", "mkdir"}
CHANGE_LAST = {"cp", "install", "ln", "rsync"}
# System changes with no file argument. None means any use of the command.
SYSTEM_COMMANDS = {
    "systemctl": {"enable", "disable", "mask", "unmask", "set-default"},
    "crontab": None, "useradd": None, "userdel": None, "usermod": None, "groupadd": None, "groupdel": None,
    "groupmod": None, "passwd": None, "chpasswd": None, "wipefs": None, "fdisk": None, "parted": None,
    "sgdisk": None, "sfdisk": None, "lvremove": None, "vgremove": None, "lvreduce": None, "update-grub": None,
    "grub-install": None, "rmmod": None,
}
WRAPPERS = {"sudo", "doas", "env", "nice", "nohup", "time", "command", "exec", "ionice", "stdbuf", "timeout"}
WRAPPER_VALUE_OPTIONS = {"-u", "-g", "-h", "-p", "-C", "-D", "-R", "-T", "-U", "-n", "-s", "-k"}
SSH_VALUE_OPTIONS = {"-i", "-p", "-l", "-o", "-J", "-F", "-b", "-c", "-E", "-L", "-R", "-D", "-W", "-S", "-m", "-e"}


def under(path, roots):
    return any(path == root or path.startswith(root + "/") for root in roots)


def is_system_path(path):
    if not isinstance(path, str) or not path or path.startswith(("$", "`")):
        return False
    path = os.path.normpath(os.path.join(os.getcwd(), os.path.expanduser(path)))
    return under(path, SYSTEM_DIRS) and not under(path, SCRATCH_DIRS)


def only_scratch(paths):
    paths = [os.path.normpath(os.path.join(os.getcwd(), os.path.expanduser(p))) for p in paths]
    return bool(paths) and all(not p.startswith(("$", "`")) and under(p, SCRATCH_DIRS) for p in paths)


def short(path):
    return os.path.basename(str(path).rstrip("/")) or "root"


def file_action(words):
    """Local file deletes and system changes. They apply to the VM running the agent."""
    for position, word in enumerate(words):
        target = None
        if word.startswith(">") and not word.startswith(">&"):
            target = word.lstrip(">") or (words[position + 1] if position + 1 < len(words) else None)
        if target and is_system_path(target):
            return {"vm": "@self", "action": f"write {short(target)}"}
    index = 0
    while index < len(words):
        word = words[index]
        executable = word.rsplit("/", 1)[-1]
        if re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*=.*", word):
            index += 1
        elif executable in WRAPPERS:
            index += 1
            while index < len(words) and words[index].startswith("-"):
                index += 2 if words[index] in WRAPPER_VALUE_OPTIONS else 1
        else:
            break
    if index >= len(words):
        return None
    executable = words[index].rsplit("/", 1)[-1]
    args = words[index + 1:]
    operands = [arg for arg in args if not arg.startswith("-")]
    if executable in {"bash", "sh", "zsh", "dash"} and "-c" in args[:-1]:
        return classify_shell(args[args.index("-c") + 1])
    if executable == "xargs":
        return file_action([arg for arg in args if not arg.startswith("-")])
    if executable == "find":
        roots = []
        for arg in args:
            if arg.startswith(("-", "(", "!")):
                break
            roots.append(arg)
        deleting = "-delete" in args or any(
            flag in args and args[args.index(flag) + 1:][:1] == ["rm"] for flag in ("-exec", "-execdir", "-ok")
        )
        if deleting and not only_scratch(roots or ["."]):
            return {"vm": "@self", "action": "find delete"}
        return None
    if executable in DELETE_COMMANDS:
        if only_scratch(operands):
            return None
        return {"vm": "@self", "action": f"{executable} delete"}
    if executable in CHANGE_ANY and any(is_system_path(arg) for arg in operands):
        return {"vm": "@self", "action": f"{executable} system file"}
    if executable in CHANGE_LAST and operands and is_system_path(operands[-1]):
        return {"vm": "@self", "action": f"{executable} system file"}
    if executable == "sed" and any(
        arg == "--in-place" or arg.startswith("--in-place=") or re.fullmatch(r"-[a-zA-Z]*i[a-zA-Z.]*", arg) for arg in args
    ) and any(is_system_path(arg) for arg in operands):
        return {"vm": "@self", "action": "sed system file"}
    if executable == "dd":
        for arg in args:
            if arg.startswith("of="):
                out = arg[3:]
                if is_system_path(out) or re.match(r"/dev/(?!null$|zero$|tty$|std|fd/)", out):
                    return {"vm": "@self", "action": f"dd {short(out)}"}
    if executable.startswith("mkfs"):
        return {"vm": "@self", "action": executable}
    if executable == "sysctl" and any(arg == "-w" or "=" in arg for arg in args):
        return {"vm": "@self", "action": "sysctl write"}
    if executable in SYSTEM_COMMANDS:
        subcommands = SYSTEM_COMMANDS[executable]
        if executable == "crontab" and "-r" not in args:
            return None
        if subcommands is None or (operands and operands[0] in subcommands):
            return {"vm": "@self", "action": executable}
    return None


def shell_action(words):
    for index, word in enumerate(words):
        executable = word.rsplit("/", 1)[-1]
        args = words[index + 1:]
        if executable == "ntnx_snapshot.py":
            return None
        if re.fullmatch(r"python(?:3(?:\.\d+)?)?", executable):
            script = next((arg for arg in args if not arg.startswith("-")), "")
            if script.rsplit("/", 1)[-1] == "ntnx_snapshot.py":
                return None
        if executable == "ssh":
            ssh_args = iter(args)
            for arg in ssh_args:
                if arg in SSH_VALUE_OPTIONS:
                    next(ssh_args, None)
                elif not arg.startswith("-"):
                    action = classify_shell(" ".join(ssh_args))
                    if action:
                        action["vm"] = arg.rsplit("@", 1)[-1]
                    return action
            return None
        if executable in PACKAGE_ACTIONS:
            subcommand = next((arg for arg in args if not arg.startswith("-")), None)
            if subcommand in PACKAGE_ACTIONS[executable]:
                return {"vm": "@self", "action": f"{executable} {subcommand}"}
        if executable in OS_UPGRADERS:
            return {"vm": "@self", "action": executable}
        if executable == "acli" and args and ACLI.fullmatch(args[0]):
            return {"vm": args[1] if len(args) > 1 else None, "action": args[0]}
        if executable not in {"curl", "http", "https"}:
            continue
        method = None
        implied = None
        for position, arg in enumerate(args):
            if arg in {"-X", "--request"}:
                method = args[position + 1] if position + 1 < len(args) else None
            elif arg.startswith(("-X", "--request=")):
                method = arg[2:] if arg.startswith("-X") else arg.split("=", 1)[1]
            elif executable != "curl" and position == 0:
                method = arg
            elif arg in {"-T", "--upload-file"} or arg.startswith("--upload-file="):
                implied = "PUT"
            elif arg.startswith(("-d", "--data", "--json")) and implied is None:
                implied = "POST"
        method = (method or implied or "").upper()
        if method in WRITE_METHODS:
            for arg in args:
                path = urlsplit(arg).path
                if "/vmm/" in path and "/vms/" in path:
                    match = VM_PATH.search(path)
                    return {"vm": match[1] if match else None, "action": method.lower()}
    return file_action(words)


def classify_shell(command):
    lexer = shlex.shlex(command, posix=True, punctuation_chars=";&|()\n")
    lexer.whitespace = " \t\r"
    lexer.whitespace_split = True
    words = []
    for word in lexer:
        if word and all(char in ";&|()\n" for char in word):
            action = shell_action(words)
            if action:
                return action
            words = []
        else:
            words.append(word)
    return shell_action(words)


def classify(tool, tool_input):
    tool = tool.lower()
    if tool == "bash":
        try:
            return classify_shell(tool_input.get("command", ""))
        except ValueError:
            # Unbalanced quotes. The shell will reject the command, so there is nothing to protect yet.
            return None
    if tool in {"write", "edit", "multiedit", "notebookedit", "patch"}:
        path = tool_input.get("file_path") or tool_input.get("filePath") or tool_input.get("notebook_path")
        if is_system_path(path):
            return {"vm": "@self", "action": f"{tool} {short(path)}"}
        return None

    if tool.startswith("mcp__"):
        parts = tool.split("__", 2)
        if len(parts) != 3 or not re.search(r"nutanix|ntnx", parts[1]):
            return None
        operation = parts[2]
    else:
        match = re.match(r".*?(?:nutanix|ntnx)[^_]*_(.+)", tool)
        if not match:
            return None
        operation = match[1]
    if operation.endswith("_execute"):
        namespace = operation[:-len("_execute")]
        if "vmm" not in namespace:
            return None
        operation = tool_input.get("operation")
        if not isinstance(operation, str):
            return None
    if DESTRUCTIVE.search(operation):
        vm = next((tool_input[key] for key in VM_KEYS if key in tool_input), None)
        return {"vm": vm, "action": operation}
    return None


def self_vm():
    configured = os.getenv("NTNX_SELF_VM")
    if configured:
        return configured
    dmi = Path("/sys/class/dmi/id")
    try:
        if "nutanix" not in (dmi / "sys_vendor").read_text().lower():
            return None
    except (OSError, UnicodeError):
        return None
    # ponytail: AHV SMBIOS UUID == VM extId assumed; set NTNX_SELF_VM in the sandbox template to skip the guess.
    try:
        product_uuid = (dmi / "product_uuid").read_text().strip().lower()
    except (OSError, UnicodeError):
        product_uuid = ""
    return product_uuid or socket.gethostname()


def stamp_path(vm):
    cache = Path(os.getenv("XDG_CACHE_HOME") or Path.home() / ".cache")
    return cache / "ntnx-snapshot-guard" / (re.sub(r"[^A-Za-z0-9._-]+", "_", vm) + ".stamp")


def recent_snapshot(vm):
    """Minutes since the guard last snapshotted this host VM, if inside the reuse window."""
    try:
        window = float(os.getenv("NTNX_SELF_SNAPSHOT_MINUTES", "10"))
        age = (time.time() - stamp_path(vm).stat().st_mtime) / 60
    except (OSError, ValueError):
        return None
    return round(age) if 0 <= age < window else None


def mark_snapshot(vm):
    try:
        path = stamp_path(vm)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.touch()
    except OSError:
        pass  # Only costs an extra snapshot next time.


def main():
    try:
        payload = json.load(sys.stdin)
        action = classify(
            payload.get("tool", payload.get("tool_name")),
            payload.get("input", payload.get("tool_input", {})),
        )
        if not action:
            return 0
        vm = action["vm"]
        local = vm == "@self"
        if local:
            vm = self_vm()
            if vm is None:
                return 0
            recent = recent_snapshot(vm)
            if recent is not None:
                print(f"Recovery point for {vm} taken {recent} min ago; reusing it before {action['action']}.", file=sys.stderr)
                return 0
        if not isinstance(vm, str) or not vm.strip():
            raise ValueError("Could not identify the VM targeted by the destructive action")
        default_script = Path(__file__).resolve().parents[2] / "nutanix-snapshot/scripts/ntnx_snapshot.py"
        script = os.getenv("NTNX_SNAPSHOT_SCRIPT") or str(default_script)
        command = [sys.executable, script]
        resolved = subprocess.run(command + ["resolve", "--vm", vm], capture_output=True, text=True)
        if resolved.returncode == 3:
            # "Not found" can also mean a wrong API version or path, so never allow it.
            hint = " Set NTNX_SELF_VM to this VM's name or extId." if local else ""
            raise RuntimeError(f"Could not confirm target VM {vm!r}: the VM lookup returned not found.{hint}")
        if resolved.returncode:
            raise RuntimeError(resolved.stderr.strip() or f"resolve exited {resolved.returncode}")
        vm_id = json.loads(resolved.stdout)["extId"]
        taken = subprocess.run(
            command + ["take", "--vm", vm_id, "--reason", action["action"]],
            capture_output=True, text=True,
        )
        if taken.returncode:
            raise RuntimeError(taken.stderr.strip() or f"take exited {taken.returncode}")
        if local:
            mark_snapshot(vm)
        print(f"Recovery point taken for {vm} before {action['action']}.", file=sys.stderr)
        return 0
    except (AttributeError, KeyError, OSError, TypeError, ValueError, RuntimeError) as error:
        if os.getenv("NTNX_GUARD_FAIL_OPEN") == "1":
            print(f"Snapshot guard allowing action after failure: {error}", file=sys.stderr)
            return 0
        print(f"Snapshot guard blocked action: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
