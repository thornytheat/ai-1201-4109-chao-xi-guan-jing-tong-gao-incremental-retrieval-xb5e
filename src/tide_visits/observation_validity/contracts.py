from dataclasses import dataclass, field

from ..contracts import BoardwalkBulletinMatch


@dataclass(frozen=True)
class BoardwalkBulletinContext:
    pier_matches: tuple[BoardwalkBulletinMatch, ...]
    held: dict[str, int]
    pier_decision: dict = field(default_factory=dict)


@dataclass(frozen=True)
class BoardwalkBulletinReading:
    value: float
    observed_at: int
    pier_version: int
    marker: str


@dataclass(frozen=True)
class BoardwalkBulletinHold:
    code: str
