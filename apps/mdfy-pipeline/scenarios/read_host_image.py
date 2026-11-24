"""Call the picture reader directly on a fictional host picture and print its response.

Usage: read_host_image.py ABSOLUTE_PATH EXPECTED_SHA256 [--reverify RESULT_JSON] [--observe OBSERVATIONS_JSON] [--describe-mode mixed]

Standard output holds the JSON result; the trace goes to standard error. A failure exits 1.
Page-model roles come from the environment (ModelRoles.from_env).
"""

import argparse
import base64
import hashlib
import json
import logging
import struct
import subprocess
import sys
from pathlib import Path
from urllib.parse import urlsplit

from memory_os.image_reader import read_host_image, reverify_image
from memory_os.model_roles import ModelError, ModelRoles, TRANSPORT

PROMPT_PNG = b"\x89PNG\r\n\x1a\n"


def _png_facts(data):
    chunks, offset = [], 8
    width = height = None
    while offset + 8 <= len(data):
        (length,) = struct.unpack(">I", data[offset:offset + 4])
        tag = data[offset + 4:offset + 8].decode("ascii", "replace")
        if tag == "IHDR":
            width, height = struct.unpack(">II", data[offset + 8:offset + 16])
        chunks.append(tag)
        offset += 12 + length
    return {"bytes": len(data), "width": width, "height": height, "chunks": chunks}


def _prompt_digests():
    """Capture the three prompts through a stub role, so the observer compares digests, not text."""
    class Stub:
        def __init__(self):
            self.seen = []

        def __bool__(self):
            return True

        def ask(self, system, user, schema, timeout):
            self.seen.append(hashlib.sha256(user[0]["text"].encode()).hexdigest())
            return {"text": "", "claims": [], "credits": []}

    stub = Stub()
    read = ModelRoles(page_role=stub).page_reader("0" * 64, unit="picture")
    for mode in ("scan", "mixed", "describe"):
        try:
            read(1, PROMPT_PNG, mode)
        except ModelError:      # the stub's empty answer does not fit the describe schema; its request was seen
            pass
    return {stub.seen[0]: "scan", stub.seen[1]: "mixed", stub.seen[2]: "describe"}


def install_observer(output):
    """Wrap subprocess.run for the model transport only, as section_egress_audit.install does."""
    ordinary = subprocess.run
    prompts = _prompt_digests()
    records = []

    def observed(argv, *args, **kwargs):
        if not isinstance(argv, (tuple, list)) or not argv or Path(argv[-1]).name != Path(TRANSPORT).name:
            return ordinary(argv, *args, **kwargs)
        envelope = json.loads(kwargs["input"])
        parts = envelope["payload"]["messages"][1]["content"]
        images, texts = [], []
        for part in parts:
            if part["type"] == "image_url":
                url = part["image_url"]["url"]
                head, _, data = url.partition(",")
                images.append({"media_type": head[5:].split(";")[0], **_png_facts(base64.b64decode(data))})
            else:
                digest = hashlib.sha256(part["text"].encode()).hexdigest()
                texts.append({"sha256": digest, "prompt": prompts.get(digest)})
        record = {"endpoint_host": urlsplit(envelope["endpoint"]).hostname, "model": envelope["payload"]["model"],
                  "image_parts": len(images), "images": images, "text_parts": texts}
        try:
            completed = ordinary(argv, *args, **kwargs)
        except BaseException:
            record["transport"] = "error"
            raise
        finally:
            records.append(record)
            Path(output).write_text(json.dumps(records, indent=1))
        answer = json.loads(completed.stdout or b"{}")
        record["transport"] = "content" if "content" in answer else "error"
        Path(output).write_text(json.dumps(records, indent=1))
        return completed

    subprocess.run = observed
    Path(output).write_text("[]")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("absolute_path")
    parser.add_argument("sha256")
    parser.add_argument("--reverify", metavar="RESULT_JSON")
    parser.add_argument("--observe", metavar="OBSERVATIONS_JSON")
    parser.add_argument("--describe-mode", choices=["mixed"], help="test-only: use today's mixed description "
                        "instead of the structured describe request (size comparison of AC-16 and AC-20)")
    arguments = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s", stream=sys.stderr)
    if arguments.observe:
        install_observer(arguments.observe)
    if arguments.reverify:
        saved = json.loads(Path(arguments.reverify).read_text())
        result = reverify_image(arguments.absolute_path, arguments.sha256, saved["markdown"], saved["provenance"])
        print(json.dumps({"operation_id": result.operation_id, "sha256": result.sha256, "kind": "image",
                          "reader": result.reader, "outcome": result.outcome, "reason": result.reason,
                          "body": result.body, "spans": result.spans, "reading_ranges": result.reading_ranges},
                         ensure_ascii=False))
        return int(result.reason is not None)
    result = read_host_image(arguments.absolute_path, arguments.sha256, roles=ModelRoles.from_env(),
                             describe_mode=arguments.describe_mode)
    print(json.dumps({"operation_id": result.operation_id, "sha256": result.sha256, "kind": "image",
                      "reader": result.reader, "markdown": result.markdown, "reason": result.reason,
                      "pictures": result.pictures, "model": result.model, "provenance": result.provenance},
                     ensure_ascii=False))
    return int(result.reason is not None)


if __name__ == "__main__":
    raise SystemExit(main())
