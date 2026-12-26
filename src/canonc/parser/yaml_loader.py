from pathlib import Path
from typing import Any

import yaml
from yaml.error import Mark
from yaml.nodes import MappingNode, SequenceNode, Node

from ..models.diagnostic import InputError
from ..models.span import SourceSpan


class Mapping(dict[str, Any]):
    def __init__(self, span: SourceSpan) -> None:
        super().__init__()
        self.span = span
        self.__line__ = span.line
        self.keys_at: dict[str, SourceSpan] = {}
        self.values_at: dict[str, SourceSpan] = {}

    def __missing__(self, key: str) -> int:
        if key == "__line__":
            return self.__line__
        raise KeyError(key)

    def at(self, key: str) -> SourceSpan:
        return self.values_at.get(key, self.span)

    def only(self, *allowed: str) -> None:
        for key in self:
            if key not in allowed:
                raise InputError(self.keys_at[key], f"未知字段 {key}")

    def string(self, key: str, default: str | None = None) -> str:
        value = self.get(key, default)
        if not isinstance(value, str) or not value.strip():
            raise InputError(self.at(key), f"{key} 必须是非空字符串")
        return value

    def integer(self, key: str, default: int) -> int:
        value = self.get(key, default)
        if type(value) is not int or value < 0:
            raise InputError(self.at(key), f"{key} 必须是非负整数")
        return value

    def child(self, key: str) -> "Mapping":
        return mapping(self.get(key, Mapping(self.span)), self.at(key))


class Sequence(list[Any]):
    def __init__(self, spans: list[SourceSpan]) -> None:
        super().__init__()
        self.spans = spans


def mapping(value: object, span: SourceSpan) -> Mapping:
    if not isinstance(value, Mapping):
        raise InputError(span, "需要 YAML 映射")
    return value


class Loader(yaml.SafeLoader):
    def __init__(self, text: str, file: str, offset: int) -> None:
        super().__init__(text)
        self.file = file
        self.offset = offset

    def locate(self, mark: Mark) -> SourceSpan:
        return SourceSpan(self.file, mark.line + 1 + self.offset, mark.column + 1)

    def compose_node(self, parent: Node | None, index: object) -> Node:
        if self.check_event(yaml.AliasEvent):
            raise InputError(self.locate(self.peek_event().start_mark), "不支持 YAML 别名")
        return super().compose_node(parent, index)

    def construct_object(self, node: Node, deep: bool = False) -> Any:
        try:
            return super().construct_object(node, deep)
        except (ValueError, OverflowError, TypeError, KeyError, IndexError) as exc:
            raise InputError(self.locate(node.start_mark), "无效 YAML 值") from exc

    def build_map(self, node: MappingNode) -> Mapping:
        if not isinstance(node, MappingNode):
            raise InputError(self.locate(node.start_mark), "映射类型错误")
        obj = Mapping(self.locate(node.start_mark))
        for key, value in node.value:
            k = self.construct_object(key)
            pos = self.locate(key.start_mark)
            if not isinstance(k, str) or not k.strip() or k == "__line__" or k in obj:
                raise InputError(pos, "字段名必须为唯一非空字符串，__line__ 为保留名")
            obj.keys_at[k] = pos
            obj.values_at[k] = self.locate(value.start_mark)
            obj[k] = self.construct_object(value)
        return obj

    def build_list(self, node: SequenceNode) -> Sequence:
        if not isinstance(node, SequenceNode):
            raise InputError(self.locate(node.start_mark), "列表类型错误")
        result = Sequence([self.locate(n.start_mark) for n in node.value])
        result.extend(self.construct_object(n) for n in node.value)
        return result


Loader.add_constructor("tag:yaml.org,2002:map", Loader.build_map)
Loader.add_constructor("tag:yaml.org,2002:seq", Loader.build_list)


def load_yaml(text: str, file: str, offset: int = 0) -> Mapping:
    start = SourceSpan(file, offset + 1, 1)
    try:
        loader = Loader(text, file, offset)
        try:
            node = loader.get_single_node()
            if node is None:
                return Mapping(start)
            return mapping(loader.construct_document(node), loader.locate(node.start_mark))
        finally:
            loader.dispose()
    except (yaml.YAMLError, RecursionError) as exc:
        mark = getattr(exc, "problem_mark", None)
        span = loader.locate(mark) if mark else start
        raise InputError(span, getattr(exc, "problem", None) or "无法解析 YAML") from exc


def read(path: Path) -> str:
    try:
        # Universal newlines normalize CRLF and CR before source positions are computed.
        with path.open(encoding="utf-8-sig", newline=None) as stream:
            return stream.read()
    except (OSError, UnicodeError) as exc:
        raise InputError(SourceSpan(str(path), 1, 1), "无法读取 UTF-8 文件") from exc
