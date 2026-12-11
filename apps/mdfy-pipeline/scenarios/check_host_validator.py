"""Feed speech notes to the HOST's validator (`verifyNote`, the check of PipelineResult.ts) in acceptance.

The host is not edited. This script writes one temporary vitest file into the server package, runs it with
the list of notes, removes the file in every case, and prints verdicts: for each note whether the host
accepted it or refused it and with which reason. Counts, digests and reasons only; no note text.

    python scenarios/check_host_validator.py --accepted NOTE... --refused NOTE... [--mutants-dir DIR]

`--accepted` notes must be accepted; `--refused` notes must be refused with `invalid_speech_timeline` or
`invalid_note_header`. `--mutants-dir` takes a folder of mutated notes (the earlier writer, `check_speech_guide.py`, was removed by SPEC-099)
(its manifest.json says per file whether the host should accept it: a note over a cap is accepted, DEC-010).
A note's stage state is taken from its own header: an `enriched_by` means a finished description by that
model, none means a skipped description. Fictional notes only. Run it only when the acceptance asks:
creating the temporary file in the host package is the one write outside this module.
"""
import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

from check_host_pipeline import REPO

SERVER = REPO / "apps" / "server"
TEMPORARY = SERVER / "src" / "ZzSpeechNotesCheck.test.ts"
REFUSALS = {"invalid_speech_timeline", "invalid_note_header"}
TEST = r'''import { createHash } from "node:crypto"
import { readFileSync, writeFileSync } from "node:fs"
import { it } from "vitest"
import { verifyNote } from "./PipelineResult.ts"

it("reads each listed note through the host's validator", () => {
  const paths: string[] = JSON.parse(readFileSync(process.env.SPEECH_NOTES_LIST!, "utf8"))
  const results = paths.map((path) => {
    const markdown = readFileSync(path, "utf8")
    const digest = /^sha256: ([0-9a-f]{64})$/m.exec(markdown)?.[1] ?? ""
    const model = /^enriched_by: (.+)$/m.exec(markdown)?.[1]
    const stage = model ? {state: "done", model} : {state: "skipped", reason: "speech_text_not_authorized"}
    const note = {markdown, sha256: createHash("sha256").update(markdown).digest("hex")}
    try {
      const verified: any = verifyNote(note, digest, "media", stage as any)
      return {path, accepted: true, body_sha256: verified.bodySha256 ?? null}
    } catch (error: any) {
      return {path, accepted: false, reason: String(error?.reason ?? error?.message ?? "unknown").slice(0, 60)}
    }
  })
  writeFileSync(process.env.SPEECH_NOTES_RESULT!, JSON.stringify(results))
})
'''


def judge(paths):
    """Run the temporary test over `paths`; return the host's result per path."""
    with tempfile.TemporaryDirectory() as scratch:
        listing, result = Path(scratch) / "list.json", Path(scratch) / "result.json"
        listing.write_text(json.dumps([str(Path(p).resolve()) for p in paths]))
        TEMPORARY.write_text(TEST)
        try:
            run = subprocess.run(
                ["pnpm", "exec", "vitest", "run", str(TEMPORARY.relative_to(SERVER))], cwd=SERVER,
                env={**os.environ, "SPEECH_NOTES_LIST": str(listing), "SPEECH_NOTES_RESULT": str(result)},
                capture_output=True, text=True, timeout=300)
        finally:
            TEMPORARY.unlink(missing_ok=True)
        if not result.exists():
            raise RuntimeError(f"the host test produced no result (exit {run.returncode}); "
                               f"{len(run.stdout)} + {len(run.stderr)} bytes of runner output not shown")
        return json.loads(result.read_text())


def body_sha256(path):
    return sha256(Path(path).read_text().split("\n---\n\n", 1)[1].encode()).hexdigest()


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--accepted", nargs="*", default=[])
    parser.add_argument("--refused", nargs="*", default=[])
    parser.add_argument("--mutants-dir", type=Path)
    parser.add_argument("--print-test", action="store_true", help="print the temporary test and stop")
    args = parser.parse_args(argv)
    if args.print_test:
        print(TEST)
        return 0
    expected = {str(Path(p).resolve()): "accept" for p in args.accepted}
    expected.update({str(Path(p).resolve()): "refuse" for p in args.refused})
    if args.mutants_dir:
        manifest = json.loads((args.mutants_dir / "manifest.json").read_text())
        for name, entry in manifest.items():
            expected[str((args.mutants_dir / f"{name}.md").resolve())] = (
                "accept" if entry["host_expects"] == ["accepted"] else "refuse")
    results = judge(list(expected))
    out, passed = [], True
    for row in results:
        want = expected[row["path"]]
        if want == "accept":
            ok = row["accepted"] and row["body_sha256"] == body_sha256(row["path"])
        else:
            ok = not row["accepted"] and row["reason"] in REFUSALS
        passed &= ok
        out.append({"note": Path(row["path"]).name, "expected": want, "host": "accepted" if row["accepted"]
                    else row.get("reason"), "verdict": "pass" if ok else "fail"})
    print(json.dumps(out, indent=1))
    print(json.dumps({"notes": len(out), "pass": sum(r["verdict"] == "pass" for r in out)}))
    return 0 if passed else 1


if __name__ == "__main__":
    sys.exit(main())
