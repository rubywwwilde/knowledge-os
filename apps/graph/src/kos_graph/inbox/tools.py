"""The contract of the inbox's tools, defined once (SPEC-074 "The MCP server of the module"; DEC-076): names, descriptions, input
schemas, the check of arguments and the call of the same function a command calls. `kos_graph/mcp_server.py` serves it over
standard input and output; the app relays the same names and schemas in a later week.
"""

from __future__ import annotations

from kos_graph.errors import GraphError, InboxRefused, RegistryRefused
from kos_graph.inbox import service
from kos_graph.store import Store

STR = {"type": "string"}
STRS = {"type": "array", "items": STR}


def _schema(properties: dict, required=()) -> dict:
    out = {"type": "object", "properties": properties, "additionalProperties": False}
    if required:
        out["required"] = list(required)
    return out


BY = {"by": STR, "basis": STR}
STATUS_ENUM = {"type": "array", "items": {"type": "string", "enum": list(service.STATUSES)}}

TOOLS = [
    {"name": "inbox_list", "description": "List the inbox's entries of the given statuses (default pending and accepted). Each entry has "
                                           "notes and instances (the latest reading of each note) and notes_ever and instances_ever (any earlier "
                                           "reading, each note counted by the latest reading that saw the entry); builtin is the name of the app's "
                                           "built-in type the entry's own name meets (such an entry is advised to be rejected), else null.",
     "inputSchema": _schema({"status": STATUS_ENUM})},
    {"name": "inbox_show", "description": "One entry with its definitions, notes, examples and similar registry types. An example with "
                                           "earlier: true comes from an earlier reading of its note (the entry has no instance in the latest "
                                           "readings); the note may have changed since. When the entry's instances is 0, notes and the examples "
                                           "come from earlier readings.",
     "inputSchema": _schema({"entry": STR, "examples": {"type": "integer", "minimum": 1, "maximum": 10}}, ["entry"])},
    {"name": "inbox_accept", "description": "Accept an entry as a type of the open release; the fields may rename it, give its "
                                             "key, parent, definition, aliases, domain and range.",
     "inputSchema": _schema({"entry": STR, **BY, "name": STR, "key": STR, "parent": STR, "definition": STR, "aliases": STRS,
                             "domain": STRS, "range": STRS}, ["entry"])},
    {"name": "inbox_merge", "description": "Merge an entry into a registry type (as an alias) or into another open entry. With inverse, a link entry "
                                            "whose instances run opposite to a registry link class is merged into it: no alias, its links filled "
                                            "with the endpoints swapped.",
     "inputSchema": _schema({"entry": STR, "into": STR, "inverse": {"type": "boolean"}, **BY}, ["entry", "into"])},
    {"name": "inbox_defer", "description": "Leave an entry out of the default list; it still gathers instances.",
     "inputSchema": _schema({"entry": STR, **BY}, ["entry"])},
    {"name": "inbox_reject", "description": "Reject an entry: the model is told not to propose it again.",
     "inputSchema": _schema({"entry": STR, **BY}, ["entry"])},
    {"name": "inbox_reopen", "description": "Put a deferred, accepted, rejected or type-merged entry back to pending.",
     "inputSchema": _schema({"entry": STR, **BY}, ["entry"])},
    {"name": "inbox_add", "description": "Add a type of the owner's own, or a pack of types (the pack's TOML text).",
     "inputSchema": _schema({**BY, "pack": STR, "kind": {"type": "string", "enum": ["object_type", "link_type"]},
                             "level": {"type": "string", "enum": ["root", "subtype"]}, "name": STR, "definition": STR,
                             "parent": STR, "widens": STR, "key": STR, "aliases": STRS, "domain": STRS, "range": STRS})},
    {"name": "types_preview", "description": "What applying the open release would do: the release, the fills from the draft, the backfill and the digest the apply needs.",
     "inputSchema": _schema({"price_in": {"type": "number"}, "price_out": {"type": "number"},
                             "route": {"type": "string", "enum": ["direct", "harness", "auto"]}})},
    {"name": "registry_show", "description": "The composed registry of the store with its recorded file set.",
     "inputSchema": _schema({"format": {"type": "string", "enum": ["json"]}})},
]
BY_NAME = {t["name"]: t for t in TOOLS}
WRITING = {"inbox_accept", "inbox_merge", "inbox_defer", "inbox_reject", "inbox_reopen", "inbox_add"}


class InvalidArguments(Exception):
    def __init__(self, field: str):
        super().__init__(field)
        self.field = field


def _type_ok(spec: dict, value) -> bool:
    kind = spec["type"]
    if kind == "string":
        return isinstance(value, str) and ("enum" not in spec or value in spec["enum"])
    if kind == "integer":
        return isinstance(value, int) and not isinstance(value, bool) and spec.get("minimum", value) <= value <= spec.get("maximum", value)
    if kind == "boolean":
        return isinstance(value, bool)
    if kind == "number":
        return isinstance(value, (int, float)) and not isinstance(value, bool)
    if kind == "array":
        return isinstance(value, list) and all(_type_ok(spec["items"], v) for v in value)
    return False


def check_arguments(tool: str, args) -> dict:
    """The arguments against the tool's input schema; raises `InvalidArguments(field)`."""
    schema = BY_NAME[tool]["inputSchema"]
    if args is None:
        args = {}
    if not isinstance(args, dict):
        raise InvalidArguments("arguments")
    for name in args:
        if name not in schema["properties"]:
            raise InvalidArguments(name)
    for name in schema.get("required", []):
        if name not in args:
            raise InvalidArguments(name)
    for name, value in args.items():
        if not _type_ok(schema["properties"][name], value):
            raise InvalidArguments(name)
    return args


def _kwargs(tool: str, a: dict) -> dict:
    """The arguments as the function takes them (the schema's `range` is the function's `range` too)."""
    return dict(a)


def call(tool: str, args: dict, data: str, run_id: str) -> dict:
    """One call of a tool, as one command run: the answer object (with `run_id`), or the refusal as an exception."""
    a = check_arguments(tool, args)
    if tool in ("inbox_list", "inbox_show", "registry_show", "types_preview"):
        store = Store.open(data, write=False)
        try:
            if tool == "inbox_list":
                answer = service.inbox_list(store, a.get("status"))
            elif tool == "inbox_show":
                answer = service.inbox_show(store, a["entry"], a.get("examples", 5))
            elif tool == "types_preview":
                from kos_graph.inbox import types_commands
                if ("price_in" in a) != ("price_out" in a):
                    raise InvalidArguments("price_out" if "price_in" in a else "price_in")
                answer = types_commands.read_preview(store, [], a.get("price_in"), a.get("price_out"), route=a.get("route", "auto"))
            else:
                from kos_graph import registry as registry_mod, registry_show
                answer = registry_show.describe(registry_mod.compose_for_store(store, [], False, writing=False).registry,
                                                store.schema_version)
        finally:
            store.close()
        return {"run_id": run_id, **answer}
    fn = {"inbox_accept": service.inbox_accept, "inbox_merge": service.inbox_merge, "inbox_defer": service.inbox_defer,
          "inbox_reject": service.inbox_reject, "inbox_reopen": service.inbox_reopen, "inbox_add": service.inbox_add}[tool]
    store = Store.open(data)
    try:
        store.start_run(run_id, f"mcp:{tool}")
        try:
            answer = fn(store, run_id, **_kwargs(tool, a))
        except GraphError as error:
            store.end_run(run_id, "refused", error.reason)
            raise
        store.end_run(run_id, "done", "{}")
    finally:
        store.close()
    return {"run_id": run_id, **answer}


def refusal(error: Exception) -> dict:
    """The structured content of an `isError` result."""
    if isinstance(error, InvalidArguments):
        return {"reason": "invalid_arguments", "field": error.field}
    if isinstance(error, InboxRefused):
        return {"reason": error.reason, **error.fields}
    if isinstance(error, RegistryRefused):
        return {"reason": error.reason, "key": error.key, **{k: v for k, v in error.fields.items() if k != "key"}}
    if isinstance(error, GraphError):
        return {"reason": error.reason}
    return {"reason": "unforeseen"}
