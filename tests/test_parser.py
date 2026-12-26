from pathlib import Path

import pytest

from canonc.models.diagnostic import InputError
from canonc.models.span import SourceSpan
from canonc.models.world import WorldState
from canonc.parser.chapter_parser import parse_chapter
from canonc.parser.yaml_loader import load_yaml


def test_yaml_positions() -> None:
    data = load_yaml("events:\n  - type: plant_clue\n    clue: blue", "a", 1)
    row = data["events"][0]
    assert data["__line__"] == 2
    assert row.__line__ == 3
    assert row.at("clue") == SourceSpan("a", 4, 11)
    assert list(row) == ["type", "clue"]


@pytest.mark.parametrize(("source", "line"), [
    ("k: a\nk: b", 2), ("events:\n - 4", 2), ("events:\n - type: bad", 2),
    ("events:\n - type: plant_clue\n   clue: 1", 3), ("time: -1", 1),
    ("time: 2020-55-99", 1), ("time: false", 1), ("events: [}", 1),
    ("title: !!python/object:foo {}", 1), ("timeline: other", 1),
])
def test_bad_frontmatter(tmp_path: Path, source: str, line: int) -> None:
    path = tmp_path / "a.md"
    path.write_text(f"---\n{source}\n---\n正文", encoding="utf-8")
    with pytest.raises(InputError) as error:
        parse_chapter(path, 1, WorldState())
    assert error.value.diagnostic.span.line == line + 1


def test_chapter_offsets(tmp_path: Path) -> None:
    path = tmp_path / "a.md"
    path.write_bytes("\ufeff---\r\nevents:\r\n  - type: plant_clue\r\n    clue: wax\r\n---\r\n\r\n一\r\n二三\r\n\r\n四".encode())
    chapter = parse_chapter(path, 1, WorldState())
    assert chapter.events[0].span == SourceSpan(str(path), 3, 5)
    assert [p.span.line for p in chapter.paragraphs] == [7, 10]
    assert chapter.paragraphs[0].at(3) == SourceSpan(str(path), 8, 2)


def test_directive_is_not_body(tmp_path: Path) -> None:
    path = tmp_path / "a.md"
    path.write_text("前段\n<!-- CANONC-IGNORE-NEXT: w501, W103 -->\n\n后段\n续行\n\n末段", encoding="utf-8")
    first, second, last = parse_chapter(path, 1, WorldState()).paragraphs
    assert [p.text for p in (first, second, last)] == ["前段", "后段\n续行", "末段"]
    assert second.ignored == {"W501", "W103"} and not last.ignored
    assert second.at(3).line == 5 and last.span.line == 7


@pytest.mark.parametrize("config", [
    "repetition: {ngram_size: 0}",
    "repetition: {containment_threshold: 1.1}",
    "repetition: {jaccard_threshold: true}",
    "phrase_burst: {watch_phrases: abc}",
    "phrase_burst: {ignore_phrases: [1]}",
    "phrase_burst: {window_chapters: 0}",
])
def test_invalid_text_config(tmp_path: Path, config: str) -> None:
    from canonc.parser.config_parser import parse_config

    path = tmp_path / "canonc.yaml"
    path.write_text(config, encoding="utf-8")
    with pytest.raises(InputError):
        parse_config(path)
