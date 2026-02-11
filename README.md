# AI Memory Kit

**Persistent memory for Claude Code and local AI agents.**

Claude Code forgets everything when a session ends. This fixes that.

```
pip install ai-memory-kit
ai-memory-install
```

That's it. Your AI now remembers everything across sessions, restarts, and crashes.

---

## What It Does

AI Memory Kit gives Claude Code (and local AI agents) three layers of persistent memory:

| Layer | What | How |
|-------|------|-----|
| **In-Session Memory** | Remember facts, track tasks, save decisions | MCP server with 7 tools |
| **Cross-Session Memory** | Consolidate session transcripts into MEMORY.md | Haiku summarization at boot |
| **Boot Recovery** | Auto-launch Claude Code with full context | `--continue` flag after consolidation |

### The Problem

You spend 2 hours working with Claude Code. You close the terminal. Next morning, Claude has no idea what you did yesterday. Your context is gone. You start over.

### The Solution

```
You close terminal
    ↓
Next boot: consolidation script reads your session transcripts
    ↓
Sends them to Claude haiku → extracts what matters → updates MEMORY.md
    ↓
Boot launcher opens Claude Code with --continue
    ↓
Claude loads MEMORY.md + MCP memory tools
    ↓
"Where were we?" → Claude remembers everything
```

---

## Quick Start

### Install

```bash
pip install ai-memory-kit
ai-memory-install
```

The installer:
1. Creates `~/.ai_memory_kit/` for memory storage
2. Registers the MCP server with Claude Code
3. Sets up boot-time tasks (Task Scheduler / cron / launchd)

### Use

After restarting Claude Code:

```
You: "Remember that the database password is in .env"
Claude: Remembered! (category: fact)

You: "What were we working on?"
Claude: [recalls last session, pending tasks, recent decisions]

You: "Add a task: fix the login bug"
Claude: Task created!
```

### Verify

```
You: "Where were we?"
Claude: Last session (2026-02-11):
  Summary: Fixed memory system bugs, deployed consolidation
  Next steps:
  - Restart bots to pick up changes
  - Verify snapshots are being created
```

---

## How It Works

### 1. MCP Memory Server

An [MCP](https://modelcontextprotocol.io) server that runs alongside Claude Code, providing 7 persistent memory tools:

| Tool | Purpose |
|------|---------|
| `remember` | Save facts, notes, decisions, tasks |
| `recall` | Search memories by category or keyword |
| `forget` | Remove a specific memory |
| `update_task` | Change task status (pending → completed) |
| `save_session` | Snapshot what you were doing before closing |
| `check_wake_word` | Detect "where were we" / "continue" triggers |
| `project_status` | Track status of multiple projects |

**Storage:** Simple JSON file at `~/.ai_memory_kit/memory.json`. No database needed.

### 2. Session Consolidation

A script that runs at boot (or manually):
- Reads recent Claude Code session transcripts (`.jsonl` files)
- Streams them line-by-line (safe for 150MB+ files)
- Sends extracted messages to Claude Haiku for summarization
- Updates `MEMORY.md` in your Claude Code project directory
- Keeps a backup as `MEMORY.md.bak`
- Cost: ~$0.01 per run

```bash
# Run manually
python -m ai_memory_kit.scripts.consolidate

# Dry run (see what would be sent)
python -m ai_memory_kit.scripts.consolidate --dry-run

# Custom lookback window
python -m ai_memory_kit.scripts.consolidate --days 7
```

### 3. Boot Launcher

A script that runs at login:
- Waits for consolidation to finish
- Opens Claude Code in a new terminal with `--continue`
- Cross-platform: Windows Terminal, Terminal.app, gnome-terminal, etc.

```bash
# Run manually
python -m ai_memory_kit.scripts.boot_launcher

# Skip waiting for consolidation
python -m ai_memory_kit.scripts.boot_launcher --no-wait
```

---

## Configuration

### MCP Server Options

```bash
# Custom data directory
ai-memory-install --data-dir /path/to/memory

# Custom server name
ai-memory-install --server-name my-memory

# Skip boot tasks (MCP server only)
ai-memory-install --no-boot
```

### Environment Variables

```bash
AI_MEMORY_DATA_DIR=~/.ai_memory_kit     # Memory storage location
AI_MEMORY_SERVER_NAME=ai-memory          # MCP server name
AI_MEMORY_WAKE_WORDS=hey buddy,yo        # Extra wake words (comma-separated)
```

### Manual MCP Registration

If you prefer to configure manually, add to `~/.claude/settings.json`:

```json
{
  "mcpServers": {
    "ai-memory": {
      "command": "python",
      "args": ["-m", "ai_memory_kit.server"]
    }
  }
}
```

---

## Platform Support

| Platform | MCP Server | Consolidation | Boot Launcher |
|----------|-----------|---------------|---------------|
| Windows 10/11 | Yes | Task Scheduler | Windows Terminal / cmd |
| macOS | Yes | launchd | Terminal.app |
| Linux | Yes | cron (@reboot) | gnome-terminal / konsole / xterm |

---

## Works With Local AI Too

This system was born from the [Tomato Project](https://github.com/jasonwelsh/tomato) — a local Qwen 2.5 7B model running via Ollama that needed persistent memory across sessions. The MCP server provides the same memory tools to any AI agent, not just Claude Code.

If you're building a local AI agent, import the memory functions directly:

```python
from ai_memory_kit.server import load_memory, save_memory, get_config

config = get_config()
memory = load_memory(config["memory_file"])

# Add a fact
memory["important_facts"].append({
    "id": 1,
    "content": "User prefers dark mode",
    "tags": ["preference"],
    "created": "2026-02-11T12:00:00",
})

save_memory(memory, config["memory_file"])
```

---

## Uninstall

```bash
ai-memory-install --uninstall
```

This removes:
- MCP server registration from Claude Code settings
- Boot-time tasks (Task Scheduler / cron / launchd)
- Preserves your memory data (delete `~/.ai_memory_kit/` manually if desired)

---

## Project Structure

```
ai_memory_kit/
├── __init__.py              # Package init
├── __main__.py              # python -m ai_memory_kit
├── server.py                # MCP memory server (7 tools)
└── scripts/
    ├── install.py           # Cross-platform installer
    ├── consolidate.py       # Session transcript → MEMORY.md
    └── boot_launcher.py     # Auto-launch Claude Code at boot
```

---

## Origin Story

A developer named Jason built a local AI called Tomato — a 7B parameter model learning through a D&D-style leveling system. Tomato kept forgetting everything between sessions. The memory system was built to fix that.

After weeks of testing with real AI agents (Claude as mentor, Tomato as student, Jason as the human breaking things), the system was battle-tested enough to release.

The numbers 4773, 6666, 6565, 5656 survived multiple crashes, context wipes, and deliberate stress tests. If those numbers can survive, your project context can too.

---

## License

MIT License. See [LICENSE](LICENSE).

---

## Contributing

Issues and PRs welcome at [github.com/jasonwelsh/ai-memory-kit](https://github.com/jasonwelsh/ai-memory-kit).

Built by Jason Welsh. Packaged by Bob.
