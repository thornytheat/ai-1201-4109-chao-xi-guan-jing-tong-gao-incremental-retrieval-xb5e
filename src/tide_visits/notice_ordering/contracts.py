from dataclasses import dataclass, field

from ..contracts import BoardwalkBulletinMatch


@dataclass(frozen=True)
class BoardwalkBulletinSelection:
    found: tuple[BoardwalkBulletinMatch, ...]
    holds: dict[str, int] = field(default_factory=dict)
    notes: tuple[str, ...] = ()
    route: dict = field(default_factory=dict)


@dataclass(frozen=True)
class BoardwalkBulletinMerit:
    relevance: float
    situation: float
    available: float

    @classmethod
    def of(cls, pier_match):
        return cls(pier_match.pier_score, pier_match.pier_signals['index_observed_value'], pier_match.pier_signals.get('index_clearance_quantity') or 0.0)
