"""File format registration shared by admission and the durable worker."""

from collections.abc import Callable
from dataclasses import dataclass

from .model_roles import ModelRoles
from .reader import (
    PDF_SIGNATURE, ReadResult, read_eligible_text, read_host_pdf, read_host_text, read_unrecognized,
)


@dataclass(frozen=True)
class FormatRoute:
    signature: bytes | None
    # Each route owns how it verifies and reads the host version for both steps.
    convert: Callable[[str, str, ModelRoles], tuple[ReadResult, str | None]]
    eligible_text: Callable[[str, str], ReadResult]


def _convert_pdf(path: str, digest: str, roles: ModelRoles) -> tuple[ReadResult, str | None]:
    page_reader = roles.page_reader(digest) if roles.page else None
    result = read_host_pdf(path, digest, page_reader=page_reader)
    model = roles.page if result.pages and result.pages["model_read"] else None
    return result, model


def _convert_text(path: str, digest: str, roles: ModelRoles) -> tuple[ReadResult, None]:
    return read_host_text(path, digest), None


_ROUTES = {
    "pdf": FormatRoute(PDF_SIGNATURE, _convert_pdf, read_eligible_text),
    "text": FormatRoute(None, _convert_text, read_host_text),
}


# Kinds named by the host, and the reason a description is skipped. The durable steps own
# the local HTML and EPUB route because it reuses its stored picture outcomes during description.
FORMATS = {
    "image": None,
    "docx": None,
    "html": None,
    "epub": None,
    "pptx": "description_not_built",
    "xlsx": "description_not_built",
    "csv": "description_not_built",
}
HINTS = frozenset({"text", "media"} | FORMATS.keys())
PROMOTABLE = frozenset({"text", "pdf", "media"} | FORMATS.keys())
# Reasons that end a conversion `unsupported` where the converter's own code holds no set.
_UNSUPPORTED = {
    "image": {"empty_source", "picture_unsupported"},
    "pptx": {"empty_source", "pptx_not_presentation", "pptx_encrypted", "pptx_legacy_binary",
             "pptx_strict_unsupported"},
}


def source_reason(reason: str | None) -> str | None:
    # A converter's `unsupported_source` means its file was no longer regular when it opened it.
    return "source_changed" if reason == "unsupported_source" else reason


def convert_format(kind: str, path: str, digest: str, roles: ModelRoles) -> dict:
    """Convert one image or office format through its per-format adapter."""
    model = None
    if kind == "image":
        from .image_reader import read_host_image

        result = read_host_image(path, digest, roles=roles)
        model = result.model
    elif kind == "docx":
        from .converters.docx import read_host_docx

        result = read_host_docx(path, digest, roles=roles)
        if result.markdown is not None and (result.counts or {}).get("pictures_read", 0) > 0:
            model = roles.page
    elif kind == "pptx":
        from .pptx_reader import read_host_pptx

        result = read_host_pptx(path, digest, roles=roles)
        model = result.model
    elif kind in {"xlsx", "csv"}:
        from . import sheet_reader

        result = (sheet_reader.read_host_xlsx if kind == "xlsx" else sheet_reader.read_host_csv)(
            path, digest, roles=roles)
        model = result.model
    else:
        raise ValueError(f"no format adapter for {kind!r}")
    reason = source_reason(result.reason)
    if result.markdown is not None:
        state = "done"
    elif reason == "source_changed":
        state = "failed"
    elif kind in _UNSUPPORTED:
        state = "unsupported" if reason in _UNSUPPORTED[kind] else "failed"
    else:
        state = "unsupported" if result.outcome == "unsupported" else "failed"  # docx, xlsx, csv
    return {"outcome": state, "reason": reason, "markdown": result.markdown,
            "provenance": result.provenance, "model": model if state == "done" else None,
            "operation_id": result.operation_id}


def signature_size() -> int:
    return max(len(route.signature) for route in _ROUTES.values() if route.signature is not None)


def classify(prefix: bytes) -> str:
    return next((kind for kind, route in _ROUTES.items() if route.signature is not None and prefix.startswith(route.signature)), "unknown")


def convert_source(kind: str, path: str, digest: str, roles: ModelRoles) -> tuple[ReadResult, str | None]:
    route = _ROUTES.get(kind)
    if route is None:
        return read_unrecognized(path, digest), None
    return route.convert(path, digest, roles)


def read_source_text(kind: str, path: str, digest: str) -> ReadResult:
    route = _ROUTES.get(kind)
    if route is None:
        return read_unrecognized(path, digest)
    return route.eligible_text(path, digest)
