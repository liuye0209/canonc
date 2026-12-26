from pathlib import Path

import pytest

from canonc.engine.pipeline import compile_book
from canonc.models.span import SourceSpan

LINE = "小船沿着夜色中的河流驶入一片深不见底的芦苇荡"


@pytest.mark.parametrize(("gap", "count"), [(0, 1), (1, 1), (5, 1), (6, 0)])
def test_window(tmp_path: Path, gap: int, count: int) -> None:
    for i in range(gap + 1):
        (tmp_path / f"{i}.md").write_text(LINE if i == 0 else "间章", encoding="utf-8")
    with (tmp_path / f"{gap}.md").open("a", encoding="utf-8") as stream:
        stream.write("\n\n" + LINE)
    diagnostics = compile_book(tmp_path).diagnostics
    assert [d.code for d in diagnostics] == ["W501"] * count
    if count:
        assert diagnostics[0].span.line == 3
        assert diagnostics[0].related_spans[0].line == 1


def test_names_and_containment(tmp_path: Path) -> None:
    (tmp_path / "bible.yaml").write_text("""
characters: {a: {name: 沈砚}, b: {name: 林舟}}
locations: {x: 雁关, y: 雾港}
""", encoding="utf-8")
    (tmp_path / "1.md").write_text("沈砚在雁关看见林舟乘船离开雾港前往另一座遥远而陌生的城。", encoding="utf-8")
    revised = LINE + "林舟在雾港看见沈砚乘船离开雁关前往另一座遥远而陌生的城。"
    (tmp_path / "2.md").write_text(revised, encoding="utf-8")
    d, = compile_book(tmp_path).diagnostics
    assert d.code == "W501" and "某" not in d.message
    assert d.message == f"段落近重复「{revised[:40]}…」"
    assert d.related_spans == (SourceSpan(str(tmp_path / "1.md"), 1, 1),)


def test_burst_merge(tmp_path: Path) -> None:
    for n in range(4):
        (tmp_path / f"{n}.md").write_text("不得不说啊。", encoding="utf-8")
    d, = compile_book(tmp_path).diagnostics
    assert d.code == "W502" and "不得不说啊" in d.message


def test_long_burst(tmp_path: Path) -> None:
    (tmp_path / "a.md").write_text("在这千钧一发的紧要关头。" * 4, encoding="utf-8")
    d, = compile_book(tmp_path).diagnostics
    assert d.code == "W502" and "在这千钧一发的紧" in d.message


def test_chinese_rewrite_and_overlap(tmp_path: Path) -> None:
    original = "小船沿着夜色中的河流驶入一片深不见底的芦苇荡，岸边的灯火渐渐消失在浓雾中。"
    revised = original.replace("夜色", "暮色").replace("驶入", "滑入").replace("渐渐", "慢慢")
    (tmp_path / "1.md").write_text(original + "\n\n" + revised, encoding="utf-8")
    assert [d.code for d in compile_book(tmp_path).diagnostics] == ["W501"]
    config = tmp_path / "canonc.yaml"
    config.write_text("repetition: {ngram_size: 4, jaccard_threshold: 0.65, containment_threshold: 0.85}", encoding="utf-8")
    assert not compile_book(tmp_path).diagnostics
    config.write_text("repetition: {min_overlap_chars: 40}", encoding="utf-8")
    assert not compile_book(tmp_path).diagnostics


def test_phrase_lists_and_window(tmp_path: Path) -> None:
    (tmp_path / "canonc.yaml").write_text("""
phrase_burst:
  ignore_phrases: [点了点头]
  watch_phrases: [说来也怪, 点了点头, 其实]
  window_chapters: 2
""", encoding="utf-8")
    for n in range(2):
        (tmp_path / f"{n}.md").write_text("点了点头。\n\n" * 4 + "说来也怪。其实。", encoding="utf-8")
    warnings = compile_book(tmp_path).diagnostics
    assert len(warnings) == 2
    assert all(d.code == "W502" and "2 次" in d.message for d in warnings)
    assert "说来也怪" in warnings[0].message and "其实" in warnings[1].message
    (tmp_path / "0.md").rename(tmp_path / "3.md")
    (tmp_path / "2.md").write_text("间章", encoding="utf-8")
    assert not compile_book(tmp_path).diagnostics


def test_ignore_next_keeps_original_lines(tmp_path: Path) -> None:
    (tmp_path / "bible.yaml").write_text("characters: {b: {name: 沈砚, status: dead}}", encoding="utf-8")
    (tmp_path / "1.md").write_text(
        LINE + "\n<!-- canonc-ignore-next: w103 , W501, w502 -->\n\n"
        + LINE + "\n沈砚。" + "说来也怪。" * 4 + "\n\n" + LINE + "\n是沈砚。",
        encoding="utf-8",
    )
    warnings = compile_book(tmp_path).diagnostics
    assert [(d.code, d.span.line, d.span.col) for d in warnings] == [
        ("W501", 7, 1), ("W103", 8, 2),
    ]
    assert warnings[0].related_spans[0].line == 1


def test_short_shared_fragment(tmp_path: Path) -> None:
    (tmp_path / "1.md").write_text("一步一步一步一步一步一步一步一步一步一步走。\n\n"
                                   "一步一步一步一步春风吹过山谷带来了远方故乡的消息。", encoding="utf-8")
    assert "W501" not in [d.code for d in compile_book(tmp_path).diagnostics]
    (tmp_path / "canonc.yaml").write_text("repetition: {min_overlap_chars: 8}", encoding="utf-8")
    assert "W501" in [d.code for d in compile_book(tmp_path).diagnostics]


@pytest.mark.parametrize("size", [30, 40, 41])
def test_excerpt_length(tmp_path: Path, size: int) -> None:
    text = (LINE + "，岸边的灯火渐渐消失在浓雾中，远处传来一阵歌声。")[:size]
    assert len(text) == size
    (tmp_path / "1.md").write_text(text + "\n\n" + text, encoding="utf-8")
    d, = compile_book(tmp_path, text_only=True).diagnostics
    expected = text if size <= 40 else text[:40] + "…"
    assert d.message == f"段落近重复「{expected}」"


def test_excerpt_whitespace(tmp_path: Path) -> None:
    text = LINE + "    \n\t  岸边的灯火渐渐消失在浓雾中。"
    (tmp_path / "1.md").write_text(text + "\n\n" + text, encoding="utf-8")
    d, = compile_book(tmp_path, text_only=True).diagnostics
    assert d.message == f"段落近重复「{LINE} 岸边的灯火渐渐消失在浓雾中。」"


def test_dead_names_once_per_character_per_chapter(tmp_path: Path) -> None:
    (tmp_path / "bible.yaml").write_text(
        "characters: {a: {name: 沈砚, status: dead}, b: {name: 林舟, status: dead}}",
        encoding="utf-8",
    )
    (tmp_path / "1.md").write_text("是沈砚，沈砚。\n\n他想起林舟和沈砚。\n\n林舟。", encoding="utf-8")
    (tmp_path / "2.md").write_text("沈砚。", encoding="utf-8")
    rows = compile_book(tmp_path).diagnostics
    assert [(d.code, Path(d.span.file).name, d.span.line, d.span.col) for d in rows] == [
        ("W103", "1.md", 1, 2), ("W103", "1.md", 3, 4), ("W103", "2.md", 1, 1),
    ]
