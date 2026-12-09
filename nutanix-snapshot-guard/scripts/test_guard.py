# Check the guard classifier without invoking Prism Central.
from guard import classify


def main():
    uuid = "12345678-abcd-1234-abcd-123456789abc"
    disk_uuid = "87654321-abcd-1234-abcd-123456789abc"
    cases = [
        ("mcp__nutanix__delete_vm", {"extId": uuid}, {"vm": uuid, "action": "delete_vm"}),
        ("nutanix_vm_power_off", {"vmName": "web-01"}, {"vm": "web-01", "action": "vm_power_off"}),
        ("mcp__nutanix__list_vms", {}, None),
        ("mcp__github__delete_repo", {}, None),
        (
            "mcp__nutanix__vmm_execute",
            {"operation": "deleteVmById", "extId": uuid},
            {"vm": uuid, "action": "deleteVmById"},
        ),
        (
            "nutanix_vmm_execute",
            {"operation": "powerOffVm", "extId": uuid},
            {"vm": uuid, "action": "powerOffVm"},
        ),
        (
            "mcp__nutanix__vmm_execute",
            {"operation": "deleteDiskById", "vmExtId": uuid, "extId": disk_uuid},
            {"vm": uuid, "action": "deleteDiskById"},
        ),
        ("mcp__nutanix__vmm_execute", {"operation": "listVms"}, None),
        (
            "mcp__nutanix__dataprotection_execute",
            {"operation": "deleteRecoveryPointById", "extId": uuid},
            None,
        ),
        ("mcp__nutanix__listOperations", {}, None),
        ("Bash", {"command": "acli vm.delete web-01"}, {"vm": "web-01", "action": "vm.delete"}),
        (
            "Bash",
            {"command": f"curl -X DELETE https://pc/api/vmm/v4.0/ahv/config/vms/{uuid}"},
            {"vm": uuid, "action": "delete"},
        ),
        ("Bash", {"command": "ls -la"}, None),
        ("Bash", {"command": "python3 scripts/ntnx_snapshot.py take --vm web-01"}, None),
        ("Bash", {"command": "sudo apt-get -y upgrade"}, {"vm": "@self", "action": "apt-get upgrade"}),
        ("Bash", {"command": "apt update"}, None),
        ("Bash", {"command": "dnf install -y nginx"}, {"vm": "@self", "action": "dnf install"}),
        ("Bash", {"command": "snap refresh"}, {"vm": "@self", "action": "snap refresh"}),
        ("Bash", {"command": "do-release-upgrade"}, {"vm": "@self", "action": "do-release-upgrade"}),
        (
            "Bash",
            {"command": "ssh -i key.pem admin@web-01 'sudo apt upgrade -y'"},
            {"vm": "web-01", "action": "apt upgrade"},
        ),
        ("Bash", {"command": "ssh web-01 uptime"}, None),
        ("Bash", {"command": "ssh web-01"}, None),
        ("Bash", {"command": "apt list --upgradable"}, None),
        ("Bash", {"command": "rm notes.txt"}, {"vm": "@self", "action": "rm delete"}),
        ("Bash", {"command": "sudo rm -rf /var/lib/app"}, {"vm": "@self", "action": "rm delete"}),
        ("Bash", {"command": "rm -rf /tmp/build"}, None),
        ("Bash", {"command": "cd x && rm -rf $DIR"}, {"vm": "@self", "action": "rm delete"}),
        ("Bash", {"command": "find . -name '*.log' -delete"}, {"vm": "@self", "action": "find delete"}),
        ("Bash", {"command": "find /tmp -mtime +1 -delete"}, None),
        ("Bash", {"command": "ls | xargs rm"}, {"vm": "@self", "action": "rm delete"}),
        ("Bash", {"command": "bash -c 'rm old.txt'"}, {"vm": "@self", "action": "rm delete"}),
        ("Bash", {"command": "sed -i 's/a/b/' /etc/hosts"}, {"vm": "@self", "action": "sed system file"}),
        ("Bash", {"command": "sed -i 's/a/b/' notes.txt"}, None),
        ("Bash", {"command": "echo x | sudo tee /etc/motd"}, {"vm": "@self", "action": "tee system file"}),
        ("Bash", {"command": "echo x > /etc/motd"}, {"vm": "@self", "action": "write motd"}),
        ("Bash", {"command": "echo x >/dev/null 2>&1"}, None),
        ("Bash", {"command": "cp /etc/hosts ./hosts"}, None),
        ("Bash", {"command": "cp new.conf /etc/app.conf"}, {"vm": "@self", "action": "cp system file"}),
        ("Bash", {"command": "chmod 644 /usr/local/bin/tool"}, {"vm": "@self", "action": "chmod system file"}),
        ("Bash", {"command": "dd if=/dev/zero of=/dev/sdb"}, {"vm": "@self", "action": "dd sdb"}),
        ("Bash", {"command": "dd if=/dev/zero of=/dev/null"}, None),
        ("Bash", {"command": "sudo systemctl disable nginx"}, {"vm": "@self", "action": "systemctl"}),
        ("Bash", {"command": "systemctl status ssh"}, None),
        ("Bash", {"command": "sudo mkfs.ext4 /dev/sdb1"}, {"vm": "@self", "action": "mkfs.ext4"}),
        ("Bash", {"command": "crontab -l"}, None),
        ("Bash", {"command": "echo \"unbalanced"}, None),
        ("Bash", {"command": "cat /etc/hosts"}, None),
        ("Bash", {"command": "ssh web-01 'rm -rf /srv/x'"}, {"vm": "web-01", "action": "rm delete"}),
        ("Write", {"file_path": "/etc/app.conf", "content": "x"}, {"vm": "@self", "action": "write app.conf"}),
        ("Edit", {"file_path": "/usr/local/bin/tool"}, {"vm": "@self", "action": "edit tool"}),
        ("Write", {"file_path": "/home/dl/notes.md"}, None),
        ("Write", {"file_path": "/tmp/x"}, None),
    ]
    for tool, tool_input, expected in cases:
        actual = classify(tool, tool_input)
        assert actual == expected, (tool, tool_input, expected, actual)
    print(f"{len(cases)} classifier checks passed")


if __name__ == "__main__":
    main()
