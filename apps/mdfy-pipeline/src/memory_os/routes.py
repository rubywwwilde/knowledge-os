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
