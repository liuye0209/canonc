from pathlib import Path
from collections.abc import Mapping as ReadOnlyMapping
from typing import Literal

from ..models.diagnostic import InputError
from ..models.world import Character, Item, WorldState
from ..models.config import Config
from .config_parser import parse_config, rule_config
from .yaml_loader import Mapping, load_yaml, read


def status(row: Mapping, default: str | None = None) -> Literal["alive", "dead"]:
    value = row.string("status", default)
    if value == "alive":
        return "alive"
    if value == "dead":
        return "dead"
    raise InputError(row.at("status"), "status 仅支持 alive 或 dead")


def reference(row: Mapping, key: str, table: ReadOnlyMapping[str, object], kind: str) -> str:
    value = row.string(key)
    if value not in table:
        raise InputError(row.at(key), f"未定义{kind} {value}")
    return value


def parse_bible(path: Path) -> WorldState:
    return load_project(path, Config())[0]


def load_project(path: Path | None, config: Config, external: Path | None = None) -> tuple[WorldState, Config]:
    world = WorldState()
    if path is None or not path.exists():
        return world, rule_config(config, None, external)
    root = load_yaml(read(path), str(path))
    root.only("characters", "locations", "items", "clues", "rules")
    seen: dict[str, tuple[str, int]] = {}
    for kind in root:
        if kind == "rules":
            continue
        entities = root.child(kind)
        for key, span in entities.keys_at.items():
            if key in seen:
                other, line = seen[key]
                raise InputError(span, f"ID {key} 重复：{other} 第 {line} 行与 {kind} 第 {span.line} 行")
            seen[key] = (kind, span.line)
    config = rule_config(config, root, external)
    locations = root.child("locations")
    for key in locations:
        world.locations[key] = locations.string(key)
    clues = root.child("clues")
    for key in clues:
        clues.string(key)
        world.declared_clues.add(key)
    chars = root.child("characters")
    for key in chars:
        row = chars.child(key)
        row.only("name", "status", "location", "time")
        location = reference(row, "location", world.locations, "地点") if "location" in row else None
        world.characters[key] = Character(
            row.string("name", key), status(row, "alive"), location,
            row.at("status"), row.at("location"),
            row.integer("time", 0) if "time" in row else None,
            initial_unanchored=location is not None and "time" not in row,
        )
    items = root.child("items")
    for key in items:
        row = items.child(key)
        row.only("owner", "name")
        world.items[key] = Item(reference(row, "owner", world.characters, "人物"),
                                row.at("owner"), row.string("name", key))
    return world, config


def clue_limit(path: Path) -> int:
    return parse_config(path).clue_timeout
