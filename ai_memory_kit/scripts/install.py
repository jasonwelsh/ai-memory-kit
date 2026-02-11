#!/usr/bin/env python3
"""
AI Memory Kit — Installer

Sets up everything:
1. Creates data directory (~/.ai_memory_kit/)
2. Registers MCP server with Claude Code (settings.json)
3. Installs boot-time tasks (Task Scheduler / cron / launchd)
4. Verifies the installation

Usage:
    pip install ai-memory-kit
    ai-memory-install                     # Full auto install
    ai-memory-install --no-boot           # Skip boot tasks
    ai-memory-install --uninstall         # Remove everything
"""

import json
import os
import platform
import subprocess
import sys
from pathlib import Path
import argparse
import shutil


def get_python_path() -> str:
    """Get the full path to the current Python interpreter."""
    return sys.executable


def get_package_dir() -> Path:
    """Get the directory where this package is installed."""
    return Path(__file__).parent.parent


# ---------------------------------------------------------------------------
# MCP Server Registration
# ---------------------------------------------------------------------------

def get_claude_settings_path() -> Path:
    """Find Claude Code settings.json."""
    home = Path.home()
    return home / ".claude" / "settings.json"


def register_mcp_server(server_name="ai-memory", data_dir=None):
    """Register the MCP memory server in Claude Code settings.json."""
    settings_path = get_claude_settings_path()
    settings_path.parent.mkdir(parents=True, exist_ok=True)

    # Load existing settings
    settings = {}
    if settings_path.exists():
        try:
            with open(settings_path, "r", encoding="utf-8") as f:
                settings = json.load(f)
        except (json.JSONDecodeError, IOError):
            pass

    # Build server config
    server_script = str(get_package_dir() / "server.py")
    server_args = [server_script]
    if data_dir:
        server_args.extend(["--data", str(data_dir)])
    server_args.extend(["--name", server_name])

    mcp_config = {
        "command": get_python_path(),
        "args": server_args,
    }

    # Register
    settings.setdefault("mcpServers", {})[server_name] = mcp_config

    with open(settings_path, "w", encoding="utf-8") as f:
        json.dump(settings, f, indent=2)

    print(f"  [OK] MCP server '{server_name}' registered in {settings_path}")
    return True


def unregister_mcp_server(server_name="ai-memory"):
    """Remove the MCP server from Claude Code settings."""
    settings_path = get_claude_settings_path()
    if not settings_path.exists():
        return

    with open(settings_path, "r", encoding="utf-8") as f:
        settings = json.load(f)

    if server_name in settings.get("mcpServers", {}):
        del settings["mcpServers"][server_name]
        with open(settings_path, "w", encoding="utf-8") as f:
            json.dump(settings, f, indent=2)
        print(f"  [OK] MCP server '{server_name}' removed from settings")


# ---------------------------------------------------------------------------
# Boot Tasks — Windows (Task Scheduler)
# ---------------------------------------------------------------------------

def install_windows_tasks():
    """Register consolidation and boot launcher in Windows Task Scheduler."""
    python = get_python_path()
    pkg_dir = get_package_dir()

    tasks = [
        {
            "name": "AiMemoryConsolidate",
            "script": str(pkg_dir / "scripts" / "consolidate.py"),
            "delay": "PT5S",  # 5 second delay
        },
        {
            "name": "AiMemoryBootLauncher",
            "script": str(pkg_dir / "scripts" / "boot_launcher.py"),
            "delay": "PT30S",  # 30 second delay (waits for consolidation)
        },
    ]

    for task in tasks:
        cmd = (
            f'schtasks /create /tn "{task["name"]}" '
            f'/tr "\"{python}\" \"{task["script"]}\"" '
            f'/sc ONLOGON /delay {task["delay"]} /f '
            f'/rl LIMITED'
        )

        try:
            result = subprocess.run(
                ["powershell", "-Command", cmd],
                capture_output=True, text=True, timeout=30,
            )
            if result.returncode == 0:
                print(f"  [OK] Task '{task['name']}' registered (runs at login)")
            else:
                print(f"  [WARN] Failed to register '{task['name']}': {result.stderr.strip()}")
                print(f"         You may need to run as Administrator")
        except Exception as e:
            print(f"  [WARN] Could not register '{task['name']}': {e}")


def uninstall_windows_tasks():
    """Remove Task Scheduler entries."""
    for name in ["AiMemoryConsolidate", "AiMemoryBootLauncher"]:
        try:
            subprocess.run(
                ["powershell", "-Command", f'schtasks /delete /tn "{name}" /f'],
                capture_output=True, text=True, timeout=10,
            )
            print(f"  [OK] Removed task '{name}'")
        except Exception:
            pass


# ---------------------------------------------------------------------------
# Boot Tasks — macOS (launchd)
# ---------------------------------------------------------------------------

def install_macos_tasks():
    """Create launchd plist files for macOS."""
    python = get_python_path()
    pkg_dir = get_package_dir()
    agents_dir = Path.home() / "Library" / "LaunchAgents"
    agents_dir.mkdir(parents=True, exist_ok=True)

    tasks = [
        {
            "label": "com.ai-memory-kit.consolidate",
            "script": str(pkg_dir / "scripts" / "consolidate.py"),
        },
        {
            "label": "com.ai-memory-kit.boot-launcher",
            "script": str(pkg_dir / "scripts" / "boot_launcher.py"),
        },
    ]

    for task in tasks:
        plist_path = agents_dir / f"{task['label']}.plist"
        plist_content = f"""<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
    <key>Label</key>
    <string>{task['label']}</string>
    <key>ProgramArguments</key>
    <array>
        <string>{python}</string>
        <string>{task['script']}</string>
    </array>
    <key>RunAtLoad</key>
    <true/>
    <key>StandardOutPath</key>
    <string>{Path.home() / '.ai_memory_kit' / (task['label'] + '.log')}</string>
    <key>StandardErrorPath</key>
    <string>{Path.home() / '.ai_memory_kit' / (task['label'] + '.err')}</string>
</dict>
</plist>"""

        plist_path.write_text(plist_content)
        subprocess.run(["launchctl", "load", str(plist_path)], capture_output=True)
        print(f"  [OK] launchd agent '{task['label']}' installed")


def uninstall_macos_tasks():
    """Remove launchd agents."""
    agents_dir = Path.home() / "Library" / "LaunchAgents"
    for label in ["com.ai-memory-kit.consolidate", "com.ai-memory-kit.boot-launcher"]:
        plist = agents_dir / f"{label}.plist"
        if plist.exists():
            subprocess.run(["launchctl", "unload", str(plist)], capture_output=True)
            plist.unlink()
            print(f"  [OK] Removed launchd agent '{label}'")


# ---------------------------------------------------------------------------
# Boot Tasks — Linux (cron)
# ---------------------------------------------------------------------------

def install_linux_tasks():
    """Add cron entries for Linux."""
    python = get_python_path()
    pkg_dir = get_package_dir()

    consolidate_script = pkg_dir / "scripts" / "consolidate.py"
    launcher_script = pkg_dir / "scripts" / "boot_launcher.py"

    cron_entries = [
        f"@reboot sleep 5 && {python} {consolidate_script} >> ~/.ai_memory_kit/consolidation.log 2>&1",
        f"@reboot sleep 30 && {python} {launcher_script} >> ~/.ai_memory_kit/boot_launcher.log 2>&1",
    ]

    # Read existing crontab
    try:
        result = subprocess.run(["crontab", "-l"], capture_output=True, text=True)
        existing = result.stdout if result.returncode == 0 else ""
    except Exception:
        existing = ""

    # Add our entries if not already present
    marker = "# AI Memory Kit"
    if marker in existing:
        print("  [SKIP] Cron entries already exist")
        return

    new_crontab = existing.rstrip() + f"\n\n{marker}\n" + "\n".join(cron_entries) + "\n"

    try:
        proc = subprocess.Popen(["crontab", "-"], stdin=subprocess.PIPE, text=True)
        proc.communicate(input=new_crontab)
        print("  [OK] Cron entries installed (@reboot)")
    except Exception as e:
        print(f"  [WARN] Could not install cron entries: {e}")


def uninstall_linux_tasks():
    """Remove cron entries."""
    try:
        result = subprocess.run(["crontab", "-l"], capture_output=True, text=True)
        if result.returncode != 0:
            return

        lines = result.stdout.split("\n")
        marker = "# AI Memory Kit"
        in_block = False
        filtered = []
        for line in lines:
            if marker in line:
                in_block = True
                continue
            if in_block and line.startswith("@reboot") and "ai_memory_kit" in line:
                continue
            in_block = False
            filtered.append(line)

        proc = subprocess.Popen(["crontab", "-"], stdin=subprocess.PIPE, text=True)
        proc.communicate(input="\n".join(filtered))
        print("  [OK] Cron entries removed")
    except Exception:
        pass


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def main():
    parser = argparse.ArgumentParser(description="AI Memory Kit — Installer")
    parser.add_argument("--server-name", default="ai-memory",
                        help="MCP server name (default: ai-memory)")
    parser.add_argument("--data-dir", type=Path, default=None,
                        help="Data directory (default: ~/.ai_memory_kit/)")
    parser.add_argument("--no-boot", action="store_true",
                        help="Skip boot-time task installation")
    parser.add_argument("--uninstall", action="store_true",
                        help="Remove all AI Memory Kit components")
    args = parser.parse_args()

    system = platform.system()
    data_dir = args.data_dir or (Path.home() / ".ai_memory_kit")

    print()
    print("=" * 50)
    print("  AI Memory Kit — Installer")
    print("=" * 50)
    print(f"  Platform:    {system}")
    print(f"  Python:      {get_python_path()}")
    print(f"  Data dir:    {data_dir}")
    print(f"  Server name: {args.server_name}")
    print("=" * 50)
    print()

    if args.uninstall:
        print("[1/3] Removing MCP server registration...")
        unregister_mcp_server(args.server_name)

        print("[2/3] Removing boot tasks...")
        if system == "Windows":
            uninstall_windows_tasks()
        elif system == "Darwin":
            uninstall_macos_tasks()
        else:
            uninstall_linux_tasks()

        print("[3/3] Data directory preserved at:", data_dir)
        print("       (Delete manually if you want to remove all memories)")
        print()
        print("Uninstall complete. Restart Claude Code to take effect.")
        return

    # Install
    print("[1/4] Creating data directory...")
    data_dir.mkdir(parents=True, exist_ok=True)
    print(f"  [OK] {data_dir}")

    print("[2/4] Registering MCP server with Claude Code...")
    register_mcp_server(args.server_name, data_dir)

    print("[3/4] Installing boot-time tasks...")
    if args.no_boot:
        print("  [SKIP] --no-boot flag set")
    else:
        if system == "Windows":
            install_windows_tasks()
        elif system == "Darwin":
            install_macos_tasks()
        else:
            install_linux_tasks()

    print("[4/4] Verifying installation...")
    checks = [
        ("Data directory", data_dir.exists()),
        ("MCP settings", get_claude_settings_path().exists()),
        ("Server script", (get_package_dir() / "server.py").exists()),
        ("Consolidation script", (get_package_dir() / "scripts" / "consolidate.py").exists()),
        ("Boot launcher", (get_package_dir() / "scripts" / "boot_launcher.py").exists()),
    ]

    all_ok = True
    for name, ok in checks:
        status = "[OK]" if ok else "[FAIL]"
        print(f"  {status} {name}")
        if not ok:
            all_ok = False

    print()
    if all_ok:
        print("Installation complete!")
        print()
        print("Next steps:")
        print("  1. Restart Claude Code to load the MCP server")
        print("  2. Say 'remember that I prefer dark mode' to test")
        print("  3. Start a new session and say 'where were we'")
        print()
        print("Your AI now remembers everything.")
    else:
        print("Installation incomplete — check errors above.")
        sys.exit(1)


if __name__ == "__main__":
    main()
