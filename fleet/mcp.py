"""MCP (Model Context Protocol) face of the relay, so Grok Bot can add it as a custom connector.

Streamable HTTP transport, JSON responses only (no SSE stream, no sessions). The relay checks the
bearer token before anything here runs. Two tools, and no approve tool on purpose: the bot can file
work and read status, but only a human at the fleet Mac can release a write action.
"""
import json

from . import config
from .charter import list_charters

PROTOCOL_VERSIONS = ("2025-06-18", "2025-03-26", "2024-11-05")
SERVER_INFO = {"name": "fleet-relay", "version": "1.0.0"}


def error(msg_id, code, message):
    return {"jsonrpc": "2.0", "id": msg_id, "error": {"code": code, "message": message}}


def _ok(msg_id, result):
    return {"jsonrpc": "2.0", "id": msg_id, "result": result}


def tools():
    charters = list_charters(config.charters_dir())
    return [
        {
            "name": "fleet_submit_task",
            "title": "Send a task to the fleet",
            "description": (
                "File one job with a chartered Secondmate on the fleet Mac. Returns a task_id at once; "
                "the job runs in the background (minutes). Any outward write (send, post, publish, "
                "email, deploy...) is parked as awaiting_approval until the owner approves it on the "
                "Mac. Poll fleet_task_status with the task_id. Charters: "
                + "; ".join(f"{c['slug']}: {c['summary']}" for c in charters)
            ),
            "inputSchema": {
                "type": "object",
                "properties": {
                    "charter": {"type": "string", "enum": [c["slug"] for c in charters],
                                "description": "Which Secondmate runs the job"},
                    "task": {"type": "string", "description": "What to do, in plain words (max 8000 chars)"},
                    "approval_required": {"type": "boolean",
                                          "description": "true to park the job for the owner's approval "
                                                         "even if it looks read-only"},
                    "input": {"type": "string",
                              "description": "File name in ~/fleet/inbox on the Mac (required by "
                                             "charters that need data). Files there now: "
                                             + (", ".join(config.inbox_files()) or "none")},
                },
                "required": ["charter", "task", "approval_required"],
                "additionalProperties": False,
            },
            "annotations": {"readOnlyHint": False, "destructiveHint": False, "openWorldHint": False},
        },
        {
            "name": "fleet_task_status",
            "title": "Check a fleet task",
            "description": "Status, approval state, fallbacks taken and a short result preview for one task_id.",
            "inputSchema": {
                "type": "object",
                "properties": {"task_id": {"type": "string", "description": "The id fleet_submit_task returned"}},
                "required": ["task_id"],
                "additionalProperties": False,
            },
            "annotations": {"readOnlyHint": True, "openWorldHint": False},
        },
    ]


def _call(name, args, relay):
    if not isinstance(args, dict):
        return None
    if name == "fleet_submit_task":
        args = dict(args)
        if isinstance(args.get("charter"), str) and not args["charter"].endswith(".md"):
            args["charter"] += ".md"
        res = relay.submit(args)
    elif name == "fleet_task_status":
        res = relay.status(args.get("task_id"))
    else:
        return None
    code, payload = res[0], res[1]
    return {"content": [{"type": "text", "text": json.dumps(payload)}],
            "structuredContent": payload, "isError": code >= 400}


def handle(msg, relay):
    """One JSON-RPC message in, one reply out (None for notifications and responses)."""
    if not isinstance(msg, dict) or msg.get("jsonrpc") != "2.0":
        return error(None, -32600, "invalid request: send one JSON-RPC 2.0 object")
    method, msg_id = msg.get("method"), msg.get("id")
    if method is None or msg_id is None:  # a notification, or a response to us
        return None
    params = msg.get("params") or {}
    if method == "initialize":
        asked = params.get("protocolVersion") if isinstance(params, dict) else None
        ver = asked if asked in PROTOCOL_VERSIONS else PROTOCOL_VERSIONS[0]
        return _ok(msg_id, {"protocolVersion": ver, "capabilities": {"tools": {"listChanged": False}},
                            "serverInfo": SERVER_INFO,
                            "instructions": "Use fleet_submit_task to file work, then fleet_task_status "
                                            "to follow it. Write actions wait for the owner's approval."})
    if method == "ping":
        return _ok(msg_id, {})
    if method == "tools/list":
        return _ok(msg_id, {"tools": tools()})
    if method == "tools/call":
        if not isinstance(params, dict):
            return error(msg_id, -32602, "params must be an object")
        result = _call(params.get("name"), params.get("arguments") or {}, relay)
        if result is None:
            return error(msg_id, -32602, f"unknown tool or bad arguments: {params.get('name')!r}")
        return _ok(msg_id, result)
    return error(msg_id, -32601, f"method not found: {method}")
