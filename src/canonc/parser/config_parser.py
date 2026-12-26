import math
from dataclasses import replace
from pathlib import Path

from ..models.config import DEFAULT_WINDOW_CHAPTERS, Config, PhraseConfig, RepetitionConfig
from ..models.diagnostic import InputError
from .yaml_loader import Mapping, Sequence, load_yaml, read


def positive(row: Mapping, field: str, default: int) -> int:
    key = field.rsplit(".", 1)[-1]
    value = row.get(key, default)
    if type(value) is not int or value < 1:
        raise InputError(row.at(key), f"{field} 必须为正整数 (>= 1)")
    return value


def threshold(row: Mapping, field: str, default: float) -> float:
    key = field.rsplit(".", 1)[-1]
    value = row.get(key, default)
    message = f"{field} 必须为有限数值 (0.0 < value <= 1.0)"
    try:
        if type(value) not in (int, float) or not math.isfinite(value):
            raise InputError(row.at(key), message)
    except OverflowError as exc:
        raise InputError(row.at(key), message) from exc
    number = float(value)
    if not 0.0 < number <= 1.0:
        raise InputError(row.at(key), message)
    return number


def words(row: Mapping, key: str) -> tuple[str, ...]:
    values = row.get(key, Sequence([]))
    if not isinstance(values, Sequence):
        raise InputError(row.at(key), f"{key} 必须为字符串列表")
    for value, span in zip(values, values.spans):
        if not isinstance(value, str) or not value.strip():
            raise InputError(span, f"{key} 必须包含非空字符串")
    return tuple(dict.fromkeys(values))


def apply_duplicate_fields(config: RepetitionConfig, row: Mapping, prefix: str) -> RepetitionConfig:
    if "window_chapters" in row:
        size = None if row["window_chapters"] is None else positive(
            row, f"{prefix}.window_chapters", DEFAULT_WINDOW_CHAPTERS)
        config = replace(config, window_chapters=size)
    if "threshold" in row:
        value = threshold(row, f"{prefix}.threshold", config.jaccard_threshold)
        config = replace(config, jaccard_threshold=value, containment_threshold=value)
    return config


def parse_config(path: Path) -> Config:
    if not path.exists():
        return Config()
    root = load_yaml(read(path), str(path))
    root.only("clue_timeout", "repetition", "phrase_burst", "near_duplicate")
    r = root.child("repetition")
    r.only("min_chars", "ngram_size", "window_chapters", "jaccard_threshold",
           "containment_threshold", "min_overlap_chars")
    legacy = positive(r, "repetition.window_chapters", DEFAULT_WINDOW_CHAPTERS - 1) + 1
    near = root.child("near_duplicate")
    near.only("window_chapters", "threshold")
    p = root.child("phrase_burst")
    p.only("window_chapters", "min_count", "ignore_phrases", "watch_phrases", "watch_min_count")
    return Config(
        clue_timeout=positive(root, "clue_timeout", Config.clue_timeout),
        repetition=apply_duplicate_fields(RepetitionConfig(
            min_chars=positive(r, "repetition.min_chars", RepetitionConfig.min_chars),
            ngram_size=positive(r, "repetition.ngram_size", RepetitionConfig.ngram_size),
            window_chapters=legacy,
            jaccard_threshold=threshold(r, "repetition.jaccard_threshold", RepetitionConfig.jaccard_threshold),
            containment_threshold=threshold(r, "repetition.containment_threshold", RepetitionConfig.containment_threshold),
            min_overlap_chars=positive(r, "repetition.min_overlap_chars", RepetitionConfig.min_overlap_chars),
        ), near, "near_duplicate"),
        phrase_burst=PhraseConfig(
            window_chapters=positive(p, "phrase_burst.window_chapters", PhraseConfig.window_chapters),
            min_count=positive(p, "phrase_burst.min_count", PhraseConfig.min_count),
            ignore_phrases=words(p, "ignore_phrases"),
            watch_phrases=words(p, "watch_phrases"),
            watch_min_count=positive(p, "phrase_burst.watch_min_count", PhraseConfig.watch_min_count),
        ),
    )


class RuleConfigError(InputError):
    """Rule option errors are reported on stderr even for JSON checks."""


def apply_rules(config: Config, rules: Mapping, base: RepetitionConfig) -> Config:
    rules.only("w401", "w501", "w502", "near_duplicate")
    clues = rules.child("w401")
    clues.only("stale_chapters")
    repeat = rules.child("w501")
    repeat.only("min_chars", "threshold", "window_chapters")
    near = rules.child("near_duplicate")
    near.only("window_chapters", "threshold")
    burst = rules.child("w502")
    burst.only("window", "max_count", "extra_phrases", "ignore_phrases")

    timeout = config.clue_timeout
    if "stale_chapters" in clues:
        timeout = positive(clues, "rules.w401.stale_chapters", timeout)

    r = apply_duplicate_fields(config.repetition, repeat, "rules.w501")
    r = apply_duplicate_fields(r, near, "rules.near_duplicate")
    if "min_chars" in repeat:
        minimum = positive(repeat, "rules.w501.min_chars", r.min_chars)
        r = replace(r, min_chars=minimum, min_overlap_chars=min(minimum, base.min_overlap_chars),
                    ngram_size=min(minimum, base.ngram_size))

    p = config.phrase_burst
    if "window" in burst:
        p = replace(p, window_chapters=positive(burst, "rules.w502.window", p.window_chapters))
    if "max_count" in burst:
        limit = positive(burst, "rules.w502.max_count", p.min_count) + 1
        p = replace(p, min_count=limit, watch_min_count=limit)
    if "ignore_phrases" in burst:
        p = replace(p, ignore_phrases=words(burst, "ignore_phrases"))
    if "extra_phrases" in burst:
        p = replace(p, extra_phrases=words(burst, "extra_phrases"))
    return Config(timeout, r, p)


def rule_config(config: Config, bible: Mapping | None, path: Path | None) -> Config:
    base = config.repetition
    try:
        if bible is not None and "rules" in bible:
            config = apply_rules(config, bible.child("rules"), base)
        if path is not None:
            root = load_yaml(read(path), str(path))
            if "rules" in root:
                root.only("rules")
                root = root.child("rules")
            config = apply_rules(config, root, base)
        return config
    except InputError as exc:
        raise RuleConfigError(exc.diagnostic.span, str(exc)) from exc
