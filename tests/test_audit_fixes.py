import json
from pathlib import Path

import pytest

from canonc.cli import main
from canonc.engine.pipeline import compile_book, project_root
from canonc.engine.reducer import replay
from canonc.models.chapter import ChapterIR
from canonc.models.diagnostic import InputError
from canonc.models.events import (
    MoveEvent, ResolveClueEvent, StatusChangeEvent, TouchClueEvent, TransferItemEvent, UseItemEvent,
)
from canonc.models.span import SourceSpan
from canonc.parser.config_parser import parse_config
from canonc.rules.base import Registry


@pytest.fixture
def book(tmp_path):
    root = tmp_path / "book"
    (root / "chapters").mkdir(parents=True)
    (root / "bible.yaml").write_text(
        "locations: {x: 东, y: 西}\ncharacters: {a: {location: x}, b: {location: x, time: 0}}\n"
        "items: {ring: {owner: a}}", encoding="utf-8")
    return root


def chapter(book, name, *events, meta=""):
    path = book / "chapters" / f"{name}.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    rows = ", ".join("{type: " + event + "}" for event in events)
    path.write_text(f"---\n{meta}\nevents: [{rows}]\n---\n", encoding="utf-8")


PLANT = "plant_clue, clue: wax"
TOUCH = "touch_clue, clue: wax"
CLOSE = "resolve_clue, clue: wax"
DIE = "status_change, actor: b, status: dead"
GIVE = "transfer_item, item: ring, from: a, to: b"


def test_duplicate_keeps_age_and_first_span(book):
    (book / "canonc.yaml").write_text("clue_timeout: 1", encoding="utf-8")
    chapter(book, 1, PLANT)
    chapter(book, 2, TOUCH)
    chapter(book, 3)
    chapter(book, 4, PLANT)
    result = compile_book(book)
    assert [d.code for d in result.diagnostics] == ["W401", "E402"]
    assert result.world.clues["wax"].last == 2
    assert Path(result.diagnostics[1].related_spans[0].file).name == "1.md"
    assert len([t for t in result.trace if "wax" in t.entities]) == 2


@pytest.mark.parametrize("event", [PLANT, TOUCH])
def test_closed_clue(book, event):
    chapter(book, 1, PLANT)
    chapter(book, 2, CLOSE)
    chapter(book, 3, event)
    result = compile_book(book)
    error, = result.diagnostics
    clue = result.world.clues["wax"]
    assert clue.closed and error.code == "E402" and error.related_spans == (clue.span,)
    assert Path(clue.span.file).name == "2.md"


def test_unplanted_touch(book):
    chapter(book, 1, TOUCH)
    result = compile_book(book)
    assert [d.code for d in result.diagnostics] == ["E402"]
    assert not result.world.clues and not any("wax" in t.entities for t in result.trace)


@pytest.mark.parametrize("dead,recipient", [("b", "b"), ("a", "b"), ("a", "a"), ("ab", "b")])
def test_transfer_liveness(book, dead, recipient):
    chapter(book, 1, *(f"status_change, actor: {key}, status: dead" for key in dead))
    chapter(book, 2, f"transfer_item, item: ring, from: a, to: {recipient}")
    result = compile_book(book)
    assert [d.code for d in result.diagnostics] == ["E101"] * len(dead)
    assert [d.related_spans for d in result.diagnostics] == [
        (result.world.characters[key].status_span,) for key in dead]
    assert result.world.items["ring"].owner == "a"
    assert sum("ring" in t.entities for t in result.trace) == 1


def test_audit_combined(book):
    chapter(book, 1, PLANT, PLANT, DIE, GIVE, CLOSE, TOUCH)
    codes = [d.code for d in compile_book(book).diagnostics]
    assert len(codes) >= 3 and codes.count("E402") == 2 and "E101" in codes


def test_first_move_vs_zero(book):
    chapter(book, 1, "move, actor: a, to: y", meta="day: 100")
    result = compile_book(book)
    assert not result.diagnostics
    actor = result.world.characters["a"]
    assert (actor.location, actor.day) == ("y", 100)
    chapter(book, 2, "move, actor: a, to: x", meta="day: 100")
    chapter(book, 3, "move, actor: b, to: y", meta="day: 0\npov_thread: other")
    assert [d.code for d in compile_book(book).diagnostics] == ["E102", "E102"]


def test_dead_move_short_circuits_one_event(book):
    chapter(book, 1, DIE, "move, actor: b, to: y", PLANT, meta="day: 0")
    result = compile_book(book)
    assert [d.code for d in result.diagnostics] == ["E101"]
    assert result.world.characters["b"].location == "x" and "wax" in result.world.clues


def test_anchor_undated_boundary_without_events(book):
    chapter(book, 1, PLANT)
    chapter(book, 2, meta="day: 11")
    chapter(book, 3, "plant_clue, clue: later")
    chapter(book, 4, CLOSE, "resolve_clue, clue: later", meta="timeline: flashback\nanchor_day: 10")
    result = compile_book(book)
    error, = result.diagnostics
    assert error.code == "E402" and "later" in error.message
    assert not any(c.closed for c in result.world.clues.values())


def config_value(book, field, value):
    for key in reversed(field.split(".")):
        value = "{" + key + ": " + value + "}"
    if field.startswith("rules."):
        (book / "bible.yaml").write_text(value, encoding="utf-8")
        chapter(book, 1)
        return compile_book(book)
    config = book / "canonc.yaml"
    config.write_text(value, encoding="utf-8")
    return parse_config(config)


@pytest.mark.parametrize("field", [
    "clue_timeout", "near_duplicate.window_chapters", "repetition.window_chapters",
    "repetition.ngram_size", "repetition.min_chars", "repetition.min_overlap_chars",
    "phrase_burst.window_chapters", "phrase_burst.min_count", "phrase_burst.watch_min_count",
    "rules.w401.stale_chapters", "rules.w501.min_chars", "rules.w501.window_chapters",
    "rules.near_duplicate.window_chapters", "rules.w502.window", "rules.w502.max_count",
])
@pytest.mark.parametrize("value", ["0", "-1", "True", "1.5"])
def test_positive_fields(book, field, value):
    with pytest.raises(InputError) as error:
        config_value(book, field, value)
    assert field in str(error.value) and ">= 1" in str(error.value)


@pytest.mark.parametrize("field", ["near_duplicate.threshold", "repetition.jaccard_threshold",
                                  "repetition.containment_threshold", "rules.w501.threshold",
                                  "rules.near_duplicate.threshold"])
@pytest.mark.parametrize("value", ["0", "0.0", "-1", "1.1", "True", ".nan", ".inf", "9" * 310],
                         ids=lambda v: "huge" if len(v) > 100 else v)
def test_threshold_rejected(book, field, value):
    with pytest.raises(InputError) as error:
        config_value(book, field, value)
    assert field in str(error.value)


@pytest.mark.parametrize("value", ["1", "1.0"])
def test_threshold_and_unbounded_window(book, value):
    cfg = config_value(book, "near_duplicate", f"{{threshold: {value}, window_chapters: null}}")
    assert cfg.repetition.window_chapters is None
    assert type(cfg.repetition.jaccard_threshold) is float and cfg.repetition.jaccard_threshold == 1
    config_value(book, "rules.w501.threshold", value)


def test_trace_missing(tmp_path, capsys):
    assert main(["trace", str(tmp_path), "--entity", "a"]) == 2
    assert "缺少 bible.yaml" in capsys.readouterr().err


@pytest.mark.parametrize("kind", ["locations", "items", "clues"])
def test_global_ids(book, capsys, kind):
    (book / "bible.yaml").write_text(f"characters:\n  dup: {{}}\n{kind}:\n  dup: 值", encoding="utf-8")
    assert main(["check", str(book)]) == 2
    output = capsys.readouterr().out
    assert all(x in output for x in ["E000", "dup", "characters", kind, "第 2 行", "第 4 行"])


def test_volume_order_and_recent(book, capsys):
    names = ["vol1/01", "vol1/02", "vol1/10", "vol2/01"]
    for name in [*reversed(names), ".hidden/01", "vol2/.02"]:
        chapter(book, name, TOUCH)
    args = ["check", str(book), "--format", "json"]
    for flags, expected in [([], names), (["--recent", "1"], names[-1:])]:
        assert main(args + flags) == 1
        rows = json.loads(capsys.readouterr().out)["diagnostics"]
        assert [Path(r["span"]["file"]) for r in rows] == [
            book / "chapters" / f"{name}.md" for name in expected]
    chapter(book, "vol10/01", TOUCH)
    assert Path(compile_book(book, recent=1).diagnostics[0].span.file).parent.name == "vol10"


def link(path, target):
    try:
        path.symlink_to(target, target_is_directory=target.is_dir())
    except OSError as exc:
        pytest.skip(f"系统不支持符号链接: {exc.errno}")


@pytest.mark.parametrize("name", ["bible.yaml", "canonc.yaml", "chapters/2.md", "chapters/vol", "chapters"])
def test_outside_link(book, capsys, name):
    outside = book.parent / "outside"
    outside.mkdir()
    source = outside / "2.md"
    source.write_text("# 不得显示此行", encoding="utf-8")
    target = book / name
    if name == "chapters":
        target.rmdir()
    else:
        chapter(book, 1)
    if name == "bible.yaml":
        target.unlink()
    link(target, outside if name in ("chapters", "chapters/vol") else source)
    assert main(["check", str(book)]) == 2
    out = capsys.readouterr().out
    assert "E000" in out and "不得显示此行" not in out


def test_text_root_and_external_config(book, capsys):
    chapter(book, 1)
    config = book.parent / "external.yaml"
    config.write_text("w501: {threshold: 0.8}", encoding="utf-8")
    folder = book / "chapters"
    args = ["check", str(folder), "--text-only", "--config", str(config)]
    assert main(args) == 0
    link(folder / "2.md", book / "bible.yaml")
    assert main(args) == 2
    assert "E000" in capsys.readouterr().out


def test_directory_cycle(book, capsys):
    chapter(book, 1)
    link(book / "chapters/back", book / "chapters")
    assert main(["check", str(book)]) == 2
    assert "E000" in capsys.readouterr().out


def test_path_boundary_without_links(tmp_path):
    from canonc.engine.pipeline import checked_path

    root = tmp_path / "novel"
    assert checked_path(root, root / "vol" / ".." / "1.md") == root.resolve() / "1.md"
    with pytest.raises(InputError):
        checked_path(root, root / ".." / "novel-copy" / "1.md")


def test_first_resolution_remains_related(book):
    chapter(book, 1, PLANT)
    chapter(book, 2, CLOSE)
    chapter(book, 3, CLOSE, PLANT, TOUCH)
    errors = compile_book(book).diagnostics
    assert [d.code for d in errors] == ["E402"] * 3
    assert all(Path(d.related_spans[0].file).name == "2.md" for d in errors)


def test_live_ownership_message(book):
    chapter(book, 1, "use_item, actor: b, item: ring")
    error, = compile_book(book).diagnostics
    assert error.code == "E301" and "ring 属于 a，b" in error.message


def test_external_target_is_never_opened(book, monkeypatch, capsys):
    chapter(book, 1)
    target = book.parent / "outside.md"
    target.write_text("正文", encoding="utf-8")
    link(book / "chapters/2.md", target)
    original = Path.open

    def guarded(path, *args, **kwargs):
        assert path.resolve() != target.resolve()
        return original(path, *args, **kwargs)

    monkeypatch.setattr(Path, "open", guarded)
    assert main(["check", str(book)]) == 2
    assert "E000" in capsys.readouterr().out


def test_anchor_crosses_only_one_thread(book):
    chapter(book, 1, PLANT, meta="time: 12")
    chapter(book, 2, "plant_clue, clue: late")
    chapter(book, 3, TOUCH, CLOSE, "plant_clue, clue: early", meta="pov_thread: other\ntime: 5")
    chapter(book, 4, "plant_clue, clue: free", meta="pov_thread: other")
    chapter(book, 5, *(f"resolve_clue, clue: {key}" for key in ("late", "early", "free")),
            meta="timeline: flashback\nanchor_day: 5")
    result = compile_book(book)
    error, = result.diagnostics
    assert error.code == "E402" and "late" in error.message
    assert [t.entities for t in result.trace if t.flashback] == [("early",), ("free",)]


def test_undated_moves(book):
    chapter(book, 1, "move, actor: a, to: y", "move, actor: b, to: y, travel: true")
    chapter(book, 2, "move, actor: a, to: x", "move, actor: b, to: x")
    result = compile_book(book)
    assert [(Path(d.span.file).name, d.code) for d in result.diagnostics] == [("2.md", "E102")] * 2
    assert result.world.characters["b"].day == 0
    assert not result.world.characters["a"].initial_unanchored


def test_invalid_resolve_not_committed(book):
    chapter(book, 1, CLOSE, PLANT, CLOSE, CLOSE)
    chapter(book, 2, meta="timeline: flashback\nanchor_day: 1")
    result = compile_book(book)
    assert [d.code for d in result.diagnostics] == ["E402", "E402"]
    assert [t.description for t in result.trace if "wax" in t.entities] == ["wax 埋设", "wax 回收"]


def test_declared_clue(book, capsys):
    chapter(book, 1)
    bible = book / "bible.yaml"
    bible.write_text("clues: {wax: 封蜡}", encoding="utf-8")
    assert main(["trace", str(book), "--entity", "wax"]) == 0
    assert "wax 暂无事件轨迹" in capsys.readouterr().out
    bible.write_text("clues: {wax: [1, 2, 3]}", encoding="utf-8")
    with pytest.raises(InputError):
        compile_book(book)


def test_external_non_markdown_link(book, capsys):
    from canonc.engine.pipeline import PathError

    source = book.parent / "outside.txt"
    source.write_text("不得显示此行", encoding="utf-8")
    path = book / "chapters/leak.txt"
    link(path, source)
    with pytest.raises(PathError):
        compile_book(path)
    assert main(["check", str(path)]) == 2
    assert "不得显示此行" not in capsys.readouterr().out


def test_relative_chapter_paths(book, monkeypatch):
    chapter(book, "vol1/01", PLANT)
    monkeypatch.chdir(book / "chapters")
    assert main(["check", "."]) == 0
    monkeypatch.chdir("vol1")
    assert main(["check", "."]) == main(["check", "01.md"]) == 0


def test_prior_block_does_not_hide_continuity(book):
    from canonc.rules.base import BaseRule, Registry
    from canonc.rules.state import Continuity

    class Block(BaseRule):
        def on_event(self, ctx, chapter, event):
            ctx.block_sync = True

    chapter(book, 1, "move, actor: b, to: y", "use_item, actor: b, item: ring")
    result = compile_book(book, registry=Registry(Block(), Continuity()))
    assert {d.code for d in result.diagnostics} == {"E102", "E301"}


def test_version(capsys):
    with pytest.raises(SystemExit) as exc:
        main(["--version"])
    assert exc.value.code == 0
    assert capsys.readouterr().out.strip() == "canonc 0.1.5"


def test_redirected_stderr(book, capsys, monkeypatch):
    import sys

    chapter(book, 1)
    monkeypatch.delenv("NO_COLOR", raising=False)
    monkeypatch.setattr(sys.stdout, "isatty", lambda: True)
    monkeypatch.setattr(sys.stderr, "isatty", lambda: False)
    assert main(["trace", str(book), "--entity", "missing"]) == 2
    err = capsys.readouterr().err
    assert "E000" in err and "\033[" not in err


def test_empty_registry_demo():
    result = compile_book(Path("examples/demo-novel"), registry=Registry())
    assert not result.diagnostics
    assert result.trace and all("red_thread" not in row.entities for row in result.trace)


def test_empty_registry_orphan_references(book):
    chapter(book, 1)
    baseline = compile_book(book, registry=Registry())
    span = SourceSpan("2.md", 1, 1)
    events = [
        TouchClueEvent(span, "missing"), ResolveClueEvent(span, "missing"),
        MoveEvent(span, "missing", "y"), MoveEvent(span, "a", "missing"),
        MoveEvent(span, "a", "y", origin="missing"),
        StatusChangeEvent(span, "missing", "dead"),
        TransferItemEvent(span, "missing", "a", "b"),
        TransferItemEvent(span, "ring", "missing", "b"),
        TransferItemEvent(span, "ring", "a", "missing"),
        UseItemEvent(span, "missing", "a"), UseItemEvent(span, "ring", "missing"),
    ]
    ir = ChapterIR(2, span, "", None, "main", "main", [], events)
    ctx, trace = replay(baseline.world, [ir], Registry(), 10)
    assert ctx.world == baseline.world
    assert trace == baseline.trace


def test_empty_registry_clue_lifecycle(book):
    chapter(book, 1, PLANT, PLANT, TOUCH, CLOSE, TOUCH, CLOSE, PLANT)
    result = compile_book(book, registry=Registry())
    assert [t.description for t in result.trace if "wax" in t.entities] == ["wax 埋设", "wax 推进", "wax 回收"]
    assert result.world.clues["wax"].closed


@pytest.mark.parametrize("with_bible", [True, False])
def test_cross_project_root(tmp_path, monkeypatch, with_bible):
    (tmp_path / "A" / "chapters").mkdir(parents=True)
    other = tmp_path / "B"
    (other / "chapters").mkdir(parents=True)
    if with_bible:
        (other / "bible.yaml").write_text("{}", encoding="utf-8")
    monkeypatch.chdir(tmp_path / "A" / "chapters")
    assert project_root(Path("../../B")) == other
    assert project_root(Path("../../B/chapters")) == other


@pytest.mark.parametrize("subdir", ["", "vol1"])
def test_nested_chapters_from_outer_folder(book, monkeypatch, capsys, subdir):
    chapter(book, Path(subdir) / "01", TOUCH)
    chapter(book, Path(subdir) / "chapters/02", TOUCH)
    monkeypatch.chdir(book / "chapters" / subdir)
    assert main(["check", ".", "--format", "json"]) == 1
    rows = json.loads(capsys.readouterr().out)["diagnostics"]
    assert [Path(r["span"]["file"]).as_posix() for r in rows] == ["01.md", "chapters/02.md"]


@pytest.mark.parametrize("name", ["book", "chapters"])
def test_project_root_skips_readme(book, monkeypatch, capsys, name):
    if name != book.name:
        book = book.rename(book.parent / name)
    chapter(book, "01", TOUCH)
    content = (book / "chapters/01.md").read_text(encoding="utf-8")
    (book / "README.md").write_text(content, encoding="utf-8")
    monkeypatch.chdir(book)
    assert main(["check", ".", "--format", "json"]) == 1
    rows = json.loads(capsys.readouterr().out)["diagnostics"]
    assert [Path(r["span"]["file"]).as_posix() for r in rows] == ["chapters/01.md"]
