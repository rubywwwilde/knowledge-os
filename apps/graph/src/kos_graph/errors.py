"""Errors of the module, each with the exit code and refusal event the shared tables give it."""

from __future__ import annotations


class GraphError(Exception):
    exit_code = 5
    event = "RUN_FAILED"

    def __init__(self, reason: str, **fields):
        super().__init__(reason)
        self.reason = reason
        self.fields = fields


class UsageError(GraphError):
    exit_code = 2


class StoreRefused(GraphError):
    event = "STORE_REFUSED"

    def __init__(self, reason: str, **fields):
        super().__init__(reason, **fields)
        self.exit_code = {"in_use": 3}.get(reason, 5)


class TestLakeRefused(GraphError):
    __test__ = False
    exit_code = 4
    event = "TEST_LAKE_REFUSED"


class RegistryRefused(GraphError):
    exit_code = 6
    event = "REGISTRY_REFUSED"

    def __init__(self, reason: str, key: str = "-", **fields):
        super().__init__(reason, **({"key": key} if "release" not in fields else {}), **fields)   # a key born in a release is named by `release` and `entry`
        self.key = key
        if reason == "registry_id_missing":
            self.exit_code = 5


class InputRefused(GraphError):
    exit_code = 6
    event = "INPUT_REFUSED"


class LakeError(GraphError):
    exit_code = 5
    event = "LAKE_FAILED"
    logged = False


class LakeRefused(LakeError):
    """The app refused a tool call; the message is the app's own."""

    def __init__(self, message: str, tool: str = "-"):
        super().__init__("refused", tool=tool)
        self.message = message


class LakeServerFault(LakeError):
    """SPEC-100: the app's server failed inside a tool (the MCP framework's own internal-error text), not a refusal of the call. No
    handler that takes a refusal as an answer catches it: the command stops at that call (exit 5)."""

    def __init__(self, tool: str = "-"):
        super().__init__("server_fault", tool=tool)


class LakeProtocolError(LakeError):
    def __init__(self, message: str = "", tool: str = "-"):
        super().__init__("protocol", tool=tool)
        self.message = message


class LakeNoteUnavailable(LakeError):
    """The app answered, and cannot say now what note this one file or content has. That note is not done; the run goes on with the others."""

    def __init__(self, message: str = "", tool: str = "-"):
        super().__init__("identity_unavailable", tool=tool)
        self.message = message


class LakeUnreachable(LakeError):
    def __init__(self, deadline: bool = False, tool: str = "-"):
        super().__init__("deadline" if deadline else "unreachable", tool=tool)


class LakeAddressRefused(LakeError):
    exit_code = 4

    def __init__(self):
        super().__init__("not_loopback")


class InboxRefused(GraphError):
    """An inbox decision refused (SPEC-074): exit 6, `INBOX_REFUSED` with the entry and the reason, nothing written."""
    exit_code = 6
    event = "INBOX_REFUSED"

    def __init__(self, reason: str, entry: str = "-", **fields):
        super().__init__(reason, entry=entry, **fields)
        self.entry = entry


class TypesRefused(GraphError):
    """`types apply` refused before any write (SPEC-074): `by_missing`, `basis_missing`, `preview_stale`, `backfill_over_limit`;
    exit 6, `TYPES_REFUSED` with the reason."""
    exit_code = 6
    event = "TYPES_REFUSED"


class MaterialCheckFailed(GraphError):
    """SPEC-104 A4: the relabel of the runs' material could not read a source's note for a reason that passes by itself (the Lake
    unreachable or faulting, the pipeline unavailable): exit 5, `reason` `material_check_failed`; no note run starts."""
    exit_code = 5

    def __init__(self):
        super().__init__("material_check_failed")
