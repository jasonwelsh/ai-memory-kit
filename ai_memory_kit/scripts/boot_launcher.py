#!/usr/bin/env python3
"""
AI Memory Kit — Boot Launcher

Waits for session consolidation to finish, then opens Claude Code with
--continue so you pick up right where you left off.

Runs at login via Task Scheduler (Windows), cron (Linux), or launchd (macOS).

Usage:
    python -m ai_memory_kit.scripts.boot_launcher
    python -m ai_memory_kit.scripts.boot_launcher --no-wait    # Skip consolidation wait
    python -m ai_memory_kit.scripts.boot_launcher --timeout 60 # Custom wait timeout
"""

import logging
import os
import platform
import subprocess
import sys
import time
from pathlib import Path
import argparse


def find_claude_cli() -> Path:
    """Locate the Claude CLI executable."""
    system = platform.system()
    home = Path.home()

    candidates = []
    if system == "Windows":
        candidates = [
            home / ".local" / "bin" / "claude.exe",
            home / "AppData" / "Local" / "Programs" / "claude" / "claude.exe",
        ]
    else:
        candidates = [
            home / ".local" / "bin" / "claude",
            Path("/usr/local/bin/claude"),
        ]

    for p in candidates:
        if p.exists():
            return p

    try:
        cmd = "where" if system == "Windows" else "which"
        result = subprocess.run([cmd, "claude"], capture_output=True, text=True, timeout=5)
        if result.returncode == 0:
            return Path(result.stdout.strip().split("\n")[0])
    except Exception:
        pass

    return Path("claude")


def is_consolidation_running() -> bool:
    """Check if the consolidation script is still running."""
    system = platform.system()
    try:
        if system == "Windows":
            result = subprocess.run(
                ["powershell", "-Command",
                 "Get-CimInstance Win32_Process -Filter \"CommandLine like '%consolidate%'\" | "
                 "Where-Object { $_.CommandLine -notlike '*boot_launcher*' } | "
                 "Select-Object ProcessId"],
                capture_output=True, text=True, timeout=10,
            )
            return bool(result.stdout.strip().replace("ProcessId", "").replace("-", "").strip())
        else:
            result = subprocess.run(
                ["pgrep", "-f", "consolidate"],
                capture_output=True, text=True, timeout=5,
            )
            return result.returncode == 0
    except Exception:
        return False


def wait_for_consolidation(timeout_seconds=120):
    """Wait for consolidation to finish before launching Claude."""
    logging.info("Waiting for consolidation to finish (timeout: %ds)...", timeout_seconds)
    start = time.time()

    while time.time() - start < timeout_seconds:
        if not is_consolidation_running():
            elapsed = int(time.time() - start)
            logging.info("Consolidation done (waited %ds)", elapsed)
            return True
        time.sleep(2)

    logging.warning("Consolidation still running after %ds — launching anyway", timeout_seconds)
    return False


def launch_claude_code(claude_cli: Path):
    """Launch Claude Code in a new terminal window with --continue."""
    system = platform.system()
    home = Path.home()

    logging.info("Launching Claude Code with --continue...")

    try:
        if system == "Windows":
            # Try Windows Terminal first, fall back to cmd
            try:
                subprocess.Popen(
                    ["wt", "new-tab", "--title", "Claude Code",
                     str(claude_cli), "--continue"],
                    cwd=str(home),
                )
                logging.info("Launched in Windows Terminal")
                return True
            except FileNotFoundError:
                subprocess.Popen(
                    ["cmd", "/c", "start", str(claude_cli), "--continue"],
                    cwd=str(home),
                )
                logging.info("Launched in cmd.exe (Windows Terminal not found)")
                return True

        elif system == "Darwin":
            # macOS — open in Terminal.app
            script = f'tell application "Terminal" to do script "cd {home} && {claude_cli} --continue"'
            subprocess.Popen(["osascript", "-e", script])
            logging.info("Launched in Terminal.app")
            return True

        else:
            # Linux — try common terminal emulators
            terminals = [
                ["gnome-terminal", "--", str(claude_cli), "--continue"],
                ["konsole", "-e", str(claude_cli), "--continue"],
                ["xterm", "-e", str(claude_cli), "--continue"],
            ]
            for term_cmd in terminals:
                try:
                    subprocess.Popen(term_cmd, cwd=str(home))
                    logging.info("Launched in %s", term_cmd[0])
                    return True
                except FileNotFoundError:
                    continue

            # Fallback: run directly (no new terminal)
            subprocess.Popen([str(claude_cli), "--continue"], cwd=str(home))
            logging.info("Launched directly (no terminal emulator found)")
            return True

    except Exception as e:
        logging.error("Failed to launch Claude Code: %s", e)
        return False


def main():
    parser = argparse.ArgumentParser(description="AI Memory Kit — Boot Launcher")
    parser.add_argument("--no-wait", action="store_true",
                        help="Don't wait for consolidation to finish")
    parser.add_argument("--timeout", type=int, default=120,
                        help="Max seconds to wait for consolidation (default: 120)")
    parser.add_argument("--claude-cli", type=Path, default=None,
                        help="Path to claude CLI (auto-detected if omitted)")
    parser.add_argument("--log", type=Path, default=None,
                        help="Log file path")
    args = parser.parse_args()

    log_path = args.log or (Path.home() / ".ai_memory_kit" / "boot_launcher.log")
    log_path.parent.mkdir(parents=True, exist_ok=True)

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(message)s",
        handlers=[
            logging.FileHandler(log_path, encoding="utf-8"),
            logging.StreamHandler(sys.stdout),
        ],
    )

    logging.info("=== AI Memory Kit — Boot Launcher Start ===")
    logging.info("Platform: %s", platform.system())

    claude_cli = args.claude_cli or find_claude_cli()
    logging.info("Claude CLI: %s", claude_cli)

    # Wait for consolidation unless told not to
    if not args.no_wait:
        # Small initial delay to let consolidation start
        time.sleep(5)
        wait_for_consolidation(args.timeout)

    # Launch
    success = launch_claude_code(claude_cli)
    if success:
        logging.info("=== Claude Code launched successfully ===")
    else:
        logging.error("=== Failed to launch Claude Code ===")
        sys.exit(1)


if __name__ == "__main__":
    main()
