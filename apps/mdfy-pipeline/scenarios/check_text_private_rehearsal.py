"""Rehearse local capture and aggregate-only export with a real watch and synthetic input."""

import argparse
import json
import os
from pathlib import Path
from time import time
from unittest.mock import patch
from uuid import uuid4

import check_host_pipeline as probe

probe.Host.allow = probe.MODEL_VARIABLES  # this driver sets model variables in its own environment on purpose


def capture(work: Path):
    watch = work / ("watch-" + uuid4().hex)
    watch.mkdir()
    refused = watch / ("refused-" + uuid4().hex + ".md")
    unsettled = watch / ("unsettled-" + uuid4().hex + ".txt")
    fallback = watch / ("fallback-" + uuid4().hex + ".TXT")
    marker = ("fictional-body-" + uuid4().hex).encode() + b"\n"
    fallback.write_bytes(marker)
    refused.symlink_to(fallback.name)
    unsettled.write_bytes(b"Fictional file with a future timestamp.\n")
    now = time()
    os.utime(fallback, (now - 8, now - 8))
    sentinel_bytes = (watch.name.encode(), refused.name.encode(), unsettled.name.encode(),
                      fallback.name.encode(), marker.strip())

    # Keep the common host command and only replace its isolated Node preload.
    preload = work / "preload"
    preload.mkdir()
    (preload / "host_acceptance_driver.mjs").symlink_to(Path(__file__).with_name("text_private_driver.mjs").resolve())
    role_keys = {
        "MEMORY_OS_PAGE_MODEL", "MEMORY_OS_PAGE_ENDPOINT", "MEMORY_OS_TEXT_MODEL", "MEMORY_OS_TEXT_ENDPOINT",
        "MEMORY_OS_RESTRICT_MODEL_ACCESS", "MEMORY_OS_ALLOWED_SHA256", "MEMORY_OS_ALLOWED_PAGES",
        "MEMORY_OS_ALLOWED_MODEL", "OPENAI_API_KEY",
    }
    environment = {key: value for key, value in os.environ.items() if key not in role_keys}
    host = probe.Host(work, "host")
    expected_digest = probe.sha(marker)
    with patch.object(probe, "SCENARIOS", preload), patch.dict(os.environ, environment, clear=True), host.run():
        host.ready()
        assert not any(host.pipeline("/v1/status")["models"].values())
        host.watch(watch)
        result = host.result(expected_digest, success=True)
        assert result["describe"]["reason"] == "model_not_configured"
        assert host.content(expected_digest) == marker
        assert host.item(expected_digest)["note"]["sha256"] == result["markdownSha256"]
        assert result["bodySha256"] == expected_digest
        assert not host.versions(probe.sha(unsettled.read_bytes()))
        assert len(host.versions(expected_digest)) == 1

    diagnostics = (host.out.read_bytes() + host.err.read_bytes()).splitlines()
    expected_logs = (
        (b"couldn't read", refused.name.encode(), b"symbolic link"),
        (b"ahead of the server's clock", unsettled.name.encode()),
        (b"was copied in full", fallback.name.encode(), b"another volume"),
    )
    log_counts = [sum(all(part in line for part in parts) for line in diagnostics) for parts in expected_logs]
    assert log_counts == [1, 1, 1]
    trace = host.traces()
    assert any(row.get("source") == "python" and row["block"] == "RESULT_COMMITTED" for row in trace)
    assert any(row["block"] == "RESULT_VERIFIED" for row in trace)
    trace_bytes = json.dumps(trace).encode()
    assert all(sentinel not in trace_bytes for sentinel in sentinel_bytes)
    assert all(path.stat().st_mode & 0o077 == 0 for path in (work, host.root, host.out, host.err, host.control))

    summary = json.dumps({
        "watch_refusals_captured_locally": log_counts[0],
        "unsettled_sources_captured_locally": log_counts[1],
        "copy_fallbacks_captured_locally": log_counts[2],
        "verified_local_notes": 1,
        "vetted_pipeline_trace_records": len(trace),
        "sentinels_in_vetted_trace_or_export": 0,
    }, sort_keys=True)
    assert all(sentinel not in summary.encode() for sentinel in sentinel_bytes)
    return summary


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("workspace", type=Path, help="new local evidence directory outside version control")
    args = parser.parse_args()
    os.umask(0o077)
    workspace = args.workspace.resolve()
    if any((ancestor / ".git").exists() for ancestor in workspace.parents):
        parser.error("place the evidence directory outside version control")
    workspace.mkdir(mode=0o700)
    try:
        summary = capture(workspace)
    except Exception:
        # Preserve debugging detail locally. The shared terminal receives no paths, payloads or credentials.
        import traceback
        (workspace / "failure.log").write_text(traceback.format_exc())
        raise SystemExit("synthetic privacy rehearsal failed; inspect the isolated capture") from None
    (workspace / "summary.json").write_text(summary + "\n")
    print(summary)


if __name__ == "__main__":
    main()
