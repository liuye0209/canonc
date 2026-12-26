from collections.abc import Iterable
from copy import deepcopy
from dataclasses import dataclass, replace

from ..models.chapter import ChapterIR
from ..models.events import (
    Event, MoveEvent, PlantClueEvent, ResolveClueEvent, StatusChangeEvent,
    TouchClueEvent, TransferItemEvent, UseItemEvent,
)
from ..models.span import SourceSpan
from ..models.world import Clue, WorldState
from ..rules.base import Context, Registry


@dataclass(frozen=True)
class Transition:
    entities: tuple[str, ...]
    span: SourceSpan
    description: str
    flashback: bool = False


def initial_trace(world: WorldState) -> list[Transition]:
    rows = [Transition((key,), c.status_span, f"{world.person(key)} 初始 {c.status} @ {world.place(c.location)}")
            for key, c in world.characters.items()]
    rows.extend(Transition((key, item.owner), item.span, f"{world.item(key)} 初始持有人 {world.person(item.owner)}")
                for key, item in world.items.items() if item.owner in world.characters)
    return rows


def apply(ctx: Context, chapter: ChapterIR, event: Event) -> Transition | None:
    world = ctx.world
    ids: tuple[str, ...]
    if isinstance(event, MoveEvent):
        c = world.characters.get(event.actor)
        if c is None or event.destination not in world.locations:
            return None
        if event.origin is not None and event.origin not in world.locations:
            return None
        ids = (event.actor,)
        text = f"{world.person(event.actor)} 位置 {world.place(c.location)} → {world.place(event.destination)}"
        c.location, c.location_span = event.destination, event.at("to")
        c.initial_unanchored = False
        if chapter.time is not None:
            c.day = chapter.time
    elif isinstance(event, StatusChangeEvent):
        c = world.characters.get(event.actor)
        if c is None:
            return None
        ids = (event.actor,)
        text = f"{world.person(event.actor)} 状态 {c.status} → {event.status}"
        c.status, c.status_span = event.status, event.at("status")
    elif isinstance(event, TransferItemEvent):
        item = world.items.get(event.item)
        if item is None or item.owner not in world.characters:
            return None
        if event.actor not in world.characters or event.recipient not in world.characters:
            return None
        old = item.owner
        new = event.recipient
        ids = (event.item, old, event.actor, new)
        text = f"{world.person(event.actor)} 转交 {world.item(event.item)}，持有人 {world.person(old)} → {world.person(new)}"
        world.items[event.item] = replace(item, owner=new, span=event.at("to"))
    elif isinstance(event, UseItemEvent):
        if event.item not in world.items or event.actor not in world.characters:
            return None
        ids = (event.item, event.actor)
        text = f"{world.person(event.actor)} 使用 {world.item(event.item)}"
    elif isinstance(event, (PlantClueEvent, TouchClueEvent, ResolveClueEvent)):
        ids = (event.clue,)
        clue = world.clues.get(event.clue)
        if isinstance(event, PlantClueEvent):
            if clue is not None:
                return None
            world.clues[event.clue] = Clue(ctx.main_count, event.at("clue"), planted_span=event.at("clue"))
            text = f"{event.clue} 埋设"
        elif clue is None or clue.closed:
            return None
        elif isinstance(event, TouchClueEvent):
            clue.last, clue.span = ctx.main_count, event.at("clue")
            text = f"{event.clue} 推进"
        else:
            clue.closed, clue.span = True, event.at("clue")
            text = f"{event.clue} 回收"
    else:
        return None
    return Transition(ids, event.span, text, chapter.timeline == "flashback")


def replay(initial: WorldState, chapters: Iterable[ChapterIR], registry: Registry,
           timeout: int) -> tuple[Context, list[Transition]]:
    main = Context(deepcopy(initial), [], timeout)
    trace = initial_trace(initial)
    history: list[ChapterIR] = []
    for chapter in chapters:
        if chapter.timeline == "flashback":
            ctx = Context(deepcopy(initial), main.diagnostics, timeout)
            if chapter.anchor_day is not None:
                # Replay committed events only, without hooks, duplicate diagnostics or trace.
                crossed: set[str] = set()
                for count, previous in enumerate(history, 1):
                    if previous.time is None:
                        if previous.pov_thread in crossed:
                            continue
                    elif previous.time > chapter.anchor_day:
                        crossed.add(previous.pov_thread)
                        continue
                    ctx.main_count = count
                    for event in previous.events:
                        apply(ctx, previous, event)
        else:
            main.main_count += 1
            ctx = main
        for rule in registry.rules:
            rule.on_chapter_start(ctx, chapter)
        if chapter.time is not None:
            ctx.world.anchors[chapter.pov_thread] = (chapter.time, chapter.span)
        # Even a chapter with no committed events can mark the anchor boundary.
        if ctx is main:
            history.append(replace(chapter, paragraphs=[], events=[]))
        for event in chapter.events:
            ctx.block_sync = False
            for rule in registry.rules:
                rule.on_event(ctx, chapter, event)
            if ctx.block_sync:
                continue
            transition = apply(ctx, chapter, event)
            if transition is not None:
                trace.append(transition)
                if ctx is main:
                    history[-1].events.append(event)
        for rule in registry.rules:
            rule.on_chapter_end(ctx, chapter)
    for rule in registry.rules:
        rule.on_book_end(main)
    return main, trace
