"""The module's own MCP server over standard input and output (SPEC-074; DEC-076): JSON-RPC 2.0, one message per line.

`initialize`, `notifications/initialized`, `ping`, `tools/list` and `tools/call`. Standard output carries only protocol messages;
the log goes to standard error. A malformed line is answered `-32700`, an unknown method `-32601`, a call of an unknown tool
`-32602`; end of input ends the server. Each tool call is one command run through the same function as the command. The server
reads no environment variable but `KOS_GRAPH_FAULT`, opens no network connection, never opens the Lake and never calls a model.
"""

from __future__ import annotations

import json
import time
import uuid

from kos_graph import __version__, log
from kos_graph.errors import GraphError
from kos_graph.inbox import tools

PROTOCOLS = ("2025-06-18", "2025-03-26")


def _send(out, message: dict) -> None:
    out.write(json.dumps(message, ensure_ascii=False) + "\n")
    out.flush()


def _error(out, ident, code: int, message: str) -> None:
    log.event(9, "mcp", "MCP_PROTOCOL_ERROR", code=code)
    _send(out, {"jsonrpc": "2.0", "id": ident, "error": {"code": code, "message": message}})


def _result_of(structured: dict, is_error: bool) -> dict:
    result = {"content": [{"type": "text", "text": json.dumps(structured, ensure_ascii=False)}], "structuredContent": structured}
    if is_error:
        result["isError"] = True
    return result


def _call_tool(data: str, name: str, arguments) -> dict:
    run_id = str(uuid.uuid7())
    started = time.perf_counter()
    previous = (log.run_id(), log.command(), log._STATE["operation_id"])
    log.setup(run_id, log._STATE["level"], f"mcp:{name}", previous[2])      # the caller's operation ID stays on every event (SPEC-101)
    log.event(6, "cli", "RUN_STARTED", command=f"mcp:{name}", version=__version__)
    outcome, error = "done", None
    try:
        structured = tools.call(name, arguments, data, run_id)
    except tools.InvalidArguments as e:
        outcome, error = "refused", e
        structured = tools.refusal(e)
    except GraphError as e:
        outcome, error = ("refused" if e.exit_code == 6 else "failed"), e
        structured = tools.refusal(e)
    except Exception as e:                      # an error nobody foresaw is reported, not raised through the protocol
        outcome, error = "failed", e
        structured = tools.refusal(e)
    ms = int((time.perf_counter() - started) * 1000)
    log.event(7, "mcp", "MCP_TOOL_CALLED", tool=name, outcome=outcome, ms=ms)
    log.event(9, "cli", "RUN_FINISHED", command=f"mcp:{name}", outcome=outcome, ms=ms)
    log.setup(previous[0], log._STATE["level"], previous[1], previous[2])
    return _result_of(structured, error is not None)


def serve(stdin, stdout, data: str) -> int:
    log.event(8, "mcp", "MCP_SERVER_READY", protocol=",".join(PROTOCOLS), tools=len(tools.TOOLS))
    for line in stdin:
        if not line.strip():
            continue
        try:
            message = json.loads(line)
        except ValueError:
            _error(stdout, None, -32700, "parse error")
            continue
        if not isinstance(message, dict) or not isinstance(message.get("method"), str):
            _error(stdout, message.get("id") if isinstance(message, dict) else None, -32600, "invalid request")
            continue
        ident, method, params = message.get("id"), message["method"], message.get("params") or {}
        notification = "id" not in message
        if method == "initialize":
            asked = params.get("protocolVersion") if isinstance(params, dict) else None
            _send(stdout, {"jsonrpc": "2.0", "id": ident, "result": {
                "protocolVersion": asked if asked in PROTOCOLS else PROTOCOLS[0],
                "serverInfo": {"name": "kos-graph", "version": __version__}, "capabilities": {"tools": {}}}})
        elif method == "notifications/initialized" or (notification and method.startswith("notifications/")):
            continue
        elif method == "ping":
            _send(stdout, {"jsonrpc": "2.0", "id": ident, "result": {}})
        elif method == "tools/list":
            _send(stdout, {"jsonrpc": "2.0", "id": ident, "result": {"tools": tools.TOOLS}})
        elif method == "tools/call":
            name = params.get("name") if isinstance(params, dict) else None
            if name not in tools.BY_NAME:
                _error(stdout, ident, -32602, "unknown tool")
                continue
            _send(stdout, {"jsonrpc": "2.0", "id": ident, "result": _call_tool(data, name, params.get("arguments"))})
        elif notification:
            continue
        else:
            _error(stdout, ident, -32601, "method not found")
    return 0
