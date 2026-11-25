"""A test double for SPEC-014's shared picture input, `memory_os/visual_input.py` (tests only).

It has the same names and shapes. The default stage-A1 behaviour is kept: every reading is refused with
`model_not_configured`, and nothing is inspected, decoded or sent anywhere. Tests replace single functions.
"""

from dataclasses import dataclass, field

from memory_os.model_roles import ModelRoles


@dataclass(frozen=True)
class PictureRefusal:
    reason: str


@dataclass(frozen=True)
class VisualRefusal:
    reason: str


@dataclass(frozen=True)
class PictureUnit:
    width: int
    height: int


@dataclass(frozen=True)
class PictureInfo:
    media_type: str
    units: tuple[PictureUnit, ...]


@dataclass(frozen=True)
class NormalizedPicture:
    data: bytes
    media_type: str
    width: int
    height: int
    steps: int = 0
    mode: str = "RGB"


@dataclass(frozen=True)
class VisualReading:
    text: str
    claims: tuple = field(default=())


class VisualSession:
    """One conversion's budget. In stage A1 it has no page role, so it admits nothing."""

    def __init__(self, roles, digest: str):
        self.roles = roles or ModelRoles()
        self.digest = digest

    def admit(self, unit: str, ordinal: int, mode: str, *, decoded: bool = False) -> VisualRefusal | None:
        return VisualRefusal("model_not_configured")

    def record(self, reason: str, ordinal: int, mode: str) -> None:
        pass

    def summarize(self, event) -> None:
        pass


def open_visual_session(roles, digest: str) -> VisualSession:
    return VisualSession(roles, digest)


def inspect_picture(data: bytes, declared_media_type: str) -> PictureInfo | PictureRefusal:
    return PictureRefusal("model_not_configured")


def normalize_picture(data: bytes, declared_media_type: str, *, unit: int = 1, session=None) -> NormalizedPicture | PictureRefusal:
    return PictureRefusal("model_not_configured")


def read_visual(unit: str, ordinal: int, picture: NormalizedPicture, native_text: str,
                session: VisualSession, trace, *, mode: str, language: str | None = None) -> VisualReading | VisualRefusal:
    return VisualRefusal("model_not_configured")
