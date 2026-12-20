"""No installer side effects: the operator owns services and Android authorization."""

import os
import platform
import re
import shutil
import time
from pathlib import Path


def mobilecli(default="mobilecli"):
    chosen = os.environ.get("MOBILECLI_BIN")
    if chosen:
        return chosen
    entry = Path(shutil.which(default) or default)
    if (
        entry.is_absolute()
        and entry.resolve().name == "index.js"
        and entry.resolve().parent.name == "mobilecli"
    ):
        arch = {"x86_64": "amd64", "aarch64": "arm64"}.get(platform.machine())
        name = f"mobilecli-linux-{arch}"
        native = entry.resolve().parents[1] / "@mobilenext" / name / name
        if native.is_file() and os.access(native, os.X_OK):
            return str(native)
    return str(entry)


def doctor(default="mobilecli"):
    binary = mobilecli(default)
    needs = {"adb": "adb", "waydroid": "waydroid", "mobilecli": binary}
    path = shutil.which(binary)
    if path:
        with open(path, "rb") as f:
            if b"node" in f.read(48) and Path(path).resolve().suffix == ".js":
                needs["node"] = "node"
    return {
        "missing": [name for name, cmd in needs.items() if not shutil.which(cmd)],
        "optional": {k: bool(shutil.which(k)) for k in ("systemctl", "weston")},
        "device": "not_checked",
        "mobilecli": Path(binary).name,
    }


def units():
    return {
        "slack-mcp-display.service": """[Unit]
Description=Isolated display for Waydroid
[Service]
ExecStart=/usr/bin/weston --backend=headless --renderer=pixman --shell=kiosk-shell.so --width=780 --height=838 --socket=wayland-mcp --idle-time=0 --no-config
ExecStartPost=/bin/sh -ec 'for i in $(seq 1 100); do test -S %t/wayland-mcp && exit 0; sleep 0.1; done; exit 1'
Restart=on-failure
RestartSec=5
""",
        "slack-mcp-session.service": """[Unit]
Description=Waydroid user session for Slack
BindsTo=slack-mcp-display.service
After=slack-mcp-display.service
[Service]
Environment=WAYLAND_DISPLAY=wayland-mcp
ExecStart=/usr/bin/waydroid show-full-ui
Restart=on-failure
RestartSec=5
""",
    }


def ensure_session(run, *, rebuild=None, reserve=None):
    status = run("waydroid", "status")
    if rebuild:
        unit = "slack-mcp-session.service"
        if not all(
            re.search(rf"(?m)^{key}:[ \t]+{value}[ \t]*$", status)
            for key, value in (
                ("Session", "RUNNING"),
                ("Container", "RUNNING"),
                ("Wayland display", "wayland-mcp"),
                ("IP address", re.escape(rebuild)),
            )
        ):
            raise ValueError("not the dedicated session")
        run("systemctl", "--user", "is-active", unit)
        reserve()
        run("waydroid", "session", "stop")
        if not re.search(r"Session:\s*STOPPED", run("waydroid", "status")):
            raise ValueError("session did not stop")
        run("systemctl", "--user", "restart", "--no-block", unit)
    elif re.search(r"Session:\s*RUNNING", status):
        return True
    elif not re.search(r"Session:\s*STOPPED", status):
        raise ValueError("unknown session state")
    else:
        run("systemctl", "--user", "start", "--no-block", "slack-mcp-session.service")
    for _ in range(40):
        time.sleep(1)
        status = run("waydroid", "status")
        if re.search(r"Session:\s*RUNNING", status) and re.search(
            r"IP address:\s*[0-9]", status
        ):
            return
    raise ValueError("session start timed out")
