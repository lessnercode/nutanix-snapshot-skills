---
name: nutanix-snapshot-guard
description: Install or configure the Lab 06 hook that snapshots an AHV VM before destructive Claude Code or OpenCode tool calls.
---
<!-- Shared hook installation for Lab 06. -->

# Nutanix snapshot guard

The guard takes a recovery point before a destructive Nutanix VM tool call, then allows the call. For Nutanix MCP `<namespace>_execute` tools, the guard checks the `operation` argument only in namespaces containing `vmm`, such as `vmm_execute` with `powerOffVm`. For MCP servers with one tool per action, it checks the tool name. Both checks match delete, remove, power off, shutdown, reboot, reset, update, disk, detach, migrate, revert, or restore regardless of case. Discovery tools are exempt. Shell detection covers `acli vm.delete`, `vm.off`, `vm.shutdown`, `vm.reboot`, `vm.disk_delete`, `vm.update`, `vm.disk_update`, and HTTP DELETE, PUT, or POST to VMM VM paths. The snapshot script's own commands are exempt.

The guard also covers software updates and package changes made with `apt`, `apt-get`, `dnf`, `yum`, `zypper`, `snap`, `do-release-upgrade`, `unattended-upgrade`, and `unattended-upgrades`. APT index refreshes (`apt update` and `apt-get update`) are exempt. Over `ssh`, the same shell rules apply and the SSH hostname identifies the VM to snapshot. For local package commands, the guard uses `NTNX_SELF_VM` if set. Otherwise, it checks the DMI system vendor, then uses the product UUID on Nutanix hosts or the hostname if the UUID is unavailable. The guard allows the command if it cannot read the vendor or the vendor does not contain `Nutanix`.

The guard also protects the VM the agent itself runs on. When that host is a Nutanix VM, it takes a recovery point before:

- **File deletes:** `rm`, `rmdir`, `unlink`, `shred`, `find -delete` or `find -exec rm`, including through `sudo`, `xargs` and `bash -c`. Deletes that only touch `/tmp` or `/var/tmp` are exempt.
- **System file changes:** writes, edits, moves, copies, `chmod`/`chown`, `sed -i`, `tee` or `>` redirects under `/etc`, `/usr`, `/bin`, `/sbin`, `/lib*`, `/boot`, `/opt`, `/var`, `/root`, `/proc` and `/sys`, plus the Write, Edit, MultiEdit and NotebookEdit tools on those paths. `/var/tmp` is exempt.
- **System administration:** `systemctl enable|disable|mask|unmask|set-default`, `sysctl -w`, user and group changes, `passwd`, `crontab -r`, `mkfs*`, `dd of=<device or system path>`, `wipefs`, `fdisk`, `parted`, `lvremove`, `update-grub`.

To avoid one snapshot per command, the guard reuses a snapshot it took for the same host VM within the last `NTNX_SELF_SNAPSHOT_MINUTES` minutes (default `10`; `0` snapshots every time). A failed snapshot is never reused. If the host VM cannot be found, these commands are blocked and the message asks you to set `NTNX_SELF_VM`. The check is a pattern match on the command text: shell variables, `cd` followed by a relative path, scripts that delete files internally and commands the list does not name are not detected. For these checks, add `Bash`, `Write` and `Edit` to the hook matcher.

Install `nutanix-snapshot` beside the guard or set `NTNX_SNAPSHOT_SCRIPT` to its Python entry point. Configure the environment in the [snapshot skill](../nutanix-snapshot/SKILL.md). The guard blocks the call if it cannot confirm the target VM (including a "not found" result, exit `3`) or if snapshot creation fails. Set `NTNX_GUARD_FAIL_OPEN=1` to allow calls after those failures, including missing environment configuration.

| Variable | Value |
| --- | --- |
| `NTNX_SELF_VM` | Optional VM name or extId for the host running the guard. Takes precedence over local VM detection. Set it when the product UUID is unreadable (non-root) and the hostname is not the VM name. |
| `NTNX_SELF_SNAPSHOT_MINUTES` | Window in which a host VM snapshot is reused. Defaults to `10`. |

The hook is a client-side safety net. Attendees can edit or remove it. The API key's role (RBAC) controls which actions Prism Central permits, including deletion.

## Claude Code

From the repository root, copy the skills into the project's Claude Code skills directory.

```sh
mkdir -p .claude/skills
cp -R lab06/skills/nutanix-snapshot lab06/skills/nutanix-snapshot-guard .claude/skills/
```

Merge this block into the project's `.claude/settings.json`. The same block is in `claude-code/settings.example.json`.

```json
{
  "hooks": {
    "PreToolUse": [
      {
        "matcher": "Bash|Write|Edit|MultiEdit|NotebookEdit|mcp__.*",
        "hooks": [
          {
            "type": "command",
            "command": "python3 \"$CLAUDE_PROJECT_DIR/.claude/skills/nutanix-snapshot-guard/scripts/guard.py\"",
            "timeout": 240
          }
        ]
      }
    ]
  }
}
```

## OpenCode

This is a plugin for OpenCode 2, which does not run version 1 plugins. The `tool.execute.before` plugin that used to be here no longer applies.

From the repository root, copy the skills and the plugin. A global install protects every project that uses your Nutanix MCP server.

```sh
mkdir -p ~/.config/opencode/skills ~/.config/opencode/plugins
cp -R nutanix-snapshot nutanix-snapshot-guard ~/.config/opencode/skills/
cp -R nutanix-snapshot-guard/opencode/nutanix-snapshot-guard ~/.config/opencode/plugins/
```

The plugin passes every tool call whose name starts with `nutanix` or `ntnx` (OpenCode names MCP tools `<server>_<tool>`, such as `nutanix_vmm_execute`), and the `bash`, `write`, `edit`, `multiedit` and `patch` tools, to `guard.py`, and blocks the call unless the guard exits `0`. Shell and file calls only snapshot for the host-VM rules above.

- It uses `NTNX_GUARD_SCRIPT` if set. Otherwise it looks for the guard under `~/.config/opencode/skills`, `~/.claude/skills`, then `.opencode/skills` and `.claude/skills` in OpenCode's working directory. If it finds none, it blocks Nutanix calls.
- The plugin runs inside OpenCode's background service, so the `NTNX_*` variables must be in that service's environment, not only in your shell. In our lab a small launcher script read them from the MCP server's `.env`.
- Set `NTNX_GUARD_LOG` to a file path to log each checked call.
- Run `opencode plugin list` to confirm it loaded.

Testing status: on OpenCode 2.4.2 a plugin of this design loaded, checked MCP calls, and a snapshot was taken before a delete attempt made through a helper tool. That version used a fixed guard path. The path search in this file was tested only against a stand-in guard script, and blocking with the real guard on OpenCode has not been tested.
