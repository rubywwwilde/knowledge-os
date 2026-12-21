"""Builds an update package: the code bundle, its checksum and the release manifest (SPEC-324, B5).

    build_package.py --clone DIR --commit SHA --prerequisite SHA --out DIR [--schemas-before FILE --schemas-after FILE]
        [--migration TEXT]... [--image-change TEXT]... [--lock-change TEXT]... [--risk TEXT]...
        [--rebuild-minutes N] [--space-bytes N] [--download 'URL|BYTES|SHA256']...

The bundle holds the commits after the prerequisite on a branch named `release`, so it applies only to a clone that
already has the prerequisite.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
from pathlib import Path


def _download(item) -> dict:
    """`URL|BYTES|SHA256`: the updater fetches the file and checks both numbers before it changes anything."""
    if isinstance(item, dict):
        return {"url": item["url"], "bytes": int(item["bytes"]), "sha256": item["sha256"]}
    url, size, digest = item.split("|")
    return {"url": url, "bytes": int(size), "sha256": digest}


def build(clone: Path, commit: str, prerequisite: str, out: Path, *, schemas_before: dict, schemas_after: dict,
          migrations=(), image_changes=(), lock_changes=(), risks=(), rebuild_minutes=10, space_bytes=0, downloads=()) -> Path:
    out.mkdir(parents=True, exist_ok=True)
    branch = "kwiz-release-" + commit[:12]
    subprocess.run(["git", "-C", str(clone), "branch", "-f", branch, commit], check=True, capture_output=True)
    bundle = out / "code.bundle"
    try:
        subprocess.run(["git", "-C", str(clone), "bundle", "create", str(bundle), f"^{prerequisite}", branch],
                       check=True, capture_output=True)
    finally:
        subprocess.run(["git", "-C", str(clone), "branch", "-D", branch], check=False, capture_output=True)
    digest = hashlib.sha256(bundle.read_bytes()).hexdigest()
    manifest = {
        "commit": commit, "prerequisite": prerequisite, "bundle": bundle.name, "bundle_sha256": digest,
        "schemas_before": schemas_before, "schemas_after": schemas_after, "migrations": list(migrations),
        "image_changes": list(image_changes), "lock_changes": list(lock_changes), "rebuild_minutes": rebuild_minutes,
        "risks": list(risks), "space_bytes": space_bytes,
        "downloads": [_download(item) for item in downloads],
    }
    (out / "manifest.json").write_text(json.dumps(manifest, indent=2, sort_keys=True))
    return out


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--clone", type=Path, required=True)
    parser.add_argument("--commit", required=True)
    parser.add_argument("--prerequisite", required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--schemas-before", type=Path)
    parser.add_argument("--schemas-after", type=Path)
    for name in ("migration", "image-change", "lock-change", "risk", "download"):
        parser.add_argument("--" + name, action="append", default=[])
    parser.add_argument("--rebuild-minutes", type=int, default=10)
    parser.add_argument("--space-bytes", type=int, default=0)
    args = parser.parse_args()
    read = lambda path: json.loads(path.read_text()) if path else {}  # noqa: E731
    build(args.clone, args.commit, args.prerequisite, args.out, schemas_before=read(args.schemas_before),
          schemas_after=read(args.schemas_after), migrations=args.migration, image_changes=args.image_change,
          lock_changes=args.lock_change, risks=args.risk, rebuild_minutes=args.rebuild_minutes,
          space_bytes=args.space_bytes, downloads=args.download)


if __name__ == "__main__":
    main()
