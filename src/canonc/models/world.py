from dataclasses import dataclass, field
from typing import Literal

from .span import SourceSpan


@dataclass
class Character:
    name: str
    status: Literal["alive", "dead"]
    location: str | None
    status_span: SourceSpan
    location_span: SourceSpan
    day: int | None = None
    initial_unanchored: bool = False


@dataclass
class Item:
    owner: str
    span: SourceSpan
    name: str = ""


@dataclass
class Clue:
    last: int
    span: SourceSpan
    closed: bool = False
    planted_span: SourceSpan | None = None


@dataclass
class WorldState:
    characters: dict[str, Character] = field(default_factory=dict)
    items: dict[str, Item] = field(default_factory=dict)
    clues: dict[str, Clue] = field(default_factory=dict)
    anchors: dict[str, tuple[int, SourceSpan]] = field(default_factory=dict)
    locations: dict[str, str] = field(default_factory=dict)
    declared_clues: set[str] = field(default_factory=set)

    def person(self, key: str) -> str:
        return display(key, self.characters[key].name)

    def place(self, key: str | None) -> str:
        return display(key, self.locations.get(key)) if key else "?"

    def item(self, key: str) -> str:
        return display(key, self.items[key].name)


def display(key: str, name: str | None) -> str:
    return f"{name} ({key})" if name and name != key else key
