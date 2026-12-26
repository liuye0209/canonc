import json
import os
import random
import re
import subprocess
import sys
from difflib import SequenceMatcher
from pathlib import Path

import pytest

from canonc.cli import main
from canonc.engine.pipeline import compile_book
from canonc.models.config import RepetitionConfig
from canonc.models.diagnostic import Diagnostic, InputError
from canonc.models.span import SourceSpan
from canonc.parser.config_parser import parse_config, rule_config
from canonc.parser.yaml_loader import load_yaml
from canonc.rules.base import Registry
from canonc.rules.text import Repetition

LINE = "小船沿着夜色中的河流驶入一片深不见底的芦苇荡"


def corpus(root):
    rng = random.Random(202615)
    (root / "bible.yaml").write_text(
        "characters: {a: {name: 林舟}, b: {name: 沈砚}}\nlocations: {x: 雾港, y: 雁关}", encoding="utf-8")
    base = "甲乙丙丁戊己庚辛壬癸子丑寅卯辰巳午未申酉戌亥"
    # 20 distinct trigrams, of which 10, 15, 17 or 20 survive a suffix edit.
    variants = [base[:n + 2] + "天地玄黄宇宙洪荒日月"[:20 - n] for n in (10, 15, 17, 20)]
    rows = []
    for i in range(1, 9):
        paras = [LINE, LINE + base * 2, "林舟在雾港" + base, "沈砚在雁关" + base,
                 base, *variants, "甲乙丙" * 8, "丙甲乙" * 8]
        paras += ["".join(rng.choices(base, k=28)) for _ in range(4)]
        rng.shuffle(paras)
        if i in (1, 8):
            paras.append("南山脚下的破庙里还留着那匹从边关跑回来的白马")
        path = root / f"{i}.md"
        path.write_text("\n\n".join(paras), encoding="utf-8")
        rows.extend((i, SourceSpan(str(path), 2 * k + 1, 1), p) for k, p in enumerate(paras))
    return rows


def brute(rows, config):
    history = []
    result = []
    for chapter, span, raw in rows:
        text = re.sub(r"\W+", "", re.sub("林舟|沈砚|雾港|雁关", "某", raw))
        grams = {text[i:i + 3] for i in range(len(text) - 2)}
        best = None
        for serial, (day, old, features, _) in enumerate(history):
            if config.window_chapters and chapter - day >= config.window_chapters:
                continue
            common = len(grams & features)
            j = common / len(grams | features)
            c = common / min(len(grams), len(features))
            if not common or (j < config.jaccard_threshold and c < config.containment_threshold):
                continue
            blocks = SequenceMatcher(None, text, old, autojunk=False).get_matching_blocks()
            if sum(b.size for b in blocks) >= config.min_overlap_chars:
                best = max(best or (0, 0, -1), (j, c, serial))
        if best:
            excerpt = raw[:40] + ("…" if len(raw) > 40 else "")
            result.append(Diagnostic("W501", "warning", f"段落近重复「{excerpt}」", span,
                                     (history[best[2]][3],), "对照前文，删去重复叙述或补充新信息。"))
        history.append((chapter, text, grams, span))
    return result


@pytest.mark.parametrize("window", [None, 1, 3])
@pytest.mark.parametrize("j,c", [(t, t) for t in (0.0, 0.5, 0.75, 0.85, 1.0)] + [(0.5, 1.0), (1.0, 0.5)])
def test_join_against_brute(tmp_path, window, j, c):
    rows = corpus(tmp_path)
    config = RepetitionConfig(window_chapters=window, jaccard_threshold=j, containment_threshold=c)
    actual = compile_book(tmp_path, registry=Registry(Repetition(config))).diagnostics
    assert actual == brute(rows, config)


@pytest.mark.parametrize("value", ["0", "-1", "true", "false", "1.0", "'3'", "[]"])
def test_invalid_window(tmp_path, value):
    path = tmp_path / "canonc.yaml"
    path.write_text(f"near_duplicate: {{window_chapters: {value}}}", encoding="utf-8")
    with pytest.raises(InputError, match="window_chapters"):
        parse_config(path)


@pytest.mark.parametrize("value,count", [("null", 2), ("1", 1), ("7", 1), ("8", 2)])
def test_window_bounds(tmp_path, value, count):
    for i in range(8):
        (tmp_path / f"{i}.md").write_text(LINE if not i else LINE + "\n\n" + LINE if i == 7 else "雨", encoding="utf-8")
    path = tmp_path / "canonc.yaml"
    path.write_text(f"near_duplicate: {{window_chapters: {value}}}", encoding="utf-8")
    assert len(compile_book(tmp_path).diagnostics) == count


@pytest.mark.parametrize("fields,expected", [
    ("{}", 6), ("{threshold: 0.85}", 6), ("{window_chapters: null}", None),
])
def test_near_duplicate_window(tmp_path, fields, expected):
    assert RepetitionConfig().window_chapters == 6
    for i in range(7):
        (tmp_path / f"{i}.md").write_text(LINE if i in (0, 6) else "雨", encoding="utf-8")
    path = tmp_path / "canonc.yaml"
    path.write_text(f"near_duplicate: {fields}", encoding="utf-8")
    near = parse_config(path).near_duplicate
    assert near.window_chapters == expected
    if "threshold" in fields:
        assert near.jaccard_threshold == near.containment_threshold == 0.85
    assert [d.code for d in compile_book(tmp_path).diagnostics] == (["W501"] if expected is None else [])


@pytest.mark.parametrize("lower,middle,upper,expected", [
    ("null", "threshold: 0.85", "", None),
    ("3", "", "threshold: 0.85", 3),
    ("3", "threshold: 0.85", "window_chapters: null", None),
    ("null", "threshold: 0.85", "window_chapters: 4", 4),
])
def test_near_duplicate_layers(tmp_path, lower, middle, upper, expected):
    path = tmp_path / "canonc.yaml"
    path.write_text(f"near_duplicate: {{window_chapters: {lower}}}", encoding="utf-8")
    bible = load_yaml(f"rules: {{near_duplicate: {{{middle}}}}}", "b")
    override = tmp_path / "rules.yaml"
    override.write_text(f"near_duplicate: {{{upper}}}", encoding="utf-8")
    near = rule_config(parse_config(path), bible, override).near_duplicate
    assert near.window_chapters == expected
    assert near.jaccard_threshold == near.containment_threshold == 0.85


def test_window_priority(tmp_path):
    path = tmp_path / "canonc.yaml"
    path.write_text("near_duplicate: {window_chapters: 20}", encoding="utf-8")
    config = parse_config(path)
    bible = load_yaml("rules: {w501: {window_chapters: 3, min_chars: 10}}", "b")
    assert rule_config(config, bible, None).repetition.window_chapters == 3
    path.write_text("near_duplicate: {window_chapters: null}", encoding="utf-8")
    merged = rule_config(config, bible, path).near_duplicate
    assert merged.window_chapters is None and merged.min_chars == 10


@pytest.mark.parametrize("bad", ["0", "-5", "1.2", "abc"])
def test_bad_recent(bad, capsys):
    with pytest.raises(SystemExit) as exc:
        main(["check", ".", "--recent", bad])
    assert exc.value.code == 2 and "--recent" in capsys.readouterr().err


def test_recent_flags_and_history(tmp_path, capsys):
    config = tmp_path / "rules.yaml"
    config.write_text("w501: {min_chars: 5}", encoding="utf-8")
    (tmp_path / "2.md").write_text("一片芦苇荡\n\n一片芦苇荡", encoding="utf-8")
    last = tmp_path / "10.md"
    last.write_text("雨停了", encoding="utf-8")
    args = ["check", str(tmp_path), "--strict", "--format", "json", "--text-only", "--config", str(config)]
    assert main(args + ["--recent", "1"]) == 0
    assert json.loads(capsys.readouterr().out)["diagnostics"] == []
    last.write_text("一片芦苇荡", encoding="utf-8")
    assert main(args + ["--recent", "1", "--ignore", "W502"]) == 1
    row, = json.loads(capsys.readouterr().out)["diagnostics"]
    assert row["span"]["file"] == str(last) and row["related_spans"][0]["line"] == 3
    assert main(args + ["--recent", "10"]) == 1
    assert len(json.loads(capsys.readouterr().out)["diagnostics"]) == 2
    assert main(args + ["--recent", "1", "--ignore", "W501"]) == 0


def test_recent_state_and_errors(tmp_path, capsys):
    bible = tmp_path / "bible.yaml"
    bible.write_text("characters: {a: {name: 林舟}}", encoding="utf-8")
    first = tmp_path / "1.md"
    first.write_text("---\nevents: [{type: status_change, actor: a, status: dead}]\n---\n", encoding="utf-8")
    (tmp_path / "2.md").write_text("林舟", encoding="utf-8")
    args = ["check", str(tmp_path), "--recent", "1"]
    assert main(args) == 0 and "W103" in capsys.readouterr().out
    for path in (first, bible):
        path.write_text("---\n[", encoding="utf-8")
        assert main(args) == 2
        out = capsys.readouterr().out
        assert "E000" in out and str(path) in out


def test_join_hash_seeds(tmp_path):
    corpus(tmp_path)
    (tmp_path / "canonc.yaml").write_text("near_duplicate: {window_chapters: null}", encoding="utf-8")
    outputs = set()
    for seed in ("1", "random", "random"):
        run = subprocess.run([sys.executable, "-m", "canonc", "check", str(tmp_path),
                              "--recent", "3", "--format", "json"], capture_output=True,
                             encoding="utf-8", env={**os.environ, "PYTHONHASHSEED": seed})
        assert run.returncode == 0 and "W501" in run.stdout
        outputs.add(run.stdout)
    assert len(outputs) == 1


def test_burst_expiry_and_reactivation(tmp_path):
    (tmp_path / "canonc.yaml").write_text(
        "phrase_burst: {window_chapters: 2, min_count: 4, ignore_phrases: [说来很怪]}", encoding="utf-8")
    for i, n in enumerate((9, 2, 1, 3), 1):
        (tmp_path / f"{i}.md").write_text("说来很怪。" * 5 + "说来也怪。" * n, encoding="utf-8")
    result = compile_book(tmp_path, text_only=True, ignore=frozenset({"W501"}))
    assert [(d.message, Path(d.span.file).name, d.span.col, Path(d.related_spans[0].file).name,
             d.related_spans[0].col) for d in result.diagnostics] == [
        ("「说来也怪」在窗口中出现 9 次", "1.md", 66, "1.md", 26),
        ("「说来也怪」在窗口中出现 4 次", "4.md", 36, "3.md", 26),
    ]


def test_terminal_reads_only_reported_files(tmp_path, monkeypatch):
    from canonc.reporters import terminal

    for n in range(10):
        (tmp_path / f"{n}.md").write_text("天晴", encoding="utf-8")
    last = tmp_path / "10.md"
    last.write_text("\ufeff雨。\r\n\r\n" + "说来也怪。" * 4 + "\r\r" + "显而易见。" * 4, encoding="utf-8", newline="")
    rows = compile_book(tmp_path, text_only=True).diagnostics
    reads = []
    original = terminal.read

    def record(path):
        reads.append(path)
        return original(path)

    monkeypatch.setattr(terminal, "read", record)
    report = terminal.render(rows)
    assert reads == [last] and "3 | 说来也怪" in report and "5 | 显而易见" in report
