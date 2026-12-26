from dataclasses import dataclass
from typing import Literal

from .events import Event
from .span import SourceSpan


@dataclass(frozen=True)
class Paragraph:
    span: SourceSpan
    text: str
    ignored: frozenset[str] = frozenset()

    def at(self, offset: int) -> SourceSpan:
        prefix = self.text[:offset]
        return SourceSpan(self.span.file, self.span.line + prefix.count("\n"),
                          offset - prefix.rfind("\n"))


@dataclass(frozen=True)
class ChapterIR:
    number: int
    span: SourceSpan
    title: str
    time: int | None
    timeline: Literal["main", "flashback"]
    pov_thread: str
    paragraphs: list[Paragraph]
    events: list[Event]
    anchor_day: int | None = None
