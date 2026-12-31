from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime


@dataclass(frozen=True)
class WeatherData:
    vigilance: str
    precipitation: str
    min_temp: int
    min_delta: int | None
    max_temp: int
    max_delta: int | None
    sunrise: str
    sunset: str
    moon_phase: str
    moonrise: str | None
    moonset: str | None
    day: date


@dataclass(frozen=True)
class TideEvent:
    time: str
    kind: str
    height: float
    coefficient: int | None


@dataclass(frozen=True)
class TideDay:
    day: date
    events: tuple[TideEvent, ...]

    @property
    def coefficients(self) -> tuple[int, ...]:
        return tuple(event.coefficient for event in self.events if event.coefficient is not None)


@dataclass(frozen=True)
class BigTide:
    start: date
    end: date
    coefficient: int


@dataclass(frozen=True)
class TideData:
    days: tuple[TideDay, ...]
    next_big_tide: BigTide | None


@dataclass(frozen=True)
class Article:
    title: str
    url: str
    source: str
    published: datetime
    summary: str
    score: int = 0
    category: str = ""


@dataclass
class PageStatus:
    page: str
    status: str
    message: str


@dataclass
class UpdateResult:
    changes: dict[str, str] = field(default_factory=dict)
    statuses: list[PageStatus] = field(default_factory=list)
    state: dict[str, object] = field(default_factory=dict)

    @property
    def error_count(self) -> int:
        return sum(status.status == "error" for status in self.statuses)

    @property
    def success_count(self) -> int:
        return sum(status.status != "error" for status in self.statuses)
