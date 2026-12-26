import re
from pathlib import Path

from ..models.chapter import ChapterIR, Paragraph
from ..models.diagnostic import InputError
from ..models.events import (
    Event, MoveEvent, PlantClueEvent, ResolveClueEvent, StatusChangeEvent,
    TouchClueEvent, TransferItemEvent, UseItemEvent,
)
from ..models.span import SourceSpan
from ..models.world import WorldState
from .bible_parser import reference, status
from .yaml_loader import Mapping, Sequence, load_yaml, mapping, read

IGNORE = re.compile(r"\s*<!--\s*canonc-ignore-next\s*:\s*([a-z0-9,\s]+?)\s*-->\s*", re.I)

FIELDS = {
    "move": ("actor", "from", "to", "travel"),
    "status_change": ("actor", "status"),
    "transfer_item": ("item", "from", "to"),
    "use_item": ("item", "actor"),
    "plant_clue": ("clue",),
    "touch_clue": ("clue",),
    "resolve_clue": ("clue",),
}


def parse_event(row: Mapping, world: WorldState) -> Event:
    kind = row.string("type")
    if kind not in FIELDS:
        raise InputError(row.at("type"), f"未知事件 {kind}")
    row.only("type", *FIELDS[kind])
    pos = row.span
    if kind.endswith("_clue"):
        clue = row.string("clue")
        if kind == "plant_clue":
            return PlantClueEvent(pos, clue, fields=row.values_at)
        if kind == "touch_clue":
            return TouchClueEvent(pos, clue, fields=row.values_at)
        return ResolveClueEvent(pos, clue, fields=row.values_at)
    actor = reference(row, "from" if kind == "transfer_item" else "actor", world.characters, "人物")
    if kind == "move":
        travel = row.get("travel", False)
        if type(travel) is not bool:
            raise InputError(row.at("travel"), "travel 必须为布尔值")
        origin = reference(row, "from", world.locations, "地点") if "from" in row else None
        return MoveEvent(pos, actor, reference(row, "to", world.locations, "地点"), origin, travel, fields=row.values_at)
    if kind == "status_change":
        return StatusChangeEvent(pos, actor, status(row), fields=row.values_at)
    item = reference(row, "item", world.items, "物品")
    if kind == "transfer_item":
        return TransferItemEvent(pos, item, actor, reference(row, "to", world.characters, "人物"), fields=row.values_at)
    return UseItemEvent(pos, item, actor, fields=row.values_at)


def parse_chapter(path: Path, number: int, world: WorldState, *, text_only: bool = False) -> ChapterIR:
    lines = read(path).split("\n")
    file = str(path)
    first = SourceSpan(file, 1, 1)
    meta = Mapping(first)
    body = 0
    if lines[0].rstrip() == "---":
        for i in range(1, len(lines)):
            if lines[i].rstrip() == "---":
                if not text_only:
                    meta = load_yaml("\n".join(lines[1:i]), file, 1)
                body = i + 1
                break
        else:
            raise InputError(first, "缺少 Frontmatter 结束标记 ---")
    meta.only("title", "time", "day", "anchor_day", "timeline", "pov_thread", "events")
    if "day" in meta and "time" in meta:
        raise InputError(meta.at("day"), "day 和 time 只能声明一个")
    day = "day" if "day" in meta else "time"
    anchor = meta.integer("anchor_day", 0) if "anchor_day" in meta else None
    timeline = meta.string("timeline", "main")
    if timeline not in ("main", "flashback"):
        raise InputError(meta.at("timeline"), "timeline 仅支持 main 或 flashback")
    rows = meta.get("events", Sequence([]))
    if not isinstance(rows, Sequence):
        raise InputError(meta.at("events"), "events 必须是列表")
    events = [parse_event(mapping(row, pos), world) for row, pos in zip(rows, rows.spans)]
    paragraphs: list[Paragraph] = []
    pending: set[str] = set()
    start = body
    for i in range(body, len(lines) + 1):
        directive = IGNORE.fullmatch(lines[i]) if i < len(lines) else None
        if directive or i == len(lines) or not lines[i].strip():
            if start < i:
                paragraphs.append(Paragraph(SourceSpan(file, start + 1, 1),
                                            "\n".join(lines[start:i]), frozenset(pending)))
                pending.clear()
            if directive:
                pending.update(code.strip().upper() for code in directive[1].split(","))
            start = i + 1
    return ChapterIR(
        number, meta.at(day) if day in meta else first, meta.string("title", path.stem),
        meta.integer(day, 0) if day in meta else None,
        "main" if timeline == "main" else "flashback",
        meta.string("pov_thread", "main"), paragraphs, events,
        anchor if timeline == "flashback" else None,
    )
