"""SPEC-018 (T-023): the module service started alone (no host), for the cases that never reach the model.

    python scenarios/check_t023_service.py ROOT FIXTURE_DIR

Starts `memory-os serve` over a new empty instance with the text role pointed at a closed loopback port (a window that
reaches a model would fail as unreachable, so a request is visible), submits each uncuttable fixture by its absolute path
over HTTP and reads the item, the event feed and the service's own stderr log. Prints verdicts only. Fictional files only.
"""
import json
import os
import subprocess
import sys
from hashlib import sha256
from pathlib import Path
from time import monotonic, sleep
from urllib.request import Request, urlopen

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import check_t021_criteria as c  # noqa: E402
from service_env import clean_environment  # noqa: E402

CASES = (("long-line", "long_line", "paragraph"), ("uncuttable", "no_neutral_cut", "paragraph"),
         ("protected-fence", "protected_block", "fence"), ("protected-list", "protected_block", "bullet_list"),
         ("protected-quote", "protected_block", "blockquote"), ("protected-table", "protected_block", "table"),
         ("protected-html", "protected_block", "html_block"))


def call(base, token, method, route, body=None):
    request = Request(base + route, method=method, data=None if body is None else json.dumps(body).encode(),
                      headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"})
    with urlopen(request, timeout=30) as reply:
        return json.loads(reply.read())


def main(root, fixtures):
    root = Path(root).resolve()
    root.mkdir(mode=0o700, exist_ok=True)
    instance = root / "instance"
    instance.mkdir()
    token = "t023" + sha256(os.urandom(16)).hexdigest()[:40]
    env = clean_environment(MEMORY_OS_DOOR_TOKEN=token, MEMORY_OS_TEXT_MODEL="gpt-6.1-terra",
                            MEMORY_OS_TEXT_ENDPOINT="http://127.0.0.1:9/v1")
    env.pop("PYTHONPATH", None)
    err = (root / "service.stderr").open("wb")
    process = subprocess.Popen([str(HERE.parent / ".venv/bin/memory-os"), "serve", "--instance", str(instance), "--port", "0"],
                               stdout=subprocess.PIPE, stderr=err, env=env, cwd=str(HERE.parent))
    try:
        ready = json.loads(process.stdout.readline())
        base = ready.get("url") or ready.get("base_url") or "http://127.0.0.1:%d" % ready["port"]
        for name, cause, block in CASES:
            path = Path(fixtures) / f"{name}.txt"
            data = path.read_bytes()
            digest = sha256(data).hexdigest()
            call(base, token, "POST", "/v1/notes", {"path": str(path), "format": "text", "expected_sha256": digest})
            started = monotonic()
            while monotonic() - started < 120:
                item = call(base, token, "GET", f"/v1/notes/{digest}")
                if item.get("final"):
                    break
                sleep(0.2)
            describe = item["stages"]["describe"]
            base_note = item["note"]["markdown"]
            log = [line for line in (root / "service.stderr").read_text().splitlines() if digest[:8] in line or "SECTION_WINDOW_UNCUT" in line]
            uncut = [l for l in log if "[SECTION_WINDOW_UNCUT]" in l and f"cause={cause}" in l and f"block_type={block}" in l]
            failed = [l for l in (root / "service.stderr").read_text().splitlines() if "[DESCRIPTION_FAILED]" in l and "reason=section_map_limit" in l]
            requests = [l for l in (root / "service.stderr").read_text().splitlines() if "[SECTION_MODEL_REQUEST]" in l]
            ok = (describe["state"] == "failed" and describe.get("reason") == "section_map_limit" and len(uncut) >= 1 and bool(failed)
                  and not requests and "section_map_version" not in base_note.split("\n---\n", 1)[0])
            extra = ["longest_line=70000" in uncut[-1]] if cause == "long_line" and uncut else []
            c.verdict(f"service:{name}", ok and all(extra), describe=[describe["state"], describe.get("reason")], uncut_events_named_as_spec=len(uncut),
                      description_failed_events=len(failed), model_requests=len(requests), note_sha256=item["note"]["sha256"][:16])
        # order in the service log: UNCUT before DESCRIPTION_FAILED, per item
        lines = (root / "service.stderr").read_text().splitlines()
        order = [("U" if "[SECTION_WINDOW_UNCUT]" in l else "F") for l in lines if "[SECTION_WINDOW_UNCUT]" in l or "[DESCRIPTION_FAILED]" in l]
        c.verdict("service:event_order", order == ["U", "F"] * len(CASES), order="".join(order))
    finally:
        process.terminate()
        process.wait(timeout=15)
        err.close()
    return c.finish()


if __name__ == "__main__":
    sys.exit(main(sys.argv[1], sys.argv[2]))
