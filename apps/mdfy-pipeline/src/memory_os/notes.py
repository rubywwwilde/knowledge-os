"""Render the converter output as a Markdown note with YAML front matter."""

import yaml


MAX_MARKDOWN_BYTES = 16 * 1024 * 1024


def render_note(body: str, sha256: str, size_bytes: int, reader: str, *, kind: str = "pdf",
                extra: dict | None = None) -> str:
    """`extra` holds optional header keys written after `converter` (a text source's encoding, SPEC-023)."""
    header = yaml.safe_dump(
        {"kind": kind, "media_type": "text/plain" if kind == "text" else "application/pdf", "sha256": sha256,
         "size_bytes": size_bytes, "converter": reader, **(extra or {})},
        sort_keys=False,
    )
    if kind == "pdf":
        body = body.replace("\r\n", "\n").replace("\r", "\n").rstrip("\n") + "\n"
    return f"---\n{header}---\n\n{body}"


def split_note(markdown: str) -> tuple[dict, str]:
    """Read the source header and exact body after the required separator."""
    if not markdown.startswith("---\n"):
        raise ValueError("missing note header")
    header, body = markdown[4:].split("\n---\n\n", 1)
    return yaml.safe_load(header), body


class _LiteralHeaderDumper(yaml.SafeDumper):
    """The host accepts literal YAML and disables alias expansion."""

    def ignore_aliases(self, data):
        return True


def _compact_header(metadata):
    """Use a YAML flow mapping with related source and version keys grouped."""
    def pair(key):
        encoded = yaml.dump({key: metadata[key]}, Dumper=_LiteralHeaderDumper,
                            allow_unicode=True, width=float("inf"), default_flow_style=True)
        return encoded[1:-2]

    source = ("kind", "media_type", "converter"), ("sha256", "size_bytes")
    version = ("section_map_version", "evidence_version", "unmarked_body_sha256")
    grouped = {key for group in (*source, version) for key in group}
    lines = [", ".join(pair(key) for key in group) for group in source]
    lines.extend(pair(key) for key in metadata if key not in grouped)
    lines.append(", ".join(pair(key) for key in version))
    return "{\n" + ",\n".join(f"  {line}" for line in lines) + "\n}\n"


def enrich_note(markdown: str, fields: dict, *, marked_body: str | None = None) -> str:
    """Write validated description fields and optional section markup."""
    metadata, body = split_note(markdown)
    if marked_body is not None:
        # A section map supersedes the temporary page-only projection from conversion.
        for name in ("page_evidence", "document_credits", "evidence_version"):
            metadata.pop(name, None)
    if metadata.keys() & fields.keys():
        raise ValueError("description overwrites source metadata")
    version = fields.get("section_map_version")
    metadata.update(fields)
    if version in (3, 4):
        enriched = _compact_header(metadata)
    else:
        dumper = _LiteralHeaderDumper if version == 2 or "fact_version" in metadata else yaml.SafeDumper
        enriched = yaml.dump(metadata, Dumper=dumper, allow_unicode=True, sort_keys=False)
    return f"---\n{enriched}---\n\n{body if marked_body is None else marked_body}"
