"""Render the converter output as a Markdown note with YAML front matter."""

import re
import threading

import yaml

from .header_items import ITEM_KEYS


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


# What the YAML 1.2 core schema reads as null, a boolean, an integer or a float. A string like this is quoted,
# so that the host's YAML 1.2 parser and PyYAML (YAML 1.1) read the same string (SPEC-073).
_CORE_SCHEMA_NOT_STRING = re.compile(
    r"~|null|Null|NULL|true|True|TRUE|false|False|FALSE|[-+]?[0-9]+|0o[0-7]+|0x[0-9a-fA-F]+"
    r"|[-+]?(?:\.[0-9]+|[0-9]+(?:\.[0-9]*)?)(?:[eE][-+]?[0-9]+)?|[-+]?\.(?:inf|Inf|INF)|\.(?:nan|NaN|NAN)|")
_STRING = "tag:yaml.org,2002:str"
_COUNT = threading.local()


def quoted_strings():
    """How many string values the quoting rule has quoted beyond PyYAML's own, since the last `reset_quoted`."""
    return getattr(_COUNT, "quoted", 0)


def reset_quoted():
    _COUNT.quoted = 0


def _represent_string(dumper, value):
    if not _CORE_SCHEMA_NOT_STRING.fullmatch(value):
        return dumper.represent_scalar(_STRING, value)
    if dumper.resolve(yaml.ScalarNode, value, (True, False)) == _STRING:
        _COUNT.quoted = quoted_strings() + 1
    return dumper.represent_scalar(_STRING, value, style="'")


_LiteralHeaderDumper.add_representer(str, _represent_string)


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
    def listed(key):
        """A list of records: a flow sequence of one flow mapping per line."""
        items = [yaml.dump(item, Dumper=_LiteralHeaderDumper, allow_unicode=True, width=float("inf"),
                           default_flow_style=True, sort_keys=False).strip() for item in metadata[key]]
        return f"{key}: [\n" + ",\n".join(f"    {item}" for item in items) + "\n  ]"

    lines = [", ".join(pair(key) for key in group) for group in source]
    lines.extend(listed(key) if key in ITEM_KEYS else pair(key) for key in metadata if key not in grouped)
    lines.append(", ".join(pair(key) for key in version))
    return "{\n" + ",\n".join(f"  {line}" for line in lines) + "\n}\n"


def dump_block(mapping: dict) -> str:
    """A block mapping with the quoting rule; the one dump of the speech header's enriched part."""
    return yaml.dump(mapping, Dumper=_LiteralHeaderDumper, allow_unicode=True, sort_keys=False)


def enrich_note(markdown: str, fields: dict, *, marked_body: str | None = None) -> str:
    """Write validated description fields and optional section markup."""
    reset_quoted()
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
    if version in (3, 4, 6):
        common = {"kind", "media_type", "converter", "sha256", "size_bytes"}
        extra_source_keys = [key for key in metadata if key not in common] if metadata["kind"] != "text" else []
        enriched = _compact_header(metadata | fields, extra_source_keys)
    else:
        metadata.update(fields)
        dumper = _LiteralHeaderDumper if version == 2 or "fact_version" in metadata else yaml.SafeDumper
        enriched = yaml.dump(metadata, Dumper=dumper, allow_unicode=True, sort_keys=False)
    return f"---\n{enriched}---\n\n{body if marked_body is None else marked_body}"
