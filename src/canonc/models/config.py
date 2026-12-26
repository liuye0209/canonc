from dataclasses import dataclass

DEFAULT_WINDOW_CHAPTERS = 6  # Current chapter plus five preceding chapters.


@dataclass(frozen=True)
class RepetitionConfig:
    min_chars: int = 20
    ngram_size: int = 3
    window_chapters: int | None = DEFAULT_WINDOW_CHAPTERS
    jaccard_threshold: float = 0.45
    containment_threshold: float = 0.65
    min_overlap_chars: int = 18


@dataclass(frozen=True)
class PhraseConfig:
    window_chapters: int = 5
    min_count: int = 4
    ignore_phrases: tuple[str, ...] = ()
    watch_phrases: tuple[str, ...] = ()
    watch_min_count: int = 2
    extra_phrases: tuple[str, ...] = ()


@dataclass(frozen=True)
class Config:
    clue_timeout: int = 5
    repetition: RepetitionConfig = RepetitionConfig()
    phrase_burst: PhraseConfig = PhraseConfig()

    @property
    def near_duplicate(self) -> RepetitionConfig:
        return self.repetition
