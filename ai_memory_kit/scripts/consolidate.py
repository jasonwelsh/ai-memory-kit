#!/usr/bin/env python3
"""
AI Memory Kit — Session Consolidation Script

Reads recent Claude Code session transcripts (.jsonl files), extracts the
meaningful parts (user messages + assistant text), sends them to Claude haiku
for summarization, and updates MEMORY.md with the result.

Run at boot via Task Scheduler (Windows), cron (Linux), or launchd (macOS).
Can also be run manually anytime.

Usage:
    python -m ai_memory_kit.scripts.consolidate                    # Auto-detect
    python -m ai_memory_kit.scripts.consolidate --memory /path     # Custom memory
    python -m ai_memory_kit.scripts.consolidate --days 7           # Lookback window
"""

import json
import logging
import os
import platform
import subprocess
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
import argparse


# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------

def get_default_projects_base() -> Path:
    """Find the Claude Code projects directory for this platform."""
    home = Path.home()
    system = platform.system()

    if system == "Windows":
        return home / ".claude" / "projects"
    elif system == "Darwin":
        return home / ".claude" / "projects"
    else:  # Linux
        return home / ".claude" / "projects"


def get_default_memory_path(projects_base: Path) -> Path:
    """Find (or create) the best MEMORY.md location."""
    # Look for a project dir matching the home directory
    home = Path.home()
    home_slug = str(home).replace("/", "-").replace("\\", "-").replace(":", "-")

    # On Windows: C--Users-username
    # On Mac/Linux: --home-username or --Users-username
    for d in projects_base.iterdir():
        if d.is_dir() and d.name.startswith(home_slug[:6]):
            mem_dir = d / "memory"
            mem_dir.mkdir(parents=True, exist_ok=True)
            return mem_dir / "MEMORY.md"

    # Fallback: use first project dir that exists
    for d in sorted(projects_base.iterdir()):
        if d.is_dir() and d.name.startswith("C--") or d.name.startswith("--"):
            mem_dir = d / "memory"
            mem_dir.mkdir(parents=True, exist_ok=True)
            return mem_dir / "MEMORY.md"

    # Last resort: create under home project
    mem_dir = projects_base / "default" / "memory"
    mem_dir.mkdir(parents=True, exist_ok=True)
    return mem_dir / "MEMORY.md"


def find_claude_cli() -> Path:
    """Locate the Claude CLI executable."""
    system = platform.system()
    home = Path.home()

    candidates = []
    if system == "Windows":
        candidates = [
            home / ".local" / "bin" / "claude.exe",
            home / "AppData" / "Local" / "Programs" / "claude" / "claude.exe",
            Path("claude.exe"),  # on PATH
        ]
    else:
        candidates = [
            home / ".local" / "bin" / "claude",
            Path("/usr/local/bin/claude"),
            Path("claude"),  # on PATH
        ]

    for p in candidates:
        if p.exists():
            return p

    # Try which/where
    try:
        cmd = "where" if system == "Windows" else "which"
        result = subprocess.run([cmd, "claude"], capture_output=True, text=True, timeout=5)
        if result.returncode == 0:
            return Path(result.stdout.strip().split("\n")[0])
    except Exception:
        pass

    return Path("claude")  # Hope it's on PATH


def parse_args():
    parser = argparse.ArgumentParser(description="AI Memory Kit — Session Consolidation")
    parser.add_argument("--projects-base", type=Path, default=None,
                        help="Claude Code projects directory (auto-detected if omitted)")
    parser.add_argument("--memory", type=Path, default=None,
                        help="Path to MEMORY.md (auto-detected if omitted)")
    parser.add_argument("--claude-cli", type=Path, default=None,
                        help="Path to claude CLI (auto-detected if omitted)")
    parser.add_argument("--days", type=int, default=3,
                        help="Days of sessions to look back (default: 3)")
    parser.add_argument("--min-messages", type=int, default=10,
                        help="Skip sessions with fewer messages (default: 10)")
    parser.add_argument("--max-session-chars", type=int, default=4000,
                        help="Max chars extracted per session (default: 4000)")
    parser.add_argument("--max-total-chars", type=int, default=12000,
                        help="Max total chars sent to haiku (default: 12000)")
    parser.add_argument("--stale-minutes", type=int, default=5,
                        help="Skip sessions modified within N minutes (default: 5)")
    parser.add_argument("--log", type=Path, default=None,
                        help="Log file path (default: ~/.ai_memory_kit/consolidation.log)")
    parser.add_argument("--dry-run", action="store_true",
                        help="Extract and show what would be sent, but don't call haiku")
    return parser.parse_args()


# ---------------------------------------------------------------------------
# Session discovery and extraction
# ---------------------------------------------------------------------------

def get_project_dirs(projects_base: Path) -> list:
    """Find all Claude Code project directories."""
    if not projects_base.exists():
        return []
    return [d for d in projects_base.iterdir() if d.is_dir() and not d.name.startswith(".")]


def get_recent_sessions(project_dirs, days, min_messages, stale_minutes):
    """Find recent sessions across all project dirs."""
    cutoff = datetime.now(timezone.utc) - timedelta(days=days)
    now = time.time()
    stale_cutoff = now - (stale_minutes * 60)

    # Build session index
    indexed = {}
    for project_dir in project_dirs:
        idx_path = project_dir / "sessions-index.json"
        if idx_path.exists():
            try:
                with open(idx_path, "r", encoding="utf-8") as f:
                    data = json.load(f)
                for entry in data.get("entries", []):
                    indexed[entry["sessionId"]] = entry
            except (json.JSONDecodeError, KeyError) as e:
                logging.warning("Failed to parse %s: %s", idx_path, e)

    # Find all .jsonl files
    sessions = []
    for project_dir in project_dirs:
        for jsonl_path in project_dir.glob("*.jsonl"):
            session_id = jsonl_path.stem
            try:
                mtime = jsonl_path.stat().st_mtime
            except OSError:
                continue

            if mtime > stale_cutoff:
                logging.info("Skipping active session: %s (modified %ds ago)",
                             session_id[:12], int(now - mtime))
                continue

            mtime_dt = datetime.fromtimestamp(mtime, tz=timezone.utc)
            if mtime_dt < cutoff:
                continue

            idx = indexed.get(session_id, {})
            msg_count = idx.get("messageCount", 0)
            if msg_count == 0:
                size = jsonl_path.stat().st_size
                msg_count = max(size // 2048, 1)

            if msg_count < min_messages:
                logging.info("Skipping tiny session: %s (%d messages)", session_id[:12], msg_count)
                continue

            sessions.append({
                "session_id": session_id,
                "path": jsonl_path,
                "mtime": mtime,
                "first_prompt": idx.get("firstPrompt", ""),
                "message_count": msg_count,
                "project_dir": project_dir.name,
            })

    sessions.sort(key=lambda s: s["mtime"], reverse=True)
    return sessions


def extract_session_messages(jsonl_path, max_chars=4000):
    """Stream a .jsonl file and extract user + assistant text messages."""
    extracted = []
    total_chars = 0
    first_prompt = None

    try:
        with open(jsonl_path, "r", encoding="utf-8") as f:
            for line in f:
                if total_chars >= max_chars:
                    break

                line = line.strip()
                if not line:
                    continue

                try:
                    record = json.loads(line)
                except json.JSONDecodeError:
                    continue

                rec_type = record.get("type", "")
                if rec_type not in ("user", "assistant"):
                    continue

                msg = record.get("message", {})
                role = msg.get("role", "")
                content = msg.get("content", "")

                if role == "user":
                    if isinstance(content, str):
                        text = content.strip()
                    elif isinstance(content, list):
                        parts = []
                        for block in content:
                            if isinstance(block, dict) and block.get("type") == "text":
                                parts.append(block.get("text", ""))
                            elif isinstance(block, str):
                                parts.append(block)
                        text = " ".join(parts).strip()
                    else:
                        continue

                    if len(text) <= 10 or text.startswith("[Request interrupted"):
                        continue

                    if first_prompt is None:
                        first_prompt = text[:80]

                    entry = f"USER: {text[:200]}"
                    extracted.append(entry)
                    total_chars += len(entry)

                elif role == "assistant":
                    if isinstance(content, str):
                        text = content.strip()
                        if len(text) > 20:
                            entry = f"CLAUDE: {text[:200]}"
                            extracted.append(entry)
                            total_chars += len(entry)
                    elif isinstance(content, list):
                        for block in content:
                            if total_chars >= max_chars:
                                break
                            if not isinstance(block, dict) or block.get("type") != "text":
                                continue
                            text = block.get("text", "").strip()
                            if len(text) <= 20:
                                continue
                            entry = f"CLAUDE: {text[:200]}"
                            extracted.append(entry)
                            total_chars += len(entry)

    except Exception as e:
        logging.error("Error reading %s: %s", jsonl_path.name, e)

    return first_prompt, "\n".join(extracted)


# ---------------------------------------------------------------------------
# Consolidation via Claude haiku
# ---------------------------------------------------------------------------

def build_prompt(current_memory, session_extracts):
    """Build the consolidation prompt."""
    return f"""You are a memory consolidation system for a Claude Code developer session.

CURRENT MEMORY (MEMORY.md):
---
{current_memory}
---

RECENT SESSION EXTRACTS:
---
{session_extracts}
---

YOUR JOB: Update MEMORY.md with new information from recent sessions.

RULES:
1. Keep under 200 lines total
2. Update stale facts with latest values from sessions
3. Add new lessons learned, key decisions, architecture changes
4. Remove entries that are no longer true
5. Preserve the existing section structure and headers
6. Do NOT remove sections — only update content within them
7. Keep it concise — this is a reference card, not a journal
8. If a user explicitly asks Claude to "remember" something, ALWAYS preserve it
9. Focus on: architecture, status, lessons, state files, key decisions

OUTPUT: The complete updated MEMORY.md content. Nothing else — no preamble, no explanation."""


def call_haiku(prompt, claude_cli):
    """Call Claude CLI with haiku model."""
    cmd = [str(claude_cli), "--model", "haiku", "--print", "-p", prompt]

    logging.info("Calling Claude haiku (%d char prompt)...", len(prompt))

    try:
        result = subprocess.run(
            cmd, capture_output=True, text=True,
            timeout=120, encoding="utf-8",
        )
        if result.returncode != 0:
            logging.error("Claude CLI failed (rc=%d): %s", result.returncode, result.stderr[:500])
            return None
        return result.stdout.strip()
    except subprocess.TimeoutExpired:
        logging.error("Claude CLI timed out after 120s")
        return None
    except Exception as e:
        logging.error("Claude CLI error: %s", e)
        return None


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def main():
    args = parse_args()

    # Resolve paths
    projects_base = args.projects_base or get_default_projects_base()
    project_dirs = get_project_dirs(projects_base)
    memory_path = args.memory or get_default_memory_path(projects_base)
    claude_cli = args.claude_cli or find_claude_cli()
    log_path = args.log or (Path.home() / ".ai_memory_kit" / "consolidation.log")

    log_path.parent.mkdir(parents=True, exist_ok=True)

    # Setup logging
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(message)s",
        handlers=[
            logging.FileHandler(log_path, encoding="utf-8"),
            logging.StreamHandler(sys.stdout),
        ],
    )

    logging.info("=== AI Memory Kit — Consolidation Start ===")
    logging.info("Platform: %s | Projects: %s", platform.system(), projects_base)
    logging.info("Scanning %d project dirs", len(project_dirs))
    logging.info("Memory: %s | Claude CLI: %s", memory_path, claude_cli)

    # Ensure memory file exists
    if not memory_path.exists():
        memory_path.parent.mkdir(parents=True, exist_ok=True)
        memory_path.write_text("# Auto Memory\n\nNo sessions consolidated yet.\n", encoding="utf-8")
        logging.info("Created fresh MEMORY.md")

    current_memory = memory_path.read_text(encoding="utf-8")
    logging.info("Current MEMORY.md: %d lines, %d chars",
                 current_memory.count("\n"), len(current_memory))

    # Find recent sessions
    sessions = get_recent_sessions(project_dirs, args.days, args.min_messages, args.stale_minutes)
    if not sessions:
        logging.info("No recent sessions to consolidate. Done.")
        return

    logging.info("Found %d recent sessions to process", len(sessions))

    # Extract messages
    all_extracts = []
    total_extract_chars = 0

    for session in sessions:
        if total_extract_chars >= args.max_total_chars:
            break

        remaining = args.max_total_chars - total_extract_chars
        cap = min(args.max_session_chars, remaining)

        first_prompt, extract = extract_session_messages(session["path"], max_chars=cap)
        if not extract:
            continue

        label = first_prompt or session.get("first_prompt", "unknown")
        mtime_str = datetime.fromtimestamp(session["mtime"]).strftime("%Y-%m-%d %H:%M")
        header = f"## Session: {label[:80]} ({mtime_str}) [{session['project_dir']}]"

        session_block = f"{header}\n{extract}"
        all_extracts.append(session_block)
        total_extract_chars += len(session_block)

        logging.info("Extracted %d chars from %s: %s",
                     len(extract), session["session_id"][:12], label[:60])

    if not all_extracts:
        logging.info("No extractable content. Done.")
        return

    session_extracts = "\n\n".join(all_extracts)
    logging.info("Total extract: %d chars from %d sessions",
                 len(session_extracts), len(all_extracts))

    # Dry run?
    if args.dry_run:
        print("\n=== DRY RUN — Would send to haiku ===\n")
        print(build_prompt(current_memory, session_extracts))
        return

    # Build prompt and consolidate
    prompt = build_prompt(current_memory, session_extracts)
    if len(prompt) > 20000:
        logging.warning("Prompt too large (%d chars), truncating", len(prompt))
        overflow = len(prompt) - 20000
        session_extracts = session_extracts[:len(session_extracts) - overflow]
        prompt = build_prompt(current_memory, session_extracts)

    response = call_haiku(prompt, claude_cli)
    if not response:
        logging.error("Consolidation failed — MEMORY.md unchanged")
        return

    # Sanity check
    if "# " not in response and len(response) < 100:
        logging.error("Response doesn't look like MEMORY.md (%d chars), rejecting", len(response))
        return

    # Backup and write
    backup_path = memory_path.with_suffix(".md.bak")
    backup_path.write_text(current_memory, encoding="utf-8")
    logging.info("Backed up to %s", backup_path.name)

    memory_path.write_text(response, encoding="utf-8")
    new_lines = response.count("\n")
    logging.info("Updated MEMORY.md: %d lines, %d chars", new_lines, len(response))

    if new_lines > 200:
        logging.warning("MEMORY.md exceeds 200 lines — may be truncated by Claude Code")

    logging.info("=== Consolidated %d sessions successfully ===", len(all_extracts))


if __name__ == "__main__":
    main()
