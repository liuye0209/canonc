import json
import os
import random
import re
import subprocess
import sys
from collections import defaultdict
from types import SimpleNamespace

import pytest

from canonc.engine.pipeline import compile_book
from canonc.models.chapter import Paragraph
from canonc.models.config import PhraseConfig, RepetitionConfig
from canonc.models.diagnostic import Diagnostic
from canonc.models.span import SourceSpan
from canonc.rules import text
from canonc.rules.base import BaseRule, Registry


class Brute(BaseRule):
    """Rescan every paragraph and compare all qualified pairs without production helpers."""

    def __init__(self, config, low=3, high=8):
        self.config = config
        self.low, self.high = low, high
        self.window = []
        self.active = set()

    def on_chapter_end(self, ctx, chapter):
        cfg = self.config
        self.window.append(chapter)
        self.window = self.window[-cfg.window_chapters:]
        hits = defaultdict(list)
        explicit = set(cfg.watch_phrases + cfg.extra_phrases)
        for ch in self.window:
            for p in ch.paragraphs:
                if "W502" in p.ignored:
                    continue
                masked = p.text
                for word in cfg.ignore_phrases:
                    masked = masked.replace(word, " " * len(word))
                for word in explicit:
                    if self.low <= len(word) <= self.high and re.fullmatch("[一-鿿]+", word):
                        continue
                    for m in re.finditer(f"(?={re.escape(word)})", masked):
                        hits[word].append((p, m.start()))
                for run in re.finditer("[一-鿿]+", masked):
                    for n in range(self.low, self.high + 1):
                        for i in range(run.start(), run.end() - n + 1):
                            hits[p.text[i:i + n]].append((p, i))
        hot = {w: len(v) for w, v in hits.items()
               if len(v) >= (cfg.watch_min_count if w in cfg.watch_phrases else cfg.min_count)}
        selected = set()
        for word, count in hot.items():
            if word in explicit:
                selected.add(word)
                continue
            if any(word != other and word in other and count == n for other, n in hot.items()):
                continue
            if len(word) == 8:
                p, i = hits[word][-1]
                prior = p.text[i - 1:i + 7]
                if (i and prior != word and hot.get(prior) == count
                        and all(j and q.text[j - 1] == prior[0] for q, j in hits[word])):
                    continue
            selected.add(word)
        for w in sorted(selected - self.active, key=lambda w: (-len(w), w)):
            p, i = hits[w][-1]
            first, j = hits[w][0]
            ctx.diagnostics.append(Diagnostic(
                "W502", "warning", f"「{w}」在窗口中出现 {hot[w]} 次", p.at(i),
                (first.at(j),), "精简口癖或变化措辞。",
            ))
        self.active = selected


def corpus(kind):
    rng = random.Random(502)
    for i, n in enumerate([1, 2, 0, 9, 1, 0, 2, 4, 1]):
        if kind == "mixed":
            yield "".join(rng.choices("甲乙丙丁aB，！", k=70)) + "\n" + "aaab其实！" * n
        elif kind == "burst":
            yield ("说来也怪。说来很怪！" + "甲乙丙丁戊己庚辛壬癸。" * 2) * n + "哈哈哈" * (i + 1)
        elif kind == "masked":
            yield ("林舟在雾港见到林舟。雾港起风了！" * n
                   + "\n\n<!-- canonc-ignore-next: W502 -->\n\n" + "不要报告。" * 9)
        else:
            yield "。".join(chr(0x5000 + 30 * i + j) for j in range(30))


@pytest.mark.parametrize("kind", ["mixed", "burst", "masked", "none"])
@pytest.mark.parametrize("window", [1, 3, 6, 20])
@pytest.mark.parametrize("minimum,watch,low,high", [(4, 2, 3, 8), (1, 3, 3, 8), (2, 1, 3, 3), (3, 2, 8, 8)])
def test_equivalence(tmp_path, monkeypatch, kind, window, minimum, watch, low, high):
    # Lengths are fixed in production. Vary only the scanner bounds in this test.
    monkeypatch.setattr(text, "MIN_LEN", low)
    monkeypatch.setattr(text, "MAX_LEN", high)
    cfg = PhraseConfig(window, minimum, ("林舟", "说来很怪"), ("说来也怪", "其实", "aa", "雾港起风了"), watch,
                       ("甲乙丙", "甲乙丙丁戊己庚辛壬", "aa"))
    (tmp_path / "bible.yaml").write_text("characters: {a: {name: 林舟}}\nlocations: {x: 雾港}", encoding="utf-8")
    for i, body in enumerate(corpus(kind)):
        (tmp_path / f"{i}.md").write_text(body, encoding="utf-8")
    for recent in (None, 2):
        expected = compile_book(tmp_path, registry=Registry(Brute(cfg, low, high)), recent=recent)
        actual = compile_book(tmp_path, registry=Registry(text.Catchphrases(cfg)), recent=recent)
        assert actual.diagnostics == expected.diagnostics
        if kind == "none":
            assert not actual.diagnostics


def feed(rule, ctx, i, body):
    p = Paragraph(SourceSpan(f"{i}.md", 2, 1), body)
    rule.on_chapter_end(ctx, SimpleNamespace(paragraphs=[p]))


def test_eviction():
    rule = text.Catchphrases(PhraseConfig(window_chapters=2, min_count=2))
    ctx = SimpleNamespace(diagnostics=[])
    word = "甲乙丙丁戊己庚辛"
    for i, body in enumerate([word, word, "天", "地"]):
        feed(rule, ctx, i, body)
    assert len(rule.window) == 2 and not any(rule.window)
    assert not (rule.window_counts or rule.frequent or rule.expanded or rule.active or rule.streak)
    feed(rule, ctx, 4, word)
    assert rule.window_counts["甲乙丙"] == 1 and not rule.frequent
    feed(rule, ctx, 5, word)
    assert [d.related_spans[0].file for d in ctx.diagnostics] == ["0.md", "4.md"]


def test_unsorted_stream_and_expiry():
    cfg = PhraseConfig(window_chapters=3, min_count=2, ignore_phrases=("天甲",))
    actual, expected = text.Catchphrases(cfg), Brute(cfg)
    a, b = SimpleNamespace(diagnostics=[]), SimpleNamespace(diagnostics=[])
    # The masked 甲 remains the raw predecessor of 乙. Its equal-count
    # 8-gram in chapter zero suppresses the burst until that chapter expires.
    for i, body in enumerate(["甲乙丙丁戊己庚辛。" * 2, "天甲乙丙丁戊己庚辛壬。春夏秋冬。" * 2, "雨", "雪"]):
        feed(actual, a, i, body)
        feed(expected, b, i, body)
        assert a.diagnostics == b.diagnostics
        if i == 2:
            assert all("乙丙丁戊己庚辛壬" not in d.message for d in a.diagnostics)
    assert a.diagnostics[-1].message == "「乙丙丁戊己庚辛壬」在窗口中出现 2 次"


def test_hash_seeds(tmp_path):
    for i, body in enumerate(corpus("burst")):
        (tmp_path / f"{i}.md").write_text(body + "天地玄黄。天地方圆。" * 5, encoding="utf-8")
    outputs = []
    for seed in ("0", "42"):
        result = subprocess.run([sys.executable, "-m", "canonc", "check", str(tmp_path),
                                 "--text-only", "--ignore", "W501", "--format", "json"],
                                capture_output=True, env={**os.environ, "PYTHONHASHSEED": seed}, check=True)
        assert len(json.loads(result.stdout)["diagnostics"]) >= 3
        outputs.append(result.stdout)
    assert outputs[0] == outputs[1]


@pytest.mark.parametrize("value", [0, -1, False, 1.5])
@pytest.mark.parametrize("field", ["window_chapters", "min_count", "watch_min_count"])
def test_invalid_config(field, value):
    with pytest.raises(ValueError, match=field):
        text.Catchphrases(PhraseConfig(**{field: value}))
    if field == "window_chapters":
        with pytest.raises(ValueError, match=field):
            text.Repetition(RepetitionConfig(window_chapters=value))
