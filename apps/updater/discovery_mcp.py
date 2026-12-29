"""Read-only local MCP over stdio. The caller cannot select a directory or an upgrade."""
import hashlib
import json
import sys
import uuid

import discovery

TOOL = {
    "name": "list_installations",
    "description": ("List recognizable Knowledge OS LaunchAgents in the current user's "
                    "~/Library/LaunchAgents, including stopped services. Checks process ownership "
                    "and checkout metadata only. Never selects or upgrades an installation."),
    "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
    "annotations": {"readOnlyHint": True, "openWorldHint": False},
}


class ProtocolError(Exception):
    def __init__(self, code, message):
        self.code = code
        self.message = message


def unique_object(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("duplicate key")
    return result


def invalid_number(value):
    # The JSON decoder otherwise accepts NaN and infinities.
    raise ValueError("invalid number")


def request_ref(identifier):
    # A caller-chosen string may contain sensitive data or forged log lines.
    if isinstance(identifier, str):
        return hashlib.sha256(json.dumps(identifier).encode()).hexdigest()[:16]
    return identifier


class Session:
    def __init__(self):
        self.state = "new"

    def request(self, method, params):
        if not isinstance(params, dict) or not isinstance(params.get("_meta", {}), dict):
            raise ProtocolError(-32602, "Invalid parameters")
        if method == "ping":
            return {}
        if method == "initialize" and self.state == "new":
            client = params.get("clientInfo")
            if not (isinstance(params.get("protocolVersion"), str)
                    and isinstance(params.get("capabilities"), dict) and isinstance(client, dict)
                    and all(isinstance(client.get(k), str) for k in ("name", "version"))):
                raise ProtocolError(-32602, "Invalid initialize parameters")
            self.state = "initializing"
            return {"protocolVersion": "2025-06-18", "capabilities": {"tools": {}},
                    "serverInfo": {"name": "knowledge-os-discovery", "version": "1"}}
        if self.state != "ready":
            raise ProtocolError(-32002, "Initialize the session first")
        if method == "tools/list":
            return {"tools": [TOOL]}
        if method != "tools/call":
            raise ProtocolError(-32601, "Method not found")
        if params.get("name") != TOOL["name"]:
            raise ProtocolError(-32602, "Unknown tool")
        if params.keys() - {"name", "arguments", "_meta"} or params.get("arguments", {}) != {}:
            raise ProtocolError(-32602, "list_installations accepts no arguments")

        try:
            data = discovery.inventory()
        except discovery.DiscoveryError as error:
            data = {"operationId": error.operation_id, "error": str(error)}
        return {"structuredContent": data, "isError": "error" in data,
                "content": [{"type": "text", "text": json.dumps(data, ensure_ascii=False)}]}

    def receive(self, line):
        identifier = None
        try:
            try:
                frame = json.loads(line.decode("utf-8"), object_pairs_hook=unique_object, parse_constant=invalid_number)
            except (ValueError, RecursionError):
                raise ProtocolError(-32700, "Parse error")
            if not (isinstance(frame, dict) and frame.get("jsonrpc") == "2.0"
                    and isinstance(frame.get("method"), str)
                    and not frame.keys() - {"jsonrpc", "method", "params", "id"}
                    and ("id" not in frame or type(frame["id"]) in (int, str))):
                raise ProtocolError(-32600, "Invalid request")
            method, params = frame["method"], frame.get("params", {})
            if "id" not in frame:
                if method == "notifications/initialized" and self.state == "initializing" and isinstance(params, dict):
                    self.state = "ready"
                return None
            identifier = frame["id"]
            result = self.request(method, params)
        except ProtocolError as error:
            code, message = error.code, error.message
        except Exception:
            code, message = -32603, "Internal error"
        else:
            operation = result.get("structuredContent", {}).get("operationId") or uuid.uuid4().hex
            failed = result.get("isError", False)
            discovery.log(operation, "MCP_RESPONSE", importance=10 if failed else 9,
                          request_id=request_ref(identifier), outcome="failed" if failed else "ok")
            return {"jsonrpc": "2.0", "id": identifier, "result": result}

        operation = uuid.uuid4().hex
        discovery.log(operation, "MCP_REFUSED", importance=10 if code == -32603 else 9,
                      request_id=request_ref(identifier), code=code)
        return {"jsonrpc": "2.0", "id": identifier,
                "error": {"code": code, "message": message, "data": {"operationId": operation}}}


def serve():
    session = Session()
    operation = uuid.uuid4().hex
    discovery.log(operation, "MCP_READY", tools=1)
    try:
        for line in sys.stdin.buffer:
            reply = session.receive(line)
            if reply is not None:
                print(json.dumps(reply), flush=True)
    finally:
        discovery.log(operation, "MCP_STOPPED")
    return 0
