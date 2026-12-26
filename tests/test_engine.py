from pathlib import Path

import pytest

from canonc.engine.pipeline import compile_book
from canonc.models.chapter import ChapterIR
from canonc.models.events import Event
from canonc.rules.base import BaseRule, Context, Registry


@pytest.fixture
def book(tmp_path: Path) -> Path:
    (tmp_path / "bible.yaml").write_text("""
locations: {x: 东城, y: 西城}
characters:
  a: {name: 林舟, location: x, time: 1}
  b: {name: 沈砚}
items: {seal: {owner: a}}
""", encoding="utf-8")
    return tmp_path


def chapter(book: Path, n: int, meta: str, text: str = "") -> None:
    (book / f"{n}.md").write_text(f"---\n{meta}\n---\n{text}", encoding="utf-8")


def test_emit_and_sync(book: Path) -> None:
    chapter(book, 1, """time: 1
events:
  - {type: move, actor: a, to: y}
  - {type: move, actor: a, from: y, to: y}
  - {type: use_item, actor: b, item: seal}
  - {type: transfer_item, from: b, to: a, item: seal}
  - {type: status_change, actor: b, status: dead}
  - {type: status_change, actor: b, status: alive}
  - {type: move, actor: b, to: x}""")
    result = compile_book(book)
    assert [d.code for d in result.diagnostics] == ["E102", "E301", "E301", "E101", "E101"]
    assert result.world.characters["a"].location == "y"
    assert result.world.items["seal"].owner == "a"
    assert result.world.characters["b"].status == "dead"
    assert result.world.characters["b"].location is None


def test_flashback(book: Path) -> None:
    chapter(book, 1, "time: 4\nevents: [{type: status_change, actor: b, status: dead}]", "沈砚")
    chapter(book, 2, """time: 2
timeline: flashback
events:
  - {type: move, actor: a, to: y}
  - {type: transfer_item, from: a, to: b, item: seal}
  - {type: plant_clue, clue: wax}""", "沈砚")
    chapter(book, 3, "time: 3", "门开了。\n是沈砚。")
    result = compile_book(book)
    assert [d.code for d in result.diagnostics] == ["E201", "W103"]
    assert result.diagnostics[1].span.col == 2
    assert result.world.characters["a"].location == "x"
    assert result.world.items["seal"].owner == "a"
    assert not result.world.clues
    assert result.trace[-1].flashback


def test_threads_and_natural_order(book: Path) -> None:
    chapter(book, 1, "time: 9")
    chapter(book, 2, "time: 2\npov_thread: b")
    chapter(book, 3, "time: 4")
    chapter(book, 10, "time: 5")
    result = compile_book(book)
    assert [d.code for d in result.diagnostics] == ["E201"]
    assert result.world.anchors["main"][0] == 5
    assert result.world.anchors["b"][0] == 2


def test_clues(book: Path) -> None:
    (book / "canonc.yaml").write_text("clue_timeout: 1", encoding="utf-8")
    chapter(book, 1, "events: [{type: plant_clue, clue: wax}]")
    chapter(book, 2, "events: [{type: touch_clue, clue: wax}]")
    chapter(book, 3, "time: 3")
    assert not compile_book(book).diagnostics
    chapter(book, 4, "time: 4")
    assert [d.code for d in compile_book(book).diagnostics] == ["W401"]
    chapter(book, 5, """events:
  - {type: resolve_clue, clue: wax}
  - {type: resolve_clue, clue: wax}""")
    assert [d.code for d in compile_book(book).diagnostics] == ["E402"]


def test_hooks(book: Path) -> None:
    calls: list[str] = []

    class Spy(BaseRule):
        def on_chapter_start(self, ctx: Context, chapter: ChapterIR) -> None:
            calls.append("start")

        def on_event(self, ctx: Context, chapter: ChapterIR, event: Event) -> None:
            calls.append(ctx.world.characters["a"].status)

        def on_chapter_end(self, ctx: Context, chapter: ChapterIR) -> None:
            calls.append(ctx.world.characters["a"].status)

        def on_book_end(self, ctx: Context) -> None:
            calls.append("end")

    registry = Registry()
    registry.register(Spy())
    chapter(book, 1, "events: [{type: status_change, actor: a, status: dead}]")
    compile_book(book, registry=registry)
    assert calls == ["start", "alive", "dead", "end"]


def test_dead_actor_cannot_sync(book: Path) -> None:
    chapter(book, 1, """events:
  - {type: status_change, actor: b, status: dead}
  - {type: use_item, actor: b, item: seal}
  - {type: use_item, actor: a, item: seal}
  - type: transfer_item
    item: seal
    from: b
    to: b
  - {type: use_item, actor: a, item: seal}""")
    result = compile_book(book)
    assert [(d.code, d.span.line) for d in result.diagnostics] == [
        ("E101", 4), ("E101", 8),
    ]
    assert result.world.items["seal"].owner == "a"
    rows = [row for row in result.trace if "seal" in row.entities]
    assert len(rows) == 3 and all("→" not in row.description for row in rows)
    assert all("沈砚" not in row.description for row in rows)


def test_use_read_only_and_transfer_sync(book: Path) -> None:
    chapter(book, 1, """events:
  - {type: use_item, actor: b, item: seal}
  - {type: use_item, actor: a, item: seal}
  - {type: transfer_item, from: b, to: b, item: seal}
  - {type: use_item, actor: b, item: seal}""")
    result = compile_book(book)
    assert [(d.code, d.span.line) for d in result.diagnostics] == [("E301", 3), ("E301", 5)]
    assert result.diagnostics[0].related_spans == result.diagnostics[1].related_spans
    assert result.world.items["seal"].owner == "b"
    assert "林舟 (a) → 沈砚 (b)" in result.trace[-2].description
    assert "→" not in result.trace[-3].description


def test_anchor_replays_only_prior_dated_main_events(book: Path) -> None:
    chapter(book, 1, """day: 10
events:
  - {type: transfer_item, from: a, to: b, item: seal}
  - {type: move, actor: b, to: x}""")
    chapter(book, 2, """time: 30
events:
  - {type: transfer_item, from: b, to: a, item: seal}
  - {type: status_change, actor: b, status: dead}""")
    chapter(book, 3, "events: [{type: plant_clue, clue: undated}]")
    chapter(book, 4, """timeline: flashback
anchor_day: 20
day: 20
events:
  - {type: use_item, actor: b, item: seal}
  - {type: move, actor: b, from: x, to: y}
  - {type: transfer_item, from: b, to: a, item: seal}
  - {type: plant_clue, clue: past}""", "沈砚")
    chapter(book, 5, """timeline: flashback
anchor_day: 10
events:
  - {type: use_item, actor: b, item: seal}
  - {type: move, actor: b, to: y}
  - {type: resolve_clue, clue: undated}
  - {type: resolve_clue, clue: past}""", "沈砚")
    chapter(book, 6, "timeline: flashback\nanchor_day: 30", "沈砚")
    result = compile_book(book)
    assert [(Path(d.span.file).name, d.code) for d in result.diagnostics] == [
        ("5.md", "E102"), ("5.md", "E402"), ("5.md", "E402"), ("6.md", "W103"),
    ]
    assert result.world.characters["b"].status == "dead"
    assert result.world.characters["b"].location == "x"
    assert result.world.items["seal"].owner == "a"
    assert set(result.world.clues) == {"undated"}
    assert result.world.anchors["main"][0] == 30
    assert sum(row.flashback for row in result.trace) == 6
    assert len(result.trace) == 3 + 5 + 6


def test_diagnostic_ties(book: Path) -> None:
    from canonc.models.diagnostic import Diagnostic
    from canonc.models.span import SourceSpan

    class Ties(BaseRule):
        def on_book_end(self, ctx: Context) -> None:
            for col, code, message in [(2, "W501", "b"), (2, "W502", "a"),
                                       (1, "W502", "c"), (2, "W501", "a")]:
                span = SourceSpan(str(book / "1.md"), 1, col)
                ctx.diagnostics.append(Diagnostic(code, "warning", message, span))

    chapter(book, 1, "time: 1")
    result = compile_book(book, registry=Registry(Ties()))
    assert [(d.span.col, d.code, d.message) for d in result.diagnostics] == [
        (1, "W502", "c"), (2, "W501", "a"), (2, "W501", "b"), (2, "W502", "a"),
    ]


@pytest.mark.parametrize("prefix", ["", "ch"])
def test_unpadded_chapter_order(book: Path, prefix: str) -> None:
    for n in (10, 2):
        (book / f"{prefix}{n}.md").write_text(f"---\ntime: {n}\n---\n", encoding="utf-8")
    result = compile_book(book)
    assert not result.diagnostics
    assert result.world.anchors["main"][0] == 10
