from dataclasses import dataclass
from typing import Protocol

from ..models.chapter import ChapterIR
from ..models.diagnostic import Diagnostic
from ..models.events import Event
from ..models.world import WorldState


@dataclass
class Context:
    world: WorldState
    diagnostics: list[Diagnostic]
    clue_timeout: int
    main_count: int = 0
    block_sync: bool = False


class Rule(Protocol):
    def on_chapter_start(self, ctx: Context, chapter: ChapterIR) -> None: ...
    def on_event(self, ctx: Context, chapter: ChapterIR, event: Event) -> None: ...
    def on_chapter_end(self, ctx: Context, chapter: ChapterIR) -> None: ...
    def on_book_end(self, ctx: Context) -> None: ...


class BaseRule:
    def on_chapter_start(self, ctx: Context, chapter: ChapterIR) -> None:
        pass

    def on_event(self, ctx: Context, chapter: ChapterIR, event: Event) -> None:
        pass

    def on_chapter_end(self, ctx: Context, chapter: ChapterIR) -> None:
        pass

    def on_book_end(self, ctx: Context) -> None:
        pass


class Registry:
    def __init__(self, *rules: Rule) -> None:
        self.rules = list(rules)

    def register(self, rule: Rule) -> None:
        self.rules.append(rule)
