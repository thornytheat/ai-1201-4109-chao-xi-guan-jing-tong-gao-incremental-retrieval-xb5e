from dataclasses import dataclass

from ..contracts import BoardwalkBulletinMatch


@dataclass(frozen=True)
class BoardwalkBulletinScreening:
    pier_eligible: tuple[BoardwalkBulletinMatch, ...]
    pier_rejections: dict[str, int]


@dataclass(frozen=True)
class BoardwalkBulletinClearance:
    code: str | None = None
    quantity: float | None = None
    details: tuple[str, ...] = ()

    @property
    def usable(self):
        return self.code is None
