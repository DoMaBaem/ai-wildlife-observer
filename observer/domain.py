from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Protocol


KST = timezone(timedelta(hours=9), "KST")
SPECIES = {
    "Bird": "새", "Eastern Gray Squirrel": "동부회색다람쥐",
    "Eastern Chipmunk": "동부줄무늬다람쥐", "Woodchuck": "우드척",
    "Wild Turkey": "야생 칠면조", "White_Tailed_Deer": "흰꼬리사슴",
    "Virginia Opossum": "버지니아주머니쥐", "Eastern Cottontail": "동부솜꼬리토끼",
    "Striped Skunk": "줄무늬스컹크", "Red Fox": "붉은여우",
    "Eastern Fox Squirrel": "동부여우다람쥐", "Northern Raccoon": "라쿤",
    "Grey Fox": "회색여우", "Horse": "말", "Dog": "개", "American Crow": "미국까마귀",
    "Chicken": "닭", "Domestic Cat": "집고양이", "Coyote": "코요테",
    "Bobcat": "밥캣", "American Black Bear": "아메리카흑곰",
}


def species_label(species: str) -> str:
    return f"{SPECIES[species]} ({species})"


def timestamp(at: datetime) -> str:
    return at.astimezone(timezone.utc).isoformat(timespec="microseconds")


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


@dataclass(frozen=True)
class Detection:
    track_id: int
    species: str
    confidence: float
    box: tuple[float, float, float, float]  # Normalized to the source frame.

    @property
    def center(self) -> tuple[float, float]:
        left, top, right, bottom = self.box
        return (left + right) / 2, (top + bottom) / 2


class MotionOutput(Protocol):
    def move(self, pan_deg: float, tilt_deg: float) -> None: ...
    def set_led(self, on: bool) -> None: ...
