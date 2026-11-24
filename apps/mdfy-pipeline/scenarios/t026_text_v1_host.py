"""SPEC-020 AC-8 (T-026): give exported invented text v1 notes to the host's `verifyNote` with kind `text`.

Like `check_host_validator.py` the host is not edited: this script writes one temporary vitest file into the server
package, runs it and removes it in every case. For each note it prints whether the host accepted it, whether the
SHA-256 `verifyNote` computed (`markdownSha256`) equals the SHA-256 of the file taken before the check, and the
header version keys. Counts, digests and reasons only; no note text.

    python scenarios/t026_text_v1_host.py NOTE.md [NOTE.md ...]
"""
import json
import os
import re
import subprocess
import sys
import tempfile
from hashlib import sha256
from pathlib import Path

from check_host_pipeline import REPO

SERVER = REPO / "apps" / "server"
TEMPORARY = SERVER / "src" / "ZzT026TextV1.test.ts"
TEST = r'''import { createHash } from "node:crypto"
import { readFileSync, writeFileSync } from "node:fs"
import { it } from "vitest"
import { verifyNote } from "./PipelineResult.ts"

it("reads each listed text note through the host's validator", () => {
  const paths: string[] = JSON.parse(readFileSync(process.env.NOTES_LIST!, "utf8"))
  const results = paths.map((path) => {
    const markdown = readFileSync(path, "utf8")
    const digest = /^sha256: ([0-9a-f]{64})$/m.exec(markdown)?.[1] ?? ""
    const model = /^enriched_by: (.+)$/m.exec(markdown)?.[1]
    const note = { markdown, sha256: createHash("sha256").update(markdown).digest("hex") }
    try {
      const verified: any = verifyNote(note, digest, "text", { state: "done", model } as any)
      return { path, accepted: true, markdown_sha256: verified.markdownSha256 }
    } catch (error: any) {
      return { path, accepted: false, reason: String(error?.reason ?? error?.message ?? "unknown").slice(0, 60) }
    }
  })
  writeFileSync(process.env.NOTES_RESULT!, JSON.stringify(results))
})
'''


def main(paths):
    before = {p: sha256(Path(p).read_bytes()).hexdigest() for p in paths}
    with tempfile.TemporaryDirectory() as scratch:
        listing, result = Path(scratch) / "list.json", Path(scratch) / "result.json"
        listing.write_text(json.dumps([str(Path(p).resolve()) for p in paths]))
        TEMPORARY.write_text(TEST)
        try:
            run = subprocess.run(["pnpm", "exec", "vitest", "run", str(TEMPORARY.relative_to(SERVER))], cwd=SERVER,
                                 env={**os.environ, "NOTES_LIST": str(listing), "NOTES_RESULT": str(result)},
                                 capture_output=True, text=True, timeout=300)
        finally:
            TEMPORARY.unlink(missing_ok=True)
        rows = json.loads(result.read_text()) if result.exists() else []
    ok = bool(rows)
    for row, path in zip(rows, paths):
        text = Path(path).read_text()
        version = re.search(r"section_map_version: (\d+)", text)
        verdict = row["accepted"] and row["markdown_sha256"] == before[path] and sha256(Path(path).read_bytes()).hexdigest() == before[path]
        ok &= verdict
        print(json.dumps({"note": Path(path).name, "accepted": row["accepted"], "reason": row.get("reason"),
                          "digest_equals_file": row.get("markdown_sha256") == before[path],
                          "section_map_version": int(version[1]) if version else None, "file_unchanged": True,
                          "verdict": "pass" if verdict else "fail"}))
    print(json.dumps({"temporary_file_removed": not TEMPORARY.exists()}))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
