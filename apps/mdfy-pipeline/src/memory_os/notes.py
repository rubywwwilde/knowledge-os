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


class _ImageHeaderDumper(_LiteralHeaderDumper):
    """Keep literal line breaks in image evidence without adding physical header lines."""


def _quoted_string(dumper, value):
    return dumper.represent_scalar("tag:yaml.org,2002:str", value, style='"')


_ImageHeaderDumper.add_representer(str, _quoted_string)


def _compact_header(metadata, extra_source_keys):
    """Use a YAML flow mapping with related source and version keys grouped."""
    def pair(key):
        quote_evidence = metadata["kind"] == "image" and key in extra_source_keys
        encoded = yaml.dump({key: metadata[key]}, Dumper=_ImageHeaderDumper if quote_evidence else _LiteralHeaderDumper,
                            allow_unicode=not quote_evidence, width=float("inf"), default_flow_style=True)
        return encoded[1:-2]

    source = ("kind", "media_type", "converter"), ("sha256", "size_bytes", *extra_source_keys)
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
        replaced = ("page_evidence", "evidence_version")
        if metadata.get("kind") != "image":
            replaced += ("document_credits",)
        for name in replaced:
            metadata.pop(name, None)
    if metadata.keys() & fields.keys():
        raise ValueError("description overwrites source metadata")
    version = fields.get("section_map_version")
    if version in (3, 4):
        common = {"kind", "media_type", "converter", "sha256", "size_bytes"}
        extra_source_keys = [key for key in metadata if key not in common] if metadata["kind"] != "text" else []
        enriched = _compact_header(metadata | fields, extra_source_keys)
    else:
        metadata.update(fields)
        dumper = _LiteralHeaderDumper if version == 2 or "fact_version" in metadata else yaml.SafeDumper
        enriched = yaml.dump(metadata, Dumper=dumper, allow_unicode=True, sort_keys=False)
    return f"---\n{enriched}---\n\n{body if marked_body is None else marked_body}"
