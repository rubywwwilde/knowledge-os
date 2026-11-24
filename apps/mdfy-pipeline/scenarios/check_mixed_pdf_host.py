"""Observe one isolated watched PDF through the production host and export its verified Markdown."""

import argparse
import json
import os
import re
from hashlib import sha256
from pathlib import Path
from time import monotonic, sleep

from check_host_pipeline import MODEL_VARIABLES, Host
Host.allow = MODEL_VARIABLES  # this driver sets model variables in its own environment on purpose
from memory_os.model_roles import ModelRoles
from memory_os.reader import read_host_pdf


def synthetic_pdf():
    """The number 731 exists only in the image pixels."""
    glyphs = [
        ["11111", "00001", "00010", "00100", "00100", "01000", "01000"],
        ["11110", "00001", "00001", "01110", "00001", "00001", "11110"],
        ["00100", "01100", "00100", "00100", "00100", "00100", "01110"],
    ]
    pixels = bytearray()
    for row in range(7):
        bits = "0" * 3 + "00".join(glyph[row] for glyph in glyphs) + "0" * 3
        pixels.extend(bytes(0 if b == "1" else 255 for b in bits))
    width = len(pixels) // 7
    drawing = (b"BT /F 11 Tf 18 188 Td (The fictional Elm Observatory records its calibration display.) Tj ET\n"
               b"q 175 0 0 49 50 65 cm /Display Do Q")
    def stream(header, data):
        return b"<< " + header + b" /Length %d >>\nstream\n" % len(data) + data + b"\nendstream"
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>", b"<< /Type /Pages /Count 1 /Kids [3 0 R] >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 350 220] /Contents 4 0 R "
        b"/Resources << /Font << /F 5 0 R >> /XObject << /Display 6 0 R >> >> >>",
        stream(b"", drawing), b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
        stream(b"/Type /XObject /Subtype /Image /Width %d /Height 7 /ColorSpace /DeviceGray "
               b"/BitsPerComponent 8 /Interpolate false" % width, bytes(pixels)),
    ]
    pdf = bytearray(b"%PDF-1.4\n")
    offsets = []
    for i, obj in enumerate(objects, 1):
        offsets.append(len(pdf))
        pdf.extend(b"%d 0 obj\n" % i + obj + b"\nendobj\n")
    xref = len(pdf)
    pdf.extend(b"xref\n0 7\n0000000000 65535 f \n")
    for offset in offsets:
        pdf.extend(b"%010d 00000 n \n" % offset)
    pdf.extend(b"trailer\n<< /Size 7 /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % xref)
    return bytes(pdf)


def wait_result(host, digest):
    deadline = monotonic() + 2115
    while monotonic() < deadline:
        receipt = host.root.parent / "outbound.json"
        if receipt.is_file() and json.loads(receipt.read_text()).get("refused"):
            raise RuntimeError("outbound content differs from the approved fixture")
        for event in host.events():
            result = event.get("result")
            if result and result["digest"] == digest:
                if not result["ok"]:
                    raise RuntimeError("observer failed: " + result["reason"])
                return result
        sleep(0.25)
    raise RuntimeError("observer deadline")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("work", type=Path, help="new private, empty evidence directory")
    parser.add_argument("output", type=Path, help="new destination for the generated Markdown")
    parser.add_argument("--source", type=Path, help="private approved source instead of the fictional fixture")
    args = parser.parse_args()
    os.umask(0o077)
    work = args.work.resolve()
    work.mkdir(mode=0o700)
    inbox = work / "inbox"
    inbox.mkdir()
    watched = inbox / "example.pdf"
    roles = ModelRoles.from_env()
    assert roles.text and roles.page, "both roles must be configured"
    if args.source:
        assert roles.allowed_digest and roles.allowed_pages, "private run requires the explicit egress scope"
        source = args.source.resolve(strict=True)
        digest = sha256(source.read_bytes()).hexdigest()
        assert digest == roles.allowed_digest, "unapproved source"
    else:
        source = work / "fictional.pdf"
        source.write_bytes(synthetic_pdf())
        digest = sha256(source.read_bytes()).hexdigest()
    assert not args.output.exists(), "choose a new Markdown file"
    measured = []
    def inspect(ordinal, png, mixed):
        measured.append(ordinal)
        return ""
    preflight = read_host_pdf(source, digest, page_reader=inspect)
    expected = sorted(roles.allowed_pages) if args.source else [1]
    assert measured == expected and preflight.reason is None, "unexpected preflight page selection"

    if not __debug__:
        raise RuntimeError("the acceptance driver requires Python assertions")
    scenarios = Path(__file__).resolve().parent
    bootstrap = work / "audit-bootstrap"
    bootstrap.mkdir()
    (bootstrap / "sitecustomize.py").write_text(
        "from section_egress_audit import install\ninstall()\n")
    os.environ.update(
        PYTHONPATH=os.pathsep.join([str(bootstrap), str(scenarios)]),
        MDFY_PROBE_WORK=str(work), MDFY_PROBE_SOURCE=str(source), MDFY_PROBE_DIGEST=digest,
        MDFY_PROBE_PAGES=",".join(map(str, expected)), MDFY_PROBE_MODEL=roles.text,
    )
    with Host(work, "isolated").run() as host:
        host.ready()
        status = host.pipeline("/v1/status")
        assert status["models"] == {"page": True, "text": True, "flag": False}
        host.watch(inbox)
        # A hard link avoids an extra source copy; the host owns its normal version blob.
        os.link(source, watched)
        result = wait_result(host, digest)
        note = host.item(digest)
        events = host.feed(digest)
        final = note["note"]["markdown"]
        stages = note["stages"]
        assert note["final"] and result["markdown"] == final and result["epoch"] == note["epoch"]
        assert result["markdownSha256"] == note["note"]["sha256"] == sha256(final.encode()).hexdigest()
        assert stages["describe"]["state"] == "done", stages["describe"].get("reason")
        assert stages["convert"]["pages"]["model_read"] == len(expected), stages["convert"]["pages"]
        labels = [int(n) for n in re.findall(r"(?m)^### Visual content \(page (\d+)\)$", final)]
        assert labels == expected
        # Remove inserted visual blocks using native page text as anchors. All nonblank native
        # lines must still occur in sequence in the delivered body.
        native = preflight.markdown.split("---\n", 2)[2]
        offset = 0
        for line in native.splitlines():
            if line.strip():
                pos = final.find(line, offset)
                assert pos >= 0, "native passage missing or reordered"
                offset = pos + len(line)
        if not args.source:
            assert "731" in final.split("### Visual content")[1], "visual-only number missing"
            assert "observatory" in note["note"]["header"]["summary"].lower()
        finishes = {e["step"]: e["unit"] for e in events if e["change"] == "step_finished"
                    and e.get("epoch") == result["epoch"] and e["outcome"] == "done"}
        assert set(finishes) == {"convert", "describe"} and finishes["convert"] == result["unit"]
        assert finishes["describe"] == result["describeUnit"]
        assert [e["note_sha256"] for e in events if e["change"] == "note_written"][-1] == result["markdownSha256"]
        catalog = note["note"]["header"]["section_toc"]
        assert catalog and note["note"]["header"]["section_map_version"] == 1
        assert all(item["summary"] and item["keywords"] for item in catalog.values())
        marked = final.partition("\n---\n\n")[2]
        footer = re.search(r"(?m)^<!--/mdfy:toc:mdfy-smap-\d+--->\n\n", marked)
        assert footer, "missing contents delimiter"
        toc_block, marked = marked[:footer.end()], marked[footer.end():]
        recovered = bytearray()
        for section_id, entry in catalog.items():
            assert f"](#{section_id})" in toc_block and entry["anchor"] == "#" + section_id
            opening = f'\n\n<a id="{section_id}"></a><!--mdfy:section:{section_id}-->\n\n'
            closing = f'\n\n<!--/mdfy:section:{section_id}-->\n\n'
            assert marked.startswith(opening)
            part, end, marked = marked[len(opening):].partition(closing)
            assert end and entry["start_byte"] == len(recovered)
            recovered.extend(part.encode())
            assert entry["end_byte"] == len(recovered)
        assert marked == ""
        first_hash = next(e["note_sha256"] for e in events if e["change"] == "note_written")
        captured = json.loads((work / "convert-digests.json").read_text())
        assert captured["note"] == first_hash and sha256(recovered).hexdigest() == captured["body"]
        header = note["note"]["header"]
        assert header["evidence_version"] == 1 and isinstance(header["document_credits"], dict)
        records = [claim for section in catalog.values() for claim in section["claims"]]
        credits = header["document_credits"]
        for record in [*records, *credits.get("authors", []), *(credits[k] for k in ("title", "date") if k in credits)]:
            evidence = record["evidence"]
            assert evidence["quote"].encode() == recovered[evidence["start_byte"]:evidence["end_byte"]]
            assert evidence["source"] in {"native", "page_model"}
        if args.source:
            assert credits.get("title") and credits.get("authors") and credits.get("date")
            assert any(c["evidence"]["source"] == "native" for c in records)
        assert any(c["evidence"]["source"] == "page_model" for c in records)
        receipt = json.loads((work / "outbound.json").read_text())
        assert receipt["refused"] == 0 and receipt["image_calls"] == len(expected)
        assert receipt["discovery_calls"] >= 1 and receipt["synthesis_calls"] == 1
        with args.output.open("xb") as out:
            out.write(final.encode())
        assert sha256(args.output.read_bytes()).hexdigest() == result["markdownSha256"]
        evidence = {"sections": len(catalog), "claims": len(records), "visual_claims": sum(c["evidence"]["source"] == "page_model" for c in records), "egress": receipt, "base_note_sha256": first_hash, "pages": stages["convert"]["pages"], "visual_ordinals": labels,
                    "model": stages["describe"]["model"], "units": finishes, "epoch": result["epoch"],
                    "note_sha256": result["markdownSha256"], "body_sha256": result["bodySha256"],
                    "markdown_bytes": len(final.encode()), "source_sha256": digest}
        (work / "result.json").write_text(json.dumps(evidence, indent=2))
        print(json.dumps(evidence))


if __name__ == "__main__":
    main()
