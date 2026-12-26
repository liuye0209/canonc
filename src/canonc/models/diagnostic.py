from dataclasses import dataclass
from typing import Literal

from .span import SourceSpan


@dataclass(frozen=True, slots=True)
class Diagnostic:
    code: str
    severity: Literal["error", "warning"]
    message: str
    span: SourceSpan
    related_spans: tuple[SourceSpan, ...] = ()
    hint: str = ""


class InputError(Exception):
    def __init__(self, span: SourceSpan, message: str, *, hint: str = "检查输入路径、YAML 语法和字段。") -> None:
        super().__init__(message)
        self.diagnostic = Diagnostic("E000", "error", message, span, hint=hint)
