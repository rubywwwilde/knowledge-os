#!/usr/bin/env python3
"""Serve the local galaxica-m product tools on MCP stdio, one call at a time."""
from __future__ import annotations

import argparse
import contextlib
import io
import json
import logging
import sys
import uuid
import warnings
from pathlib import Path

import gm
from gm_mcp_scope import Denied, Grants

sys.path.insert(0, str(gm.HERE / "skills/galaxica-m-drift-sync/scripts"))
import code_map

PROTOCOL = "2025-11-25"
EXPORTS = ("md", "json", "mermaid")
PATHS = ("path", "record", "before", "after", "package_dir", *EXPORTS)
ABSOLUTE = {"type": "string", "description": "Absolute path under a launch grant, without links or .."}
STRINGS = {"type": "array", "items": {"type": "string"}, "default": []}


def tool(name, description, required, **optional):
    return {"name": name, "description": description, "inputSchema": {
        "type": "object", "additionalProperties": False, "required": required,
        "properties": {**dict.fromkeys(required, ABSOLUTE), **optional},
    }}


TOOLS = [
    tool("gm_check", "Read a project and report errors and notes.", ["path"]),
    tool("gm_snapshot", "Record a tree in a new file outside it. Never overwrite.", ["path", "record"]),
    tool("gm_compare", "Read two records. Report changes outside permitted relative paths.",
         ["before", "after"], permitted=STRINGS),
    tool("gm_inventory", "Inspect Python without execution. No exports by default. Optional Markdown, "
         "JSON and Mermaid destinations outside the package may be replaced.", ["package_dir"],
         slice_group={**STRINGS, "description": "Split these top-level groups one level deeper."},
         top={"type": "integer", "minimum": 0, "default": 20},
         focus={"type": "string", "description": "One slice. Omit for the full report."},
         matrix={"type": "boolean", "default": False},
         md=ABSOLUTE, json=ABSOLUTE, mermaid=ABSOLUTE,
         mermaid_min_refs={"type": "integer", "minimum": 0, "default": 0}),
]
SOURCE = [
    tool("gm_init", "Populate an empty or new project. Preserve existing .git.", ["path"]),
    tool("gm_sync", "Replace the project's methodology copy. Discards local edits.", ["path"]),
]


def trace(run, block, importance=8, **facts):
    fields = " ".join(f"{k}={v}" for k, v in facts.items())
    gm.log.log(logging.ERROR if importance == 10 else logging.INFO,
               "[IMP:%d][%s][%s] run=%s %s", importance, sys._getframe(1).f_code.co_name, block, run, fields)


class ProtocolError(Exception):
    def __init__(self, code=-32602, message="Invalid parameters"):
        self.code, self.message = code, message


def validate(schema, args):
    if not isinstance(args, dict) or not args.keys() >= set(schema["required"]):
        raise ProtocolError()
    types = {"integer": int, "boolean": bool, "string": str, "array": list}
    for name, value in args.items():
        rule = schema["properties"].get(name)
        if not rule or type(value) is not types[rule["type"]]:
            raise ProtocolError()
        if "minimum" in rule and value < rule["minimum"]:
            raise ProtocolError()
        for item in value if isinstance(value, list) else [value]:
            if isinstance(value, list) and not isinstance(item, str):
                raise ProtocolError()
            if isinstance(item, str) and ("\x00" in item or not item.isascii() and
                                          any(0xd800 <= ord(c) <= 0xdfff for c in item)):
                raise ProtocolError()


def authorize(scope, name, args, objects):
    for key, value in objects.items():
        path = Path(value)
        if path.anchor != "/" or ".." in path.parts:
            raise Denied("absolute_path_required")
        scope.check(path, write=key in (*EXPORTS, "record") or name in ("gm_init", "gm_sync"))
    if name == "gm_check":
        scope.documents(Path(args["path"]))
    if name in ("gm_init", "gm_sync"):
        scope.project_write(Path(args["path"]), sync=name == "gm_sync")
    if any(item.startswith("/") for item in args.get("permitted", [])):
        raise Denied("relative_permitted_required")


def inventory(scope, args, data):
    package = Path(args["package_dir"])
    options = code_map.cli().parse_args([str(package)])
    for key, value in args.items():
        setattr(options, key, Path(value) if key in PATHS else value)
    options.git_env = scope.git_environment(package)
    data["exports"] = {}

    def record(run, importance, block, **facts):
        # Keep details for the caller. Never log file names or free-form slice names.
        if block == "EXPORTED":
            key = facts["format"]
            data["exports"][key] = args[key]
        elif block == "FAILED":
            step = facts["step"]
            data["error"] = f"{step}: {facts['cause']} ({facts['error']})"
            if "item" in facts:
                data["error"] += " " + facts["item"]
            if step == "export":
                data["failed_export"] = next(k for k in EXPORTS if k in args and k not in data["exports"])
                data["inspect"] = "Inspect the failed destination and completed exports before retrying."
        if block not in ("STARTED", "FINISHED"):
            facts.pop("file", None)
            facts.pop("item", None)
            trace(run, block, importance, **facts)

    return code_map.main(options=options, run=data["run"], emit=record)


def dispatch(scope, name, args, data):
    run = data["run"]
    if name == "gm_inventory":
        return inventory(scope, args, data)
    if name == "gm_compare":
        return gm.cmd_compare(args["before"], args["after"], args.get("permitted", []), run)
    path = args["path"]
    if name == "gm_snapshot":
        return gm.cmd_snapshot(path, args["record"], run, scope.git_environment(Path(path)))
    if name == "gm_check":
        return gm.cmd_check(path, run, scope.check)
    return {"gm_init": gm.cmd_init, "gm_sync": gm.cmd_sync}[name](path, run)


def call(scope, name, args, run):
    objects = {k: args[k] for k in PATHS if k in args}
    data = {"run": run, "tool": name, "objects": objects}
    report = io.StringIO()
    step = "scope"
    try:
        authorize(scope, name, args, objects)
        trace(run, "GRANT", 9, tool=name, decision="allowed")
        step = "operation"
        trace(run, "DISPATCH", tool=name)
        # Single-threaded. Keep native reports and source parser warnings off the wire and log.
        with contextlib.redirect_stdout(report), warnings.catch_warnings():
            warnings.simplefilter("ignore")
            code = dispatch(scope, name, args, data)
        data["exit"] = code
        if "error" in data:
            outcome = "failed" if code == 1 or "failed_export" in data else "refused"
        else:
            outcome = "findings" if code else "clean"
            data["report"] = report.getvalue()
    except Denied as error:
        trace(run, "GRANT", 9, tool=name, decision="denied", step=step, cause=error)
        outcome = "refused"
        data["error"] = f"{error}. Check grants, real paths and protected destinations."
    except SystemExit as error:
        code = 1 if isinstance(error.code, str) else error.code
        message = getattr(error, "message", str(error))
        data.update(exit=code, error=message)
        outcome = "refused"
        if isinstance(error, gm.WriteFailure):
            outcome = "failed"
            data["inspect"] = "Inspect the named paths and any leftovers before retrying."
        trace(run, "COMMAND_FAILURE", 10, tool=name, step=step, cause=type(error).__name__, exit=code)
    except Exception as error:
        kind = type(error).__name__
        trace(run, "UNEXPECTED_FAILURE", 10, tool=name, step=step, kind=kind)
        outcome = "failed"
        data["error"] = f"{step} failed ({kind}). Check inputs and permissions."
        if step == "operation":
            data["exit"] = 1
            if name not in ("gm_compare", "gm_check"):
                data["inspect"] = "Effects uncertain. Inspect the listed destinations before retrying."
    data["outcome"] = outcome
    trace(run, "FINISHED", tool=name, outcome=outcome, exit=data.get("exit", "none"))
    text = data.get("report") or data["error"]
    if "inspect" in data:
        text += " " + data["inspect"]
    return {"content": [{"type": "text", "text": text}], "structuredContent": data,
            "isError": outcome in ("failed", "refused")}


class Session:
    def __init__(self, scope, source):
        self.scope = scope
        self.tools = {t["name"]: t for t in TOOLS + (SOURCE if source else [])}
        self.state = "new"

    def request(self, method, params, run):
        if method == "initialize" and self.state == "new":
            client = params.get("clientInfo")
            if not (isinstance(params.get("protocolVersion"), str)
                    and isinstance(params.get("capabilities"), dict) and isinstance(client, dict)
                    and all(isinstance(client.get(k), str) for k in ("name", "version"))):
                raise ProtocolError()
            self.state = "initializing"
            return {"protocolVersion": PROTOCOL, "capabilities": {"tools": {}},
                    "serverInfo": {"name": "galaxica-m", "version": gm.VERSION}}
        if method == "ping":
            return {}
        if self.state != "ready":
            raise ProtocolError(-32002, "Initialize the session first")
        if method == "tools/list":
            return {"tools": list(self.tools.values())}
        if method == "tools/call":
            name = params.get("name")
            if not isinstance(name, str) or name not in self.tools:
                raise ProtocolError(-32602, "Unknown or unavailable tool")
            if params.keys() - {"name", "arguments", "_meta"}:
                raise ProtocolError()
            args = params.get("arguments")
            validate(self.tools[name]["inputSchema"], args)
            return call(self.scope, name, args, run)
        raise ProtocolError(-32601, "Method not found")

    def receive(self, line):
        run = uuid.uuid4().hex[:8]
        identifier = None
        trace(run, "REQUEST")
        try:
            try:
                frame = json.loads(line.decode("utf-8"), parse_constant=invalid_constant, object_pairs_hook=unique)
            except (ValueError, RecursionError):
                raise ProtocolError(-32700, "Parse error")
            if not (isinstance(frame, dict) and frame.get("jsonrpc") == "2.0"
                    and isinstance(frame.get("method"), str)
                    and not frame.keys() - {"jsonrpc", "method", "params", "id"}
                    and ("id" not in frame or type(frame["id"]) in (int, str))):
                raise ProtocolError(-32600, "Invalid request")
            method = frame["method"]
            params = frame.get("params", {})
            if "id" not in frame:
                if method == "notifications/initialized" and self.state == "initializing" and isinstance(params, dict):
                    self.state = "ready"
                    trace(run, "READY", 9)
                return None
            identifier = frame["id"]
            if not isinstance(params, dict) or not isinstance(params.get("_meta", {}), dict):
                raise ProtocolError()
            result = self.request(method, params, run)
            if method != "tools/call":
                trace(run, "FINISHED", outcome="ok")
            return {"jsonrpc": "2.0", "id": identifier, "result": result}
        except ProtocolError as error:
            code, message = error.code, error.message
        except Exception as error:
            trace(run, "UNEXPECTED_FAILURE", 10, step="protocol", kind=type(error).__name__)
            code, message = -32603, "Internal error"
        trace(run, "FINISHED", 9, outcome="rejected", code=code)
        return {"jsonrpc": "2.0", "id": identifier, "error": {"code": code, "message": message, "data": {"run": run}}}


def invalid_constant(value):
    raise ValueError()


def unique(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError()
    return result


def main():
    logging.basicConfig(format="%(asctime)s %(message)s", level=logging.INFO)
    run = uuid.uuid4().hex[:8]
    trace(run, "STARTED", version=gm.VERSION)
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--read", action="append", default=[], metavar="DIR")
    parser.add_argument("--write", action="append", default=[], metavar="DIR")
    parser.add_argument("--source", action="store_true")
    args = parser.parse_args()
    try:
        scope = Grants(args.read, args.write, args.source)
    except (Denied, OSError) as error:
        trace(run, "FAILED", 10, step="launch", cause=error if isinstance(error, Denied) else type(error).__name__)
        return 2
    session = Session(scope, args.source)
    trace(run, "LISTENING", roots=len(scope.roots), writable=len(scope.write), tools=len(session.tools))
    try:
        for line in sys.stdin.buffer:
            reply = session.receive(line)
            if reply is not None:
                print(json.dumps(reply, ensure_ascii=True, allow_nan=False), flush=True)
    finally:
        trace(run, "SHUTDOWN")
    return 0


if __name__ == "__main__":
    sys.exit(main())
