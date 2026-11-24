"""T-022 / SPEC-013 AC-8 driver: a wordless drawing on a mixed page, through the watched folder, real page role.

Each run starts its own isolated Knowledge OS host (a fresh store), watches a fresh folder, drops one fictional
PDF in it and reads the page requests at `counting_proxy.py`. The proxy forwards to the real endpoint; the
service is pointed at the proxy over loopback. Only counts and digests are saved. The returned descriptions of
the drawing are written to a separate private file (`--private`) for the Verifier to read; the saved record
holds a language verdict only for the cases the Verifier states with `--verdicts` afterwards.

  check_t022_language.py WORK_DIR --font TTF --private PRIVATE.json [--reference-src SRC] [--runs 5]
                         [--variant candidate|reference] [--cases ru,en,uk,mixed,scan]

`OPENAI_API_KEY` is read from the environment by this process only; the service never receives it.
`--reference-src` is the reference copy's `src/`; it is put first on `PYTHONPATH` of the service.
"""

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
from hashlib import sha256
from pathlib import Path
from time import sleep

import check_http_service as http
from check_host_pipeline import Host
from service_env import clean_environment
from counting_proxy import CountingProxy
from t022_fixtures import Font, cases

PAGE_MODEL = "gpt-6.1-terra"
UPSTREAM = "https://api.openai.com"


def service_env(port, reference_src):
    env = clean_environment()
    env.pop("PYTHONPATH", None)
    env.update(MEMORY_OS_PAGE_MODEL=PAGE_MODEL, MEMORY_OS_PAGE_ENDPOINT=f"http://127.0.0.1:{port}/v1",
               PYTHONDONTWRITEBYTECODE="1")
    if reference_src:
        env["PYTHONPATH"] = str(reference_src)
    return env


def visual_block(markdown):
    parts = markdown.split("### Visual content")
    return parts[1] if len(parts) > 1 else ""


def letters(text):
    cyr = len(re.findall(r"[А-Яа-яЁёІіЇїЄєҐґ]", text))
    lat = len(re.findall(r"[A-Za-z]", text))
    return cyr, lat


def run_one(work, proxy, variant, case, run, pdf, reference_src, private):
    label = f"{variant}-{case}-{run}"
    root = work / label
    root.mkdir()
    inbox = root / "inbox"
    inbox.mkdir()
    previous = os.environ.copy()
    configured = service_env(proxy.port, reference_src if variant == "reference" else None)
    os.environ.clear()
    os.environ.update(configured)
    proxy.label = label
    try:
        with Host(root, "host").run() as host:
            host.ready()
            status = host.pipeline("/v1/status")
            host.watch(inbox)
            digest = sha256(pdf).hexdigest()
            (inbox / "fiction.pdf").write_bytes(pdf)
            result = host.result(digest)
            item = host.item(digest)
            traces = [t for t in host.traces() if t.get("block") == "PAGE_MODEL_STARTED"]
            refused = [t for t in host.traces() if t.get("block") == "PAGE_MODEL_REFUSED"]
            note = item["note"]["markdown"] if item.get("note") else ""
    finally:
        os.environ.clear()
        os.environ.update(previous)
    records = proxy.take(label)
    block = visual_block(note)
    cyr, lat = letters(block)
    private[label] = block.strip()
    row = {
        "label": label, "variant": variant, "case": case, "run": run, "source_sha256": digest,
        "models_status": status["models"], "result_ok": bool(result.get("ok")),
        "convert_pages": item["stages"]["convert"].get("pages"), "convert_state": item["stages"]["convert"].get("state"),
        "describe_state": item["stages"]["describe"].get("state"),
        "page_model_started": [{k: v for k, v in t.items() if k in ("page", "language")} for t in traces],
        "page_model_started_keys": sorted({k for t in traces for k in t}),
        "page_model_refused": [{k: t.get(k) for k in ("page", "reason")} for t in refused],
        "requests": records,
        "visual_block_letters": {"cyrillic": cyr, "latin": lat, "characters": len(block.strip())},
    }
    print(label, json.dumps({"requests": len(records), "mode": [r["mode"] for r in records],
                             "sentence": [r["language_sentence"] for r in records],
                             "started": row["page_model_started"], "letters": row["visual_block_letters"],
                             "convert": row["convert_pages"], "refused": row["page_model_refused"]}), flush=True)
    return row


def standalone_trace(work, proxy, fixtures):
    """The service without the host: its own stderr shows the PAGE_MODEL_STARTED line as the module writes it."""
    rows = {}
    for case, pdf in fixtures.items():
        label = f"standalone-{case}"
        proxy.label = label
        env = service_env(proxy.port, None)
        http.ENV = {**env, "MEMORY_OS_DOOR_TOKEN": http.TOKEN}
        http.CLI = (sys.executable, "-B", "-m", "memory_os.cli", "serve")
        source = work / f"{label}.pdf"
        source.write_bytes(pdf)
        with http.service(work / f"{label}-instance", work, label, controlled=False) as server:
            server.submit(source)
            digest = sha256(pdf).hexdigest()
            for _ in range(240):
                reply = server.get(digest)
                if reply.get("final"):
                    break
                sleep(0.5)
        lines = [ln for ln in (work / f"{label}.log").read_text().splitlines() if "PAGE_MODEL_STARTED" in ln]
        rows[case] = {"started_lines": [ln[ln.index("[IMP"):].split(" operation_id=")[0] + " "
                                        + " ".join(w for w in ln.split() if w.startswith(("page=", "language=")))
                                        for ln in lines],
                      "requests": proxy.take(label)}
        print(label, json.dumps({"started": rows[case]["started_lines"],
                                 "sentence": [r["language_sentence"] for r in rows[case]["requests"]]}), flush=True)
    return rows


def invalid_language_refusal(work):
    """MEMORY_OS_VISUAL_LANGUAGE=xx: the service refuses to start with invalid_model_config."""
    outcomes = {}
    for name, extra in (("with_page_role", {"MEMORY_OS_PAGE_MODEL": PAGE_MODEL,
                                            "MEMORY_OS_PAGE_ENDPOINT": "http://127.0.0.1:9/v1"}),
                        ("without_roles", {})):
        instance = work / f"refusal-{name}"
        instance.mkdir()
        env = clean_environment()
        env.update(extra, MEMORY_OS_VISUAL_LANGUAGE="xx", MEMORY_OS_DOOR_TOKEN="t" * 40, PYTHONDONTWRITEBYTECODE="1")
        done = subprocess.run([sys.executable, "-B", "-m", "memory_os.cli", "serve", "--instance", str(instance),
                               "--port", "0"], env=env, capture_output=True, text=True, timeout=60)
        outcomes[name] = {"exit_code": done.returncode, "stdout_lines": len(done.stdout.splitlines()),
                          "stderr_mentions_invalid_model_config": "invalid_model_config" in done.stderr
                          or "invalid_model_config" in done.stdout,
                          "stderr_lines": len(done.stderr.splitlines())}
    return outcomes


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("work", type=Path)
    parser.add_argument("--font", type=Path, required=True)
    parser.add_argument("--private", type=Path, required=True, help="new file for the returned descriptions")
    parser.add_argument("--reference-src", type=Path)
    parser.add_argument("--variant", choices=("candidate", "reference"), default="candidate")
    parser.add_argument("--runs", type=int, default=5, help="runs of the Russian case")
    parser.add_argument("--cases", default="ru,en,uk,mixed,scan")
    parser.add_argument("--refusal", action="store_true")
    parser.add_argument("--standalone", action="store_true")
    args = parser.parse_args()
    key = os.environ.get("OPENAI_API_KEY", "")
    assert key, "OPENAI_API_KEY must be in the environment"
    assert not args.private.exists()
    args.work.mkdir()
    fixtures = cases(Font(args.font))
    for name, pdf in fixtures.items():
        (args.work / f"{name}.pdf").write_bytes(pdf)
    rows, private = [], {}
    with CountingProxy(UPSTREAM, key, record_path=args.work / "proxy.jsonl") as proxy:
        for case in args.cases.split(","):
            for run in range(1, args.runs + 1 if case in ("ru", "ru_white") else 2):
                rows.append(run_one(args.work, proxy, args.variant, case, run, fixtures[case],
                                    args.reference_src, private))
    standalone = None
    if args.standalone:
        with CountingProxy(UPSTREAM, key, record_path=args.work / "proxy-standalone.jsonl") as proxy:
            standalone = standalone_trace(args.work, proxy, fixtures)
    out = {"standalone": standalone, "variant": args.variant, "fixtures": {k: sha256(v).hexdigest() for k, v in fixtures.items()}, "rows": rows}
    if args.refusal:
        out["invalid_language_refusal"] = invalid_language_refusal(args.work)
    (args.work / "result.json").write_text(json.dumps(out, indent=1))
    args.private.write_text(json.dumps(private, ensure_ascii=False, indent=1))
    shutil.rmtree(args.work / "tmp", ignore_errors=True)


if __name__ == "__main__":
    main()
