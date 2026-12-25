import os
import re
import subprocess
import time
from pathlib import Path


KNOWN_HOSTS = Path.home() / ".ssh" / "sensor_recovery_known_hosts"


def run_command(*args):
    return subprocess.check_output(
        args,
        text=True,
        timeout=30,
    ).strip()


def get_terraform_output(name):
    return run_command(
        "terraform",
        "-chdir=terraform",
        "output",
        "-raw",
        name,
    )


def get_host_key(server_id):
    for attempt in range(1, 31):
        print(f"Waiting for SSH host key: attempt {attempt}/30",
              flush=True)

        console = run_command(
            "openstack",
            "console",
            "log",
            "show",
            server_id,
        )

        blocks = re.findall(
            r"-----BEGIN SSH HOST KEY KEYS-----"
            r"(.*?)"
            r"-----END SSH HOST KEY KEYS-----",
            console,
            re.DOTALL,
        )

        fingerprints = re.findall(
            r"256 (SHA256:[A-Za-z0-9+/]+) .*?\(ED25519\)",
            console,
        )

        if blocks and fingerprints:
            match = re.search(
                r"^ssh-ed25519\s+([A-Za-z0-9+/=]+)",
                blocks[-1],
                re.MULTILINE,
            )

            if match:
                key = f"ssh-ed25519 {match.group(1)}"

                result = subprocess.run(
                    ["ssh-keygen", "-lf", "-"],
                    input=key + "\n",
                    text=True,
                    capture_output=True,
                    check=True,
                )

                fingerprint = result.stdout.split()[1]

                if fingerprint != fingerprints[-1]:
                    raise RuntimeError("SSH fingerprint mismatch")

                print(f"Verified fingerprint: {fingerprint}")
                return key

        time.sleep(10)

    raise RuntimeError("SSH host key not found in OpenStack console")


def main():
    server_id = get_terraform_output("server_id")
    server_ip = get_terraform_output("server_ip")

    print(f"Server ID: {server_id}")
    print(f"Server IP: {server_ip}")

    host_key = get_host_key(server_id)

    KNOWN_HOSTS.parent.mkdir(mode=0o700, exist_ok=True)

    temporary_file = KNOWN_HOSTS.with_suffix(".tmp")

    temporary_file.write_text(
        f"{server_ip} {host_key}\n",
        encoding="utf-8",
    )

    temporary_file.chmod(0o600)
    os.replace(temporary_file, KNOWN_HOSTS)

    print("SSH known_hosts successfully updated")

    print("\n" + "=" * 70)
    print("JENKINS APPLICATION AGENT")
    print("=" * 70)
    print(f"Host: {server_ip}")
    print(f"Server ID: {server_id}")
    print("\nSSH Host Key for Jenkins:")
    print(host_key)
    print("=" * 70 + "\n")


if __name__ == "__main__":
    main()