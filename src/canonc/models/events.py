from dataclasses import dataclass, field
from typing import Literal

from .span import SourceSpan


@dataclass(frozen=True)
class LocatedEvent:
    span: SourceSpan
    fields: dict[str, SourceSpan] = field(default_factory=dict, kw_only=True, compare=False)

    def at(self, key: str) -> SourceSpan:
        return self.fields.get(key, self.span)


@dataclass(frozen=True)
class MoveEvent(LocatedEvent):
    actor: str
    destination: str
    origin: str | None = None
    travel: bool = False


@dataclass(frozen=True)
class StatusChangeEvent(LocatedEvent):
    actor: str
    status: Literal["alive", "dead"]


@dataclass(frozen=True)
class TransferItemEvent(LocatedEvent):
    item: str
    actor: str
    recipient: str


@dataclass(frozen=True)
class UseItemEvent(LocatedEvent):
    item: str
    actor: str


@dataclass(frozen=True)
class PlantClueEvent(LocatedEvent):
    clue: str


@dataclass(frozen=True)
class TouchClueEvent(LocatedEvent):
    clue: str


@dataclass(frozen=True)
class ResolveClueEvent(LocatedEvent):
    clue: str


Event = (MoveEvent | StatusChangeEvent | TransferItemEvent | UseItemEvent
         | PlantClueEvent | TouchClueEvent | ResolveClueEvent)
