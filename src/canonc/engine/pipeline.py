import os
import re
from dataclasses import dataclass, replace
from pathlib import Path

from ..models.diagnostic import Diagnostic, InputError
from ..models.span import SourceSpan
from ..models.world import WorldState
from ..parser.bible_parser import load_project
from ..parser.config_parser import parse_config
from ..parser.chapter_parser import parse_chapter
from ..rules.base import Registry
from ..rules.state import Continuity
from ..rules.text import Catchphrases, DeadNames, Repetition
from .reducer import Transition, replay


BUILTIN_CODES = frozenset(code for rule in (Continuity, DeadNames, Repetition, Catchphrases)
                          for code in rule.codes)


@dataclass
class Result:
    world: WorldState
    diagnostics: list[Diagnostic]
    trace: list[Transition]


def natural_order(name: str) -> tuple[tuple[str, ...], str]:
    parts = re.split(r"([0-9]+)", name)
    return tuple(part.zfill(20) if part.isascii() and part.isdigit() else part for part in parts), name


def chapter_order(path: Path) -> tuple[tuple[tuple[str, ...], str], ...]:
    return tuple(natural_order(part) for part in path.parts)


class PathError(InputError):
    """The terminal reporter must never open this path for a source preview."""


def checked_path(root: Path, path: Path) -> Path:
    span = SourceSpan(str(path), 1, 1)
    try:
        base, target = root.resolve(), path.resolve(strict=path.is_symlink())
    except (RuntimeError, OSError) as exc:
        raise PathError(span, "无法解析路径，请检查符号链接循环") from exc
    if not target.is_relative_to(base):
        raise PathError(span, "符号链接指向项目根目录之外")
    return target


def chapter_paths(root: Path, folder: Path, suffixes: tuple[str, ...]) -> list[Path]:
    recursive = "chapters" in Path(os.path.abspath(folder)).parts
    paths: list[Path] = []
    active: set[Path] = set()

    def visit(directory: Path, resolved: Path) -> None:
        if resolved in active:
            raise PathError(SourceSpan(str(directory), 1, 1), "章节目录符号链接成环")
        active.add(resolved)
        for entry in directory.iterdir():
            if entry.name.startswith(".") or (not recursive and entry.suffix not in suffixes):
                continue
            target = checked_path(root, entry)
            if entry.is_dir():
                if recursive:
                    visit(entry, target)
            elif entry.suffix in suffixes and entry.is_file():
                paths.append(entry)
        active.remove(resolved)

    visit(folder, checked_path(root, folder))
    return sorted(paths, key=chapter_order)


def project_root(path: Path) -> Path:
    folder = path.parent if path.is_file() else path
    # Normalize ".." without following links before checked_path validates them.
    absolute = Path(os.path.abspath(folder))
    for parent in (absolute, *absolute.parents):
        if parent.name == "chapters":
            if (absolute / "bible.yaml").is_file():
                checked_path(parent.parent, folder)
                return absolute
            return parent.parent
    return absolute


def compile_book(path: Path, *, strict: bool = False, registry: Registry | None = None,
                 text_only: bool = False, require_bible: bool = False,
                 config_path: Path | None = None, ignore: frozenset[str] = frozenset(),
                 recent: int | None = None) -> Result:
    suffixes = (".md", ".txt") if text_only else (".md",)
    root = path if text_only and path.is_dir() else project_root(path)
    checked_path(root, path)
    bible = root / "bible.yaml"
    if not text_only:
        checked_path(root, bible)
        if require_bible and not bible.is_file():
            raise InputError(SourceSpan(str(bible), 1, 1), "缺少 bible.yaml，仅检查正文请使用 --text-only")
    default = root / "canonc.yaml"
    checked_path(root, default)
    if path.is_file() and path.suffix in suffixes:
        paths = [path]
    elif path.is_dir():
        folder = path
        if "chapters" not in Path(os.path.abspath(path)).parts or (path / "bible.yaml").is_file():
            child = path / "chapters"
            checked_path(root, child)
            if child.is_dir():
                folder = child
        paths = chapter_paths(root, folder, suffixes)
    else:
        message = "需要目录或 .md/.txt 文件" if text_only else "需要小说目录或 .md 文件"
        raise InputError(SourceSpan(str(path), 1, 1), message)
    config = parse_config(default)
    initial, config = load_project(None if text_only else bible, config, config_path)
    if not paths:
        message = "找不到 .md 或 .txt 章节" if text_only else "找不到 Markdown 章节"
        raise InputError(SourceSpan(str(path), 1, 1), message)
    chapters = (parse_chapter(p, i, initial, text_only=text_only) for i, p in enumerate(paths, 1))
    text_rules = (Repetition(config.repetition), Catchphrases(config.phrase_burst))
    if text_only:
        rules = Registry(*text_rules)
    elif registry is None:
        rules = Registry(Continuity(), DeadNames(), *text_rules)
    else:
        rules = registry
    ctx, trace = replay(initial, chapters, rules, config.clue_timeout)
    excluded = {str(p) for p in paths[:-recent]} if recent else set()
    diagnostics = [replace(d, severity="error") if strict and d.severity == "warning" else d
                   for d in ctx.diagnostics if d.code not in ignore
                   and (d.code == "E000" or d.span.file not in excluded)]
    order = {file: chapter_order(Path(file)) for file in {d.span.file for d in diagnostics}}
    diagnostics.sort(key=lambda d: (order[d.span.file], d.span.line, d.span.col,
                                    d.code, d.message))
    return Result(ctx.world, diagnostics, trace)
