import argparse
import sys
from difflib import get_close_matches
from pathlib import Path

from . import __version__
from .engine.pipeline import BUILTIN_CODES, PathError, compile_book, project_root
from .parser.config_parser import RuleConfigError
from .models.diagnostic import InputError
from .models.span import SourceSpan
from .reporters import json_reporter, terminal

TEMPLATE = {
    "bible.yaml": """locations:
  town: 青城
characters:
  lin: {name: 林舟, location: town}
items:
  seal: {name: 青铜印, owner: lin}

# 取消注释即可调整规则。max_count 是窗口内允许的最多次数。
# rules:
#   w401: {stale_chapters: 5}
#   w501: {min_chars: 20, threshold: 0.6}
#   w502: {window: 5, max_count: 3, extra_phrases: [其实], ignore_phrases: []}
""",
    "chapters/01.md": """---
title: 城门
time: 1
events:
  - {type: use_item, actor: lin, item: seal}
---
林舟赶在城门落锁前抵达青城。他取出青铜印，在通关文书上轻轻一按。
""",
}


def initialize(root: Path, *, force: bool = False) -> None:
    for name in TEMPLATE:
        path = root / name
        if (path.parent.is_symlink() or path.is_symlink()
                or (path.exists() and not (force and path.is_file()))):
            raise InputError(SourceSpan(str(path), 1, 1), "模板路径已存在或为符号链接，拒绝覆盖",
                             hint="确认可覆盖普通文件后使用 --force。")
    (root / "chapters").mkdir(parents=True, exist_ok=True)
    for name, content in TEMPLATE.items():
        with (root / name).open("w" if force else "x", encoding="utf-8", newline="\n") as stream:
            stream.write(content)


def positive_count(value: str) -> int:
    if not value.isdecimal() or int(value) < 1:
        raise argparse.ArgumentTypeError("必须为正整数")
    return int(value)


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(encoding="utf-8", errors="replace", newline="\n")
            except (OSError, ValueError):
                pass

    parser = argparse.ArgumentParser(prog="canonc", description="小说连续性编译器")
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    commands = parser.add_subparsers(dest="command", required=True)
    check = commands.add_parser("check", help="检查小说")
    check.add_argument("path", type=Path)
    check.add_argument("--format", choices=("terminal", "json"), default="terminal")
    check.add_argument("--recent", type=positive_count, metavar="N", help="仅报告最后 N 章的诊断")
    check.add_argument("--strict", action="store_true", help="将警告提升为错误")
    check.add_argument("--ignore", action="append", default=[], metavar="CODES",
                       help="忽略指定规则码，可用逗号分隔或重复传入")
    check.add_argument("--config", type=Path, help="覆盖项目规则的 YAML 文件")
    check.add_argument("--text-only", action="store_true", help="仅检查 .md 或 .txt 正文的重复段落和高频短语")
    trace = commands.add_parser("trace", help="查看实体轨迹")
    trace.add_argument("path", type=Path)
    trace.add_argument("--entity", required=True)
    init = commands.add_parser("init", help="创建小说模板")
    init.add_argument("path", type=Path)
    init.add_argument("--force", action="store_true", help="覆盖已有模板文件")
    args = parser.parse_args(argv)
    reporter = json_reporter if getattr(args, "format", None) == "json" else terminal
    error_stream = sys.stderr if args.command != "check" else sys.stdout
    try:
        if args.command == "init":
            initialize(args.path, force=args.force)
            print(f"已创建 {args.path}")
            return 0
        if args.command == "trace":
            result = compile_book(args.path, require_bible=True)
            rows = [row for row in result.trace if args.entity in row.entities]
            world = result.world
            if not rows:
                ids = sorted(world.characters.keys() | world.items.keys() | world.locations.keys()
                             | world.clues.keys() | world.declared_clues)
                if args.entity not in ids:
                    bible = project_root(args.path) / "bible.yaml"
                    span = SourceSpan(str(bible), 1, 1)
                    hint = "请核对 bible.yaml 中已定义的实体 ID。"
                    matches = get_close_matches(args.entity, ids, n=3)
                    if matches:
                        hint += "你是否想查：" + "、".join(matches)
                    raise InputError(span, f"找不到指定实体 {args.entity}", hint=hint)
                print(f"{args.entity} 暂无事件轨迹")
            for row in rows:
                tag = "[倒叙] " if row.flashback else ""
                print(f"{row.span}  {tag}{row.description}")
            return 0
        ignore = frozenset(code.strip().upper() for group in args.ignore for code in group.split(","))
        if "E000" in ignore:
            print("--ignore 不能忽略 E000（输入、配置或系统错误）", file=sys.stderr)
            return 2
        unknown = sorted(ignore - BUILTIN_CODES)
        if unknown:
            print("未知规则码：" + "、".join(code or "（空）" for code in unknown), file=sys.stderr)
            return 2
        result = compile_book(args.path, config_path=args.config, ignore=ignore,
                              strict=args.strict, text_only=args.text_only, recent=args.recent,
                              require_bible=not args.text_only)
        print(reporter.render(result.diagnostics))
        return int(any(d.severity == "error" for d in result.diagnostics))
    except InputError as exc:
        if args.command == "init":
            print(f"{exc.diagnostic.span} {exc}。{exc.diagnostic.hint}", file=sys.stderr)
            return 2
        if isinstance(exc, RuleConfigError):
            error_stream = sys.stderr
        error = exc
    except OSError as exc:
        error = InputError(SourceSpan(str(exc.filename or args.path), 1, 1), "文件访问失败")
    if reporter is terminal:
        output = terminal.render([error.diagnostic], stream=error_stream,
                                 show_source=not isinstance(error, PathError))
    else:
        output = json_reporter.render([error.diagnostic])
    print(output, file=error_stream)
    return 2
