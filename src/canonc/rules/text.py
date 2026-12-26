import math
import re
from bisect import bisect_left
from collections import Counter, defaultdict, deque
from dataclasses import dataclass
from difflib import SequenceMatcher
from operator import attrgetter

from ..models.chapter import ChapterIR, Paragraph
from ..models.config import PhraseConfig, RepetitionConfig
from ..models.diagnostic import Diagnostic
from ..models.span import SourceSpan
from .base import BaseRule, Context

CHINESE = re.compile(r"[一-鿿]+")


class DeadNames(BaseRule):
    codes = ("W103",)

    def on_chapter_start(self, ctx: Context, chapter: ChapterIR) -> None:
        if chapter.timeline == "flashback" and chapter.anchor_day is None:
            return
        for key, c in ctx.world.characters.items():
            if c.status != "dead":
                continue
            for p in chapter.paragraphs:
                if "W103" in p.ignored:
                    continue
                offset = p.text.find(c.name)
                if offset >= 0:
                    ctx.diagnostics.append(Diagnostic(
                        "W103", "warning", f"正文再次提到已故的{ctx.world.person(key)}", p.at(offset),
                        (c.status_span,), "核对人物指代，回忆章节可标记 flashback。",
                    ))
                    break


@dataclass(slots=True)
class Entry:
    serial: int
    chapter: int
    span: SourceSpan
    text: str
    excerpt: str
    best: tuple[float, float, int] | None = None


def consider(current: Entry, earlier: list[Entry], scores: tuple[float, float],
             config: RepetitionConfig) -> None:
    # Equal scores prefer the latest eligible paragraph. Equal sets can have
    # different character order, so a failed overlap must try older entries.
    end = bisect_left(earlier, current.serial, key=attrgetter("serial"))
    for i in range(end - 1, -1, -1):
        old = earlier[i]
        if config.window_chapters is not None and current.chapter - old.chapter >= config.window_chapters:
            break
        score = (*scores, old.serial)
        if current.best is not None and score <= current.best:
            break
        minimum = config.min_overlap_chars
        if min(len(current.text), len(old.text)) < minimum:
            continue
        if minimum and current.text != old.text:
            blocks = SequenceMatcher(None, current.text, old.text, autojunk=False).get_matching_blocks()
            if sum(block.size for block in blocks) < minimum:
                continue
        current.best = score
        break


def join(groups: dict[frozenset[str], list[Entry]], config: RepetitionConfig, start: int) -> None:
    df: Counter[str] = Counter()
    for grams in groups:
        df.update(grams)
    ids = {g: i for i, g in enumerate(sorted(df, key=lambda g: (df[g], g)))}
    signatures = [(tuple(sorted(map(ids.__getitem__, grams))), rows) for grams, rows in groups.items()]
    del df, ids
    if config.window_chapters is None:
        groups.clear()
    signatures.sort(key=lambda pair: len(pair[0]))
    j, c = config.jaccard_threshold, config.containment_threshold
    effective = min(2 * j / (1 + j), c)
    index: dict[int, list[int]] = defaultdict(list)
    sets: list[set[int]] = []
    for k, (features, rows) in enumerate(signatures):
        for row in rows:
            if row.serial >= start:
                consider(row, rows, (1.0, 1.0), config)
        current = set(features)
        if effective <= 0:
            candidates = range(k)
        else:
            candidates = {i for g in features for i in index.get(g, ())}
        for i in candidates:
            other = signatures[i][1]
            if max(rows[-1].serial, other[-1].serial) < start:
                continue
            shared = len(current & sets[i])
            # The original inverted index also requires a shared gram at zero.
            if not shared:
                continue
            jac = shared / (len(current) + len(sets[i]) - shared)
            containment = shared / len(sets[i])
            if jac < j and containment < c:
                continue
            for left, right in ((rows, other), (other, rows)):
                for row in left:
                    if row.serial >= start:
                        consider(row, right, (jac, containment), config)
        sets.append(current)
        if effective > 0:
            # Every future set is at least this large. An intersection of L
            # cannot fit in the suffix of L-1 features alone.
            size = len(features)
            lower = max(1, math.ceil(effective * size - 1e-9))
            prefix = max(1, min(size, size - lower + 1))
            for g in features[:prefix]:
                index[g].append(k)


def require_positive(field: str, value: int) -> None:
    if type(value) is not int or value < 1:
        raise ValueError(f"{field} 必须为正整数 (>= 1)")


class Repetition(BaseRule):
    codes = ("W501",)

    def __init__(self, config: RepetitionConfig = RepetitionConfig()) -> None:
        self.config = config
        if config.window_chapters is not None:
            require_positive("window_chapters", config.window_chapters)
        self.entries: list[Entry] = []
        self.groups: dict[frozenset[str], list[Entry]] = defaultdict(list)
        self.start = 0
        self.vocabulary: dict[str, str] = {}
        self.mask: re.Pattern[str] | None = None

    def on_chapter_start(self, ctx: Context, chapter: ChapterIR) -> None:
        names = {c.name for c in ctx.world.characters.values()} | set(ctx.world.locations.values())
        if names and self.mask is None:
            ordered = sorted(names, key=lambda s: (-len(s), s))
            self.mask = re.compile("|".join(map(re.escape, ordered)))
        for p in chapter.paragraphs:
            if "W501" in p.ignored:
                continue
            masked = self.mask.sub("某", p.text) if self.mask else p.text
            text = re.sub(r"\W+", "", masked)
            n = self.config.ngram_size
            if len(text) < max(self.config.min_chars, n):
                continue
            grams = frozenset(text[i:i + n] for i in range(len(text) - n + 1))
            if self.config.window_chapters is None:
                grams = frozenset(self.vocabulary.setdefault(g, g) for g in grams)
            excerpt = " ".join(p.text.split())
            row = Entry(len(self.entries), chapter.number, p.span, text,
                        excerpt if len(excerpt) <= 40 else excerpt[:40] + "…")
            self.entries.append(row)
            self.groups[grams].append(row)
        window = self.config.window_chapters
        if window and chapter.number % window == 0:
            self.flush(ctx, chapter.number)

    def on_book_end(self, ctx: Context) -> None:
        self.vocabulary.clear()
        self.flush(ctx, None)

    def flush(self, ctx: Context, last: int | None) -> None:
        if self.start < len(self.entries):
            join(self.groups, self.config, self.start)
        for row in self.entries[self.start:]:
            if row.best:
                old = self.entries[row.best[2]]
                ctx.diagnostics.append(Diagnostic(
                    "W501", "warning", f"段落近重复「{row.excerpt}」", row.span, related_spans=(old.span,),
                    hint="对照前文，删去重复叙述或补充新信息。",
                ))
        # Bounded windows need only the last K-1 chapters as context for
        # the next batch. Unbounded comparisons use one book-wide DF order.
        if last is None:
            self.entries.clear()
            self.groups.clear()
        else:
            cutoff = last + 2 - self.config.window_chapters
            self.entries = [row for row in self.entries if row.chapter >= cutoff]
            for i, row in enumerate(self.entries):
                row.serial = i
                row.best = None
            for key in list(self.groups):
                rows = [row for row in self.groups[key] if row.chapter >= cutoff]
                if rows:
                    self.groups[key] = rows
                else:
                    del self.groups[key]
        self.start = len(self.entries)


MIN_LEN, MAX_LEN = 3, 8
# The run end prevents a deferred extension from crossing a masked phrase.
Position = tuple[Paragraph, int, int]
ChapterHits = dict[str, list[Position]]


def phrases(paragraphs: list[Paragraph], config: PhraseConfig, literals: tuple[str, ...]) -> ChapterHits:
    hits: ChapterHits = defaultdict(list)
    for p in paragraphs:
        if "W502" in p.ignored:
            continue
        text = p.text
        for word in config.ignore_phrases:
            text = text.replace(word, " " * len(word))
        for word in literals:
            offset = text.find(word)
            while offset >= 0:
                hits[word].append((p, offset, offset + len(word)))
                offset = text.find(word, offset + 1)
        for run in CHINESE.finditer(text):
            end = run.end()
            for i in range(run.start(), end - MIN_LEN + 1):
                hits[text[i:i + MIN_LEN]].append((p, i, end))
    return hits


class Catchphrases(BaseRule):
    codes = ("W502",)

    def __init__(self, config: PhraseConfig = PhraseConfig()) -> None:
        for field in ("window_chapters", "min_count", "watch_min_count"):
            require_positive(field, getattr(config, field))
        self.config = config
        self.watch = set(config.watch_phrases)
        self.explicit = self.watch.union(config.extra_phrases)
        self.literals = tuple(w for w in sorted(self.explicit)
                              if not (MIN_LEN <= len(w) <= MAX_LEN and CHINESE.fullmatch(w)))
        self.extension_limits = {
            w[:MIN_LEN]: min(config.watch_min_count, config.min_count)
            for w in self.watch if MIN_LEN < len(w) <= MAX_LEN and CHINESE.fullmatch(w)
        }
        self.window: deque[ChapterHits] = deque()
        self.window_counts: dict[str, int] = {}
        self.frequent: set[str] = set()
        self.active: set[str] = set()
        self.expanded: set[str] = set()
        self.streak: dict[str, tuple[str, int]] = {}

    def limit(self, word: str) -> int:
        return self.config.watch_min_count if word in self.watch else self.config.min_count

    def expire(self) -> None:
        counts = self.window_counts
        for word, positions in self.window.popleft().items():
            count = counts[word] - len(positions)
            if count:
                counts[word] = count
                if count < self.limit(word):
                    self.frequent.discard(word)
            else:
                del counts[word]
                self.frequent.discard(word)
                self.expanded.discard(word)
                self.streak.pop(word, None)

    def extend(self, hits: ChapterHits, prefix: str) -> None:
        # Every extension belongs to exactly one prefix. Reuse its positions
        # and update the rolling count just once per distinct word per chapter.
        longer: ChapterHits = defaultdict(list)
        for pos in hits[prefix]:
            p, i, end = pos
            for stop in range(i + MIN_LEN + 1, min(end, i + MAX_LEN) + 1):
                longer[p.text[i:stop]].append(pos)
        hits.update(longer)
        for word, positions in longer.items():
            self.add(word, positions)

    def add(self, word: str, positions: list[Position]) -> int:
        count = self.window_counts.get(word, 0) + len(positions)
        self.window_counts[word] = count
        if count >= self.limit(word):
            self.frequent.add(word)
        if len(word) == 8:
            # Expiry removes a prefix of the stream, so the trailing run
            # covers the window iff its length reaches the remaining count.
            prior, length = self.streak.get(word, ("", 0))
            last = prior[:1]
            for p, i, _ in positions:
                char = p.text[i - 1] if i else ""
                length = length + 1 if char and char == last else 1
                last = char
            self.streak[word] = (p.text[i - 1:i + 7] if i else ""), length
        return count

    def merge_phrases(self) -> set[str]:
        kept: set[str] = set()
        groups: dict[tuple[int, str], list[str]] = defaultdict(list)
        for word in sorted(self.frequent, key=lambda w: (-len(w), w)):
            count = self.window_counts[word]
            if any(word in other for other in groups[count, word[:3]]):
                continue
            for i in range(len(word) - 2):
                groups[count, word[i:i + 3]].append(word)
            if len(word) == 8:
                prior, length = self.streak[word]
                if (prior and length >= count and prior != word and prior in self.frequent
                        and self.window_counts[prior] == count):
                    continue
            kept.add(word)
        return kept

    def on_chapter_end(self, ctx: Context, chapter: ChapterIR) -> None:
        if len(self.window) == self.config.window_chapters:
            self.expire()
        hits = phrases(chapter.paragraphs, self.config, self.literals)
        counts = self.window_counts
        for word in list(hits):
            count = self.add(word, hits[word])
            if len(word) != MIN_LEN or MIN_LEN == MAX_LEN:
                continue
            # A watched extension can qualify sooner than its prefix.
            # Backfill only once, then keep counting until the prefix expires.
            if word not in self.expanded:
                if count < self.extension_limits.get(word, self.config.min_count):
                    continue
                self.expanded.add(word)
                if count > len(hits[word]):
                    for old in self.window:
                        if word in old:
                            self.extend(old, word)
            self.extend(hits, word)
        self.window.append(hits)
        # Expiry alone can reveal a formerly subsumed phrase. Active words
        # still suppress their substrings, so apply cooldown after merging.
        selected = self.merge_phrases() | (self.explicit & self.frequent)
        for word in sorted(selected - self.active, key=lambda s: (-len(s), s)):
            p, offset, _ = next(h[word][-1] for h in reversed(self.window) if word in h)
            first, start, _ = next(h[word][0] for h in self.window if word in h)
            ctx.diagnostics.append(Diagnostic(
                "W502", "warning", f"「{word}」在窗口中出现 {counts[word]} 次",
                p.at(offset), (first.at(start),), "精简口癖或变化措辞。",
            ))
        self.active = selected
