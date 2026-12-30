"""Prepare the ordinary launcher offline, then verify the committed service (SPEC-349)."""
from __future__ import annotations

import hashlib
import http.client
import json
import os
import plistlib
import shutil
import socket
import sqlite3
import subprocess
import sys
import time
from pathlib import Path

import ops
import store_copy
import updater


def _path(env, tools_bin=None):
    path = env.get("PATH", "/usr/bin:/bin:/usr/sbin:/sbin")
    if any(not os.path.isabs(folder) for folder in path.split(os.pathsep)):
        raise RuntimeError("unsupported_tool_path")
    if tools_bin is not None:
        # Use the same verified uv that prepared the two environments, including
        # when the old job's PATH contains another version. Node stays absolute.
        folder = Path(tools_bin)
        uv = folder / "uv"
        if (not folder.is_absolute() or os.pathsep in str(folder) or uv.resolve() != uv
                or not uv.is_file() or not os.access(uv, os.X_OK)):
            raise RuntimeError("uv_missing")
        return f"{folder}:{path}"
    if shutil.which("uv", path=path):
        return path
    uv = shutil.which("uv")
    if not uv or not os.path.isabs(uv):
        raise RuntimeError("uv_missing")
    return f"{Path(uv).parent}:{path}"


def _external_paths(ctx):
    # Only the mention types file follows later restores inside the store.
    locations = [ctx["source"], *ctx["roots"].values()]
    for key in ("SEARCH_EMBEDDING_MODEL", "SEARCH_RERANKER_MODEL", "MEMORY_OS_LOCAL_DOCUMENT_PANDOC",
                "MEMORY_OS_DOCLING_PYTHON", "MEMORY_OS_DOCLING_TOKENIZER", "MEMORY_OS_GRANITE_PYTHON",
                "MEMORY_OS_GRANITE_WEIGHTS", "TMPDIR", "UV_CACHE_DIR"):
        value = ctx["env"].get(key)
        if value and (not os.path.isabs(value) or any(store_copy.below(Path(value).resolve(), root) is not None
                                                      for root in locations)):
            raise RuntimeError("unsupported_tool_path")


def preflight(ctx):
    """Check the new app with the installed Node before stopping anything. Never import main.ts here."""
    env, apps = ctx["env"], ctx["clone"] / "apps"
    if any(key in env for key in ("KWIZ_PROFILE", "KWIZ_CONVERSION", "KWIZ_READBACK", "KWIZ_UPDATER_STATE",
                                  "KWIZ_RELEASE_COMMIT", "KWIZ_RELEASE_MANIFEST_DIGEST", "MEMORY_OS_PAUSE_FILE")):
        raise RuntimeError("already_managed_or_protected")
    if env.get("KOS_LOCAL_MODELS_ONLY", "1") != "1":
        raise RuntimeError("invalid_local_models_policy")
    if not (apps / "web/dist/index.html").is_file():
        raise RuntimeError("web_build_missing")
    required = ("launcher.py", "updater.py", "ops.py", "store_copy.py", "care.py", "release.py", "Update.command", "Status.command", "store")
    if not all((apps / "updater" / name).is_file() for name in required):
        raise RuntimeError("updater_files_missing")
    _external_paths(ctx)
    for key in ("StandardOutPath", "StandardErrorPath"):
        value = ctx["old"].get(key)
        if value and (not os.path.isabs(value) or store_copy.remap(str(Path(value).resolve()), ctx["roots"], ctx["roots"])):
            raise RuntimeError("unsupported_log_path")
    _types_file(ctx, ctx["roots"])
    node = ctx["old"]["ProgramArguments"][0]
    probe = ('import "./apps/server/src/Workspaces.ts"; import "./apps/server/src/KwizSetup.ts"; '
             'if (Number(process.versions.node.split(".")[0]) < 24) process.exit(1)')
    try:
        result = subprocess.run([node, "--input-type=module", "--eval", probe], cwd=ctx["clone"],
                                env={"PATH": _path(env, ctx.get("tools_bin"))}, capture_output=True, timeout=30)
    except (OSError, subprocess.SubprocessError):
        raise RuntimeError("node_runtime_unavailable") from None
    if result.returncode != 0:
        raise RuntimeError("node_or_dependencies_incompatible")


def _types_file(ctx, roots):
    value = ctx["env"].get("MEMORY_OS_MENTION_TYPES_FILE")
    if not value:
        return None
    if not os.path.isabs(value) or not Path(value).is_file():
        raise RuntimeError("unsupported_mention_types_path")
    path = str(Path(value).resolve())
    if store_copy.below(path, ctx["source"]) is not None:
        raise RuntimeError("unsupported_mention_types_path")
    mapped = store_copy.remap(path, ctx["roots"], roots)
    if mapped and not Path(mapped).is_file():
        raise RuntimeError("mention_types_missing")
    return mapped or value


def _document(ctx, roots):
    state, clone, old = ctx["state"], ctx["clone"], ctx["old"]
    env = dict(ctx["env"], PATH=_path(ctx["env"], ctx.get("tools_bin")), DATA_DIR=roots["data"], BLOB_DIR=roots["blob"],
               GRAPH_DATA_DIR=roots["graph"], WEB_DIR=str(clone / "apps/web/dist"), PORT=str(ctx["port"]))
    types = _types_file(ctx, roots)
    if types:
        env["MEMORY_OS_MENTION_TYPES_FILE"] = types
    elif not os.path.lexists(Path(roots["graph"]) / "mention-types.json"):
        # The format-2 reader opens the file on each description. Reserve the path
        # before launch, without enabling a pre-existing, unselected registry.
        env.setdefault("MEMORY_OS_MENTION_TYPES_FILE", str(Path(roots["graph"]) / "mention-types.json"))
    if not (Path(roots["data"]) / "models.toml").exists():
        env.setdefault("KOS_LOCAL_MODELS_ONLY", "1")
    arguments = [sys.executable, str(state / "launcher.py"), "--state", str(state), "--",
                 old["ProgramArguments"][0], "apps/server/src/main.ts"]
    return dict(old, WorkingDirectory=str(clone), ProgramArguments=arguments, EnvironmentVariables=env,
                KeepAlive={"SuccessfulExit": False}, RunAtLoad=True)


def _manifest(ctx, info):
    """Bind the service's release digest to this attempt and its verified source copy."""
    manifest = {"id": ctx["id"], "source": ctx["release"], "target": ctx["target"],
                "backup": info["digest"], "roots": info["roots"]}
    if "whole_store_copy" in info:  # Preserve the binding of earlier committed upgrades.
        manifest["whole_store_copy"] = info["whole_store_copy"]
    return json.dumps(manifest, sort_keys=True).encode()


def _first_backup(ctx, info, worker, document):
    """Seal a recovery point of the new schema while only the old installation can be rearmed."""
    installed = store_copy.Context(ctx["state"], ctx["clone"])
    if (not installed.ready or installed.roots != info["roots"] or installed.backups != ctx["backups"]
            or installed.pointer["install"] != installed.install or store_copy.disks_missing(ctx["state"])):
        raise RuntimeError("active_store_mismatch")
    # The public plist is inert during adoption and cannot tell Ops which port to check.
    hooks = store_copy.Hooks(ctx["state"], ctx["clone"], ctx["port"], None)
    hooks.launch = document
    ctx["emit"]("WHOLE_STORE_COPY_STARTED")
    try:
        store_copy.prove_stopped(installed.roots, hooks)
        captured = store_copy.capture_closed(installed, hooks)
        digest = store_copy.sha256_file(Path(captured["folder"]) / store_copy.COPY_FILE)
        record = worker._verified_update_copy(captured["id"], digest)
        if (record != {key: value for key, value in captured.items() if key != "folder"}
                or record["release"] != ctx["target"] or record["install"] != installed.install
                or record["roots"] != installed.roots
                or record["history_heads"] != {"-": info["counts"]["history_head"]}
                or record["counts"]["originals_checked"] != info["counts"]["originals_checked"]):
            raise store_copy.CopyError("copy_mismatch")
        store_copy.record_copy(installed, record)
    except (store_copy.CopyError, store_copy.Refusal, OSError, sqlite3.Error) as problem:
        reason, _ = store_copy.reason_of(problem)
        ctx["emit"]("WHOLE_STORE_COPY_FAILED", reason=reason)
        raise RuntimeError(reason if reason in ("insufficient_space", "store_in_use", "store_changed")
                           else "incomplete_backup") from None
    receipt = {"id": record["id"], "digest": digest}
    ctx["emit"]("WHOLE_STORE_COPY_VERIFIED", copy_id=record["id"], digest=digest,
                originals=record["counts"]["originals_checked"])
    return receipt


def prepare(ctx, info):
    """Install setup's files in the new run only. The caller owns the real plist and every launchctl operation."""
    clone, state = ctx["clone"], ctx["state"]
    config = updater.Config(clone, state, ctx["plist"])
    if state.exists():
        raise RuntimeError("state_already_exists")
    document = _document(ctx, info["roots"])
    # Give setup only the roots and port. It cannot read the live plist while restart is disarmed.
    scratch = ctx["run"] / "roots.plist"
    values = {key: document["EnvironmentVariables"][key] for key in ("DATA_DIR", "BLOB_DIR", "GRAPH_DATA_DIR", "PORT")}
    store_copy.write_atomic(scratch, plistlib.dumps({"EnvironmentVariables": values}))
    try:
        installed = store_copy.setup_store(clone, state, scratch, ctx["backups"],
                                           lambda level, name, **fields: ctx["emit"](name))
    except (store_copy.Refusal, store_copy.CopyError) as problem:
        raise RuntimeError(problem.reason) from None
    if installed["roots"] != info["roots"]:
        raise RuntimeError("setup_roots_changed")
    setup = json.loads((state / "setup.json").read_bytes())
    setup["plist"] = str(ctx["plist"])
    setup["tools"] = updater.record_tools(config, Path(ctx["tools_bin"]) if ctx.get("tools_bin") else None, document)
    store_copy.write_atomic(state / "setup.json", json.dumps(setup, sort_keys=True).encode())
    source = clone / "apps/updater"
    store_copy.write_atomic(state / "launcher.py", (source / "launcher.py").read_bytes(), 0o755)
    binding = {"clone": str(clone), "plist": str(ctx["plist"])}
    store_copy.write_atomic(state / "launcher-config.json", json.dumps(binding).encode())
    updater.write_commands(config)
    store_copy.write_ops_settings(clone, state)
    store_copy.write_command_folder(source, state / "commands", config)
    worker = ops.Ops(state)
    if not worker.built():
        raise RuntimeError("incomplete_target_build")
    info["whole_store_copy"] = _first_backup(ctx, info, worker, document)
    manifest = _manifest(ctx, info)
    store_copy.write_atomic(state / "adoption.json", manifest)
    updater.write_release(config, ctx["target"], hashlib.sha256(manifest).hexdigest())
    store_copy.write_atomic(state / "launcher-installed", ctx["id"].encode())
    ctx["emit"]("LAUNCHER_PREPARED")
    return document


def _status(port):
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=3)
    try:
        connection.request("GET", "/operations/status")
        response = connection.getresponse()
        if response.status != 200:
            return {}
        return json.loads(response.read(2 << 20))
    finally:
        connection.close()


def _first_start(services):
    """Only a first child startup without a failure can outlast the ordinary service check. The rows tell it: each attempt counts
    in `starts`, and after a failed one the state is `restarting` or `stopped`. `latestError` cannot: it is the newest fault of
    any kind, so it may be one file's from before the upgrade, and that hides a failed start. The reason of a ready or starting
    child speaks only of the reading of its status."""
    if set(services) != {"pipeline", "search", "graph"}:
        return False
    if any(row.get("stopped") for row in services.values()):
        return False
    starting = set()
    for name in ("pipeline", "search"):
        row = services[name]
        if row.get("starts") != 1:
            return False
        if (row.get("phase"), row.get("state")) == ("starting", "starting") or (name == "search" and row.get("phase") == "stopping"):
            starting.add(name)      # the server closes search and starts it anew when it learns the pipeline's stream late
        elif row.get("phase") != "ready":
            return False
    graph = services["graph"]
    if graph.get("state") == "unavailable" and graph.get("reason") == "pipeline_not_ready":
        return "pipeline" in starting
    return bool(starting) and (graph.get("state") in ("idle", "busy", "disabled")
                               or graph.get("reason") in ops.Ops.NOT_RUNNING | ops.Ops.KEY_WAITED | ops.Ops.SETTINGS)


def settled_reason(services):
    """The reason of a graph that a setting keeps from running, for `healthy`: the earlier build judged it by the same settings, and it was not
    asked before it was closed. A graph "not set up" is none of these: its file is part of the store that was moved."""
    reason = (services.get("graph") or {}).get("reason")
    return reason if reason in ops.Ops.SETTINGS else None


def _failed_starts(state):
    """What the launcher writes when the server ends before it listens, and when it gives up starting it."""
    found = []
    for name in ("start-failures.json", "status.json"):
        try:
            found.append((state / name).read_bytes())
        except FileNotFoundError:
            found.append(None)
    return found


def check(ctx, info, running):
    """Only the committed launcher may answer this check. Never fall back to the old store. `running()`: the launcher's job is loaded
    and its process lives."""
    state = ctx["state"]
    installed = store_copy.Context(state, ctx["clone"])
    if (not installed.ready or installed.roots != info["roots"] or installed.pointer.get("install") != installed.install
            or store_copy.missing_store_files(installed.install, installed.roots)
            or store_copy.missing_active_histories(state, installed.pointer)):
        raise RuntimeError("active_store_mismatch")
    data = Path(installed.roots["data"])
    databases = (data / "mdfy-pipeline/door.sqlite3", data / "search/index.sqlite3",
                 Path(installed.roots["graph"]) / "graph.sqlite")
    if not all(path.is_file() for path in databases):
        raise RuntimeError("active_database_missing")
    manifest = _manifest(ctx, info)
    if (state / "adoption.json").read_bytes() != manifest:
        raise RuntimeError("adoption_manifest_changed")
    expected = {"commit": ctx["target"], "manifestDigest": hashlib.sha256(manifest).hexdigest()}
    checks = ops.Ops(state)
    started = time.monotonic()
    deadline = started + 60
    # A long history may be replayed before the HTTP listener opens. Sync, migration and index preparation can run in
    # sequence after it. Recheck the reason on each poll. Never renew the absolute limit on a restart.
    startup_seconds = 180
    starting = reported = opened = False
    failed_before = _failed_starts(state)       # of an earlier attempt
    reason = "service_unreachable"
    while True:
        now = time.monotonic()
        if now >= deadline:
            if not starting or now >= started + startup_seconds:
                break
            if not reported:
                ctx["emit"]("SERVICE_START_PENDING", limit_s=startup_seconds)
                reported = True
        before, starting = starting, False
        try:
            status = _status(ctx["port"])
            opened = True
            if status:
                if status.get("release") != expected:
                    raise RuntimeError("active_release_mismatch")
                reason = "service_unhealthy"
                services = status.get("services") or {}
                if ({"pipeline", "search", "graph"} <= services.keys()
                        and checks.healthy(status, info["counts"]["history_head"], settled_reason(services))):
                    ctx["emit"]("ACTIVE_GENERATION_VERIFIED")
                    return
                starting = _first_start(services)
        except socket.timeout:
            starting = before   # A loaded Mac answers late. That says nothing new about the children.
        except ConnectionRefusedError:
            if any(record is not None and record != earlier for record, earlier in zip(_failed_starts(state), failed_before)):
                break
            starting = not opened and running()
        except (OSError, ValueError, TypeError, AttributeError, sqlite3.Error, http.client.HTTPException):
            pass
        time.sleep(0.5)
    raise RuntimeError("service_preparing" if starting and not opened else reason)
