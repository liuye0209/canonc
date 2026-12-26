import os
import sys
import unicodedata
from functools import lru_cache
from pathlib import Path
from typing import TextIO

from ..models.diagnostic import Diagnostic, InputError
from ..parser.yaml_loader import read


def width(text: str) -> int:
    return sum(2 if unicodedata.east_asian_width(c) in ("W", "F") else 1
               for c in text if not unicodedata.combining(c))


def render(diagnostics: list[Diagnostic], *, show_source: bool = True, stream: TextIO | None = None) -> str:
    color = (sys.stdout if stream is None else stream).isatty() and "NO_COLOR" not in os.environ
    lines: list[str] = []

    @lru_cache(maxsize=4)
    def source_lines(file: str) -> list[str]:
        try:
            return read(Path(file)).split("\n")
        except InputError:
            return []

    for d in diagnostics:
        label = f"{d.severity}[{d.code}]"
        if color:
            ansi = 31 if d.severity == "error" else 33
            label = f"\033[1;{ansi}m{label}\033[0m"
        lines.extend([f"{label} {d.message}", f" --> {d.span}"])
        content = source_lines(d.span.file) if show_source else []
        if 1 <= d.span.line <= len(content):
            source = content[d.span.line - 1]
            gutter = str(d.span.line)
            pad = width(source[:d.span.col - 1].expandtabs(4))
            lines.extend([f"{gutter} | {source.expandtabs(4)}", f"{' ' * len(gutter)} | {' ' * pad}^"])
        lines.extend(f"  = 关联位置 {span}" for span in d.related_spans)
        if d.hint:
            lines.append(f"  = 建议 {d.hint}")
        lines.append("")
    errors = sum(d.severity == "error" for d in diagnostics)
    lines.append(f"{errors} 个错误，{len(diagnostics) - errors} 个警告")
    return "\n".join(lines)
