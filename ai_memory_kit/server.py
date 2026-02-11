#!/usr/bin/env python3
"""
AI Memory Kit - MCP Memory Server

Persistent memory system for Claude Code and local AI agents.
Gives your AI the ability to remember facts, track tasks, save session state,
and pick up exactly where you left off — across sessions, restarts, and crashes.

Born from the Tomato Project: a local AI that needed to remember things
between conversations. Now available for everyone.

Usage:
    python -m ai_memory_kit.server                    # Default data dir
    python -m ai_memory_kit.server --data /path/to    # Custom data dir
    python -m ai_memory_kit.server --name my-memory   # Custom server name

MCP Tools Provided:
    remember        - Save facts, notes, decisions, tasks to persistent memory
    recall          - Search and retrieve memories by category or keyword
    forget          - Remove a specific memory
    update_task     - Change task status (pending/in_progress/completed/blocked)
    save_session    - Snapshot current session state before ending
    check_wake_word - Detect "where were we" / "continue" / custom triggers
    project_status  - Track status of multiple projects
"""

import json
import os
import sys
import argparse
from datetime import datetime
from pathlib import Path
import asyncio

# MCP SDK
try:
    from mcp.server import Server
    from mcp.server.stdio import stdio_server
    from mcp.types import Tool, TextContent
except ImportError:
    print("Installing MCP SDK...", file=sys.stderr)
    import subprocess
    subprocess.check_call([sys.executable, "-m", "pip", "install", "mcp"])
    from mcp.server import Server
    from mcp.server.stdio import stdio_server
    from mcp.types import Tool, TextContent


# ---------------------------------------------------------------------------
# Configuration — override via CLI args or environment variables
# ---------------------------------------------------------------------------

def get_config():
    """Build configuration from defaults, env vars, and CLI args."""
    parser = argparse.ArgumentParser(description="AI Memory Kit MCP Server")
    parser.add_argument(
        "--data", "-d",
        default=os.environ.get("AI_MEMORY_DATA_DIR", ""),
        help="Directory to store memory files (default: ~/.ai_memory_kit/)"
    )
    parser.add_argument(
        "--name", "-n",
        default=os.environ.get("AI_MEMORY_SERVER_NAME", "ai-memory"),
        help="MCP server name (default: ai-memory)"
    )
    parser.add_argument(
        "--wake-words",
        default=os.environ.get("AI_MEMORY_WAKE_WORDS", ""),
        help="Comma-separated custom wake words (appended to defaults)"
    )

    # Parse known args only — MCP SDK may pass its own
    args, _ = parser.parse_known_args()

    # Data directory
    if args.data:
        data_dir = Path(args.data)
    else:
        data_dir = Path.home() / ".ai_memory_kit"

    data_dir.mkdir(parents=True, exist_ok=True)

    # Wake words
    default_wake_words = [
        "where were we", "what were we doing", "continue",
        "pick up where we left off", "last session", "remember",
        "hey claude", "what was i working on",
    ]
    custom_wake_words = [w.strip() for w in args.wake_words.split(",") if w.strip()]

    return {
        "data_dir": data_dir,
        "server_name": args.name,
        "memory_file": data_dir / "memory.json",
        "context_file": data_dir / "session_context.json",
        "wake_words": default_wake_words + custom_wake_words,
    }


# ---------------------------------------------------------------------------
# Memory storage — simple JSON, no database needed
# ---------------------------------------------------------------------------

def load_memory(memory_file: Path) -> dict:
    """Load persistent memory from JSON file."""
    if memory_file.exists():
        try:
            with open(memory_file, "r", encoding="utf-8") as f:
                return json.load(f)
        except (json.JSONDecodeError, IOError):
            pass
    return {
        "notes": [],
        "tasks": [],
        "decisions": [],
        "important_facts": [],
        "last_session": None,
        "project_status": {},
    }


def save_memory(memory: dict, memory_file: Path):
    """Save memory to JSON file with atomic write."""
    tmp = memory_file.with_suffix(".tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(memory, f, indent=2, ensure_ascii=False)
    tmp.replace(memory_file)


def load_context(context_file: Path) -> dict:
    """Load current session context."""
    if context_file.exists():
        try:
            with open(context_file, "r", encoding="utf-8") as f:
                return json.load(f)
        except (json.JSONDecodeError, IOError):
            pass
    return {
        "current_task": None,
        "files_modified": [],
        "pending_actions": [],
        "session_start": datetime.now().isoformat(),
    }


def save_context(context: dict, context_file: Path):
    """Save session context."""
    with open(context_file, "w", encoding="utf-8") as f:
        json.dump(context, f, indent=2, ensure_ascii=False)


# ---------------------------------------------------------------------------
# ID generation — simple, monotonic, no collisions
# ---------------------------------------------------------------------------

def next_id(items: list) -> int:
    """Get next available ID for a list of items."""
    if not items:
        return 1
    return max(item.get("id", 0) for item in items) + 1


# ---------------------------------------------------------------------------
# MCP Server definition
# ---------------------------------------------------------------------------

def create_server(config: dict) -> Server:
    """Create and configure the MCP server with all memory tools."""

    server = Server(config["server_name"])
    memory_file = config["memory_file"]
    context_file = config["context_file"]
    wake_words = config["wake_words"]

    @server.list_tools()
    async def list_tools():
        return [
            Tool(
                name="remember",
                description="Save something important to persistent memory. Use for facts, decisions, or context that should survive across sessions.",
                inputSchema={
                    "type": "object",
                    "properties": {
                        "content": {"type": "string", "description": "What to remember"},
                        "category": {
                            "type": "string",
                            "enum": ["note", "task", "decision", "fact", "project_status"],
                            "description": "Category of memory",
                        },
                        "tags": {
                            "type": "array",
                            "items": {"type": "string"},
                            "description": "Optional tags for searching",
                        },
                    },
                    "required": ["content", "category"],
                },
            ),
            Tool(
                name="recall",
                description="Recall memories. Use when user says wake words like 'where were we', 'continue', etc.",
                inputSchema={
                    "type": "object",
                    "properties": {
                        "query": {"type": "string", "description": "Optional search query"},
                        "category": {
                            "type": "string",
                            "enum": ["all", "note", "task", "decision", "fact", "project_status", "last_session"],
                            "description": "Category to recall from",
                        },
                        "limit": {"type": "integer", "description": "Max items to return", "default": 10},
                    },
                    "required": [],
                },
            ),
            Tool(
                name="update_task",
                description="Update or complete a task in memory.",
                inputSchema={
                    "type": "object",
                    "properties": {
                        "task_id": {"type": "integer", "description": "Task ID to update"},
                        "status": {
                            "type": "string",
                            "enum": ["pending", "in_progress", "completed", "blocked"],
                            "description": "New task status",
                        },
                        "notes": {"type": "string", "description": "Additional notes"},
                    },
                    "required": ["task_id", "status"],
                },
            ),
            Tool(
                name="save_session",
                description="Save current session state before ending. Captures where we left off.",
                inputSchema={
                    "type": "object",
                    "properties": {
                        "summary": {"type": "string", "description": "Brief summary of what was accomplished"},
                        "next_steps": {
                            "type": "array",
                            "items": {"type": "string"},
                            "description": "What should be done next",
                        },
                        "files_touched": {
                            "type": "array",
                            "items": {"type": "string"},
                            "description": "Files that were modified",
                        },
                    },
                    "required": ["summary"],
                },
            ),
            Tool(
                name="check_wake_word",
                description="Check if a message contains a wake word that should trigger memory recall.",
                inputSchema={
                    "type": "object",
                    "properties": {
                        "message": {"type": "string", "description": "User message to check"},
                    },
                    "required": ["message"],
                },
            ),
            Tool(
                name="forget",
                description="Remove a specific memory by ID.",
                inputSchema={
                    "type": "object",
                    "properties": {
                        "category": {"type": "string", "description": "Category of memory"},
                        "memory_id": {"type": "integer", "description": "ID of memory to forget"},
                    },
                    "required": ["category", "memory_id"],
                },
            ),
            Tool(
                name="project_status",
                description="Get or set the status of a project.",
                inputSchema={
                    "type": "object",
                    "properties": {
                        "project": {"type": "string", "description": "Project name"},
                        "status": {"type": "string", "description": "Status to set (omit to get current status)"},
                        "details": {"type": "object", "description": "Additional project details"},
                    },
                    "required": ["project"],
                },
            ),
        ]

    @server.call_tool()
    async def call_tool(name: str, arguments: dict):
        memory = load_memory(memory_file)

        # ── remember ──────────────────────────────────────────────
        if name == "remember":
            content = arguments["content"]
            category = arguments["category"]
            tags = arguments.get("tags", [])

            entry = {
                "id": None,  # set below
                "content": content,
                "tags": tags,
                "created": datetime.now().isoformat(),
                "updated": datetime.now().isoformat(),
            }

            if category == "task":
                entry["status"] = "pending"
                entry["id"] = next_id(memory.setdefault("tasks", []))
                memory["tasks"].append(entry)
            elif category == "note":
                entry["id"] = next_id(memory.setdefault("notes", []))
                memory["notes"].append(entry)
            elif category == "decision":
                entry["id"] = next_id(memory.setdefault("decisions", []))
                memory["decisions"].append(entry)
            elif category == "fact":
                entry["id"] = next_id(memory.setdefault("important_facts", []))
                memory["important_facts"].append(entry)
            elif category == "project_status":
                entry["id"] = 0
                memory.setdefault("project_status", {})[content] = entry

            save_memory(memory, memory_file)
            return [TextContent(type="text", text=f"Remembered: {content} (category: {category})")]

        # ── recall ────────────────────────────────────────────────
        elif name == "recall":
            query = arguments.get("query", "").lower()
            category = arguments.get("category", "all")
            limit = arguments.get("limit", 10)
            results = []

            if category in ("all", "last_session") and memory.get("last_session"):
                ls = memory["last_session"]
                results.append(
                    f"## Last Session ({ls.get('timestamp', 'unknown')[:10]})\n"
                    f"**Summary:** {ls.get('summary', 'N/A')}\n"
                    + ("**Next steps:**\n" + "\n".join(f"- {s}" for s in ls["next_steps"]) + "\n" if ls.get("next_steps") else "")
                    + ("**Files:** " + ", ".join(ls["files_touched"]) + "\n" if ls.get("files_touched") else "")
                )

            if category in ("all", "task"):
                tasks = memory.get("tasks", [])
                if query:
                    tasks = [t for t in tasks if query in t["content"].lower() or query in " ".join(t.get("tags", [])).lower()]
                pending = [t for t in tasks if t.get("status") != "completed"]
                if pending:
                    results.append("## Pending Tasks\n" + "\n".join(
                        f"- [{t['id']}] {t['content']} ({t.get('status', 'pending')})" for t in pending[:limit]
                    ))

            if category in ("all", "note"):
                notes = memory.get("notes", [])
                if query:
                    notes = [n for n in notes if query in n["content"].lower() or query in " ".join(n.get("tags", [])).lower()]
                if notes:
                    results.append("## Notes\n" + "\n".join(
                        f"- [{n['id']}] {n['content']}" for n in notes[-limit:]
                    ))

            if category in ("all", "decision"):
                decisions = memory.get("decisions", [])
                if query:
                    decisions = [d for d in decisions if query in d["content"].lower()]
                if decisions:
                    results.append("## Decisions\n" + "\n".join(
                        f"- [{d['id']}] {d['content']}" for d in decisions[-limit:]
                    ))

            if category in ("all", "fact"):
                facts = memory.get("important_facts", [])
                if query:
                    facts = [f for f in facts if query in f["content"].lower() or query in " ".join(f.get("tags", [])).lower()]
                if facts:
                    results.append("## Facts\n" + "\n".join(
                        f"- [{f['id']}] {f['content']}" for f in facts[-limit:]
                    ))

            if category in ("all", "project_status"):
                projects = memory.get("project_status", {})
                if projects:
                    results.append("## Projects\n" + "\n".join(
                        f"- **{pname}**: {p.get('content', 'unknown')}" for pname, p in projects.items()
                    ))

            if not results:
                return [TextContent(type="text", text="No memories found matching your query.")]
            return [TextContent(type="text", text="\n\n".join(results))]

        # ── update_task ───────────────────────────────────────────
        elif name == "update_task":
            task_id = arguments["task_id"]
            status = arguments["status"]
            notes = arguments.get("notes", "")

            for task in memory.get("tasks", []):
                if task["id"] == task_id:
                    task["status"] = status
                    task["updated"] = datetime.now().isoformat()
                    if notes:
                        task["notes"] = notes
                    save_memory(memory, memory_file)
                    return [TextContent(type="text", text=f"Task {task_id} updated to: {status}")]
            return [TextContent(type="text", text=f"Task {task_id} not found")]

        # ── save_session ──────────────────────────────────────────
        elif name == "save_session":
            memory["last_session"] = {
                "timestamp": datetime.now().isoformat(),
                "summary": arguments["summary"],
                "next_steps": arguments.get("next_steps", []),
                "files_touched": arguments.get("files_touched", []),
            }
            save_memory(memory, memory_file)
            return [TextContent(type="text", text="Session saved. Say 'where were we' next time to continue.")]

        # ── check_wake_word ───────────────────────────────────────
        elif name == "check_wake_word":
            message = arguments["message"].lower()

            for ww in wake_words:
                if ww in message:
                    last_session = memory.get("last_session")
                    pending = [t for t in memory.get("tasks", []) if t.get("status") != "completed"]

                    response = f"Wake word detected: '{ww}'\n\n"
                    if last_session:
                        response += f"## Last Session ({last_session.get('timestamp', '')[:10]})\n"
                        response += f"**Summary:** {last_session['summary']}\n"
                        if last_session.get("next_steps"):
                            response += "**Next steps:**\n" + "\n".join(f"- {s}" for s in last_session["next_steps"])
                        response += "\n\n"
                    if pending:
                        response += "## Pending Tasks\n" + "\n".join(
                            f"- [{t['id']}] {t['content']}" for t in pending[:5]
                        )
                    return [TextContent(type="text", text=response)]

            return [TextContent(type="text", text="No wake word detected.")]

        # ── forget ────────────────────────────────────────────────
        elif name == "forget":
            category = arguments["category"]
            memory_id = arguments["memory_id"]

            key_map = {"note": "notes", "task": "tasks", "decision": "decisions", "fact": "important_facts"}
            key = key_map.get(category, category)

            if key in memory and isinstance(memory[key], list):
                before = len(memory[key])
                memory[key] = [i for i in memory[key] if i.get("id") != memory_id]
                if len(memory[key]) < before:
                    save_memory(memory, memory_file)
                    return [TextContent(type="text", text=f"Forgot {category} #{memory_id}")]
            return [TextContent(type="text", text=f"Memory #{memory_id} not found in {category}")]

        # ── project_status ────────────────────────────────────────
        elif name == "project_status":
            project = arguments["project"]
            status = arguments.get("status")
            details = arguments.get("details", {})

            if status:
                memory.setdefault("project_status", {})[project] = {
                    "content": status,
                    "details": details,
                    "updated": datetime.now().isoformat(),
                }
                save_memory(memory, memory_file)
                return [TextContent(type="text", text=f"Project '{project}' status: {status}")]
            else:
                proj = memory.get("project_status", {}).get(project)
                if proj:
                    return [TextContent(type="text", text=f"Project '{project}': {proj['content']}\nDetails: {json.dumps(proj.get('details', {}), indent=2)}")]
                return [TextContent(type="text", text=f"No status found for project '{project}'")]

        return [TextContent(type="text", text=f"Unknown tool: {name}")]

    return server


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

async def run():
    """Run the MCP memory server."""
    config = get_config()
    server = create_server(config)

    print(f"AI Memory Kit v1.0 | Data: {config['data_dir']} | Server: {config['server_name']}", file=sys.stderr)

    async with stdio_server() as (read_stream, write_stream):
        await server.run(read_stream, write_stream, server.create_initialization_options())


def main():
    asyncio.run(run())


if __name__ == "__main__":
    main()
