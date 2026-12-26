from ..models.chapter import ChapterIR
from ..models.diagnostic import Diagnostic
from ..models.events import (
    Event, MoveEvent, PlantClueEvent, ResolveClueEvent, StatusChangeEvent, TouchClueEvent,
    TransferItemEvent, UseItemEvent,
)
from .base import BaseRule, Context


class Continuity(BaseRule):
    codes = ("E101", "E102", "E201", "E301", "W401", "E402")

    def on_chapter_start(self, ctx: Context, chapter: ChapterIR) -> None:
        prev = ctx.world.anchors.get(chapter.pov_thread)
        if prev and chapter.time is not None and chapter.time < prev[0]:
            ctx.diagnostics.append(Diagnostic(
                "E201", "error", f"{chapter.pov_thread} 时间从第 {prev[0]} 天倒退到第 {chapter.time} 天",
                chapter.span, (prev[1],), "修正时间或标记 timeline: flashback。",
            ))

    def on_event(self, ctx: Context, chapter: ChapterIR, event: Event) -> None:
        world = ctx.world
        emit = ctx.diagnostics.append
        if isinstance(event, (MoveEvent, StatusChangeEvent, TransferItemEvent, UseItemEvent)):
            participants = {"actor": event.actor}
            if isinstance(event, TransferItemEvent):
                participants = {"from": event.actor}
                if event.recipient != event.actor:
                    participants["to"] = event.recipient
            dead = False
            for field, key in participants.items():
                person = world.characters[key]
                if person.status == "dead":
                    dead = True
                    emit(Diagnostic("E101", "error", f"{world.person(key)} 已死亡，无法行动或复活",
                                    event.at(field), (person.status_span,), "核对死亡事件或改为倒叙。"))
            if dead:
                ctx.block_sync = True
                return
            person = world.characters[event.actor]
            if isinstance(event, MoveEvent) and person.location is not None:
                mismatch = event.origin is not None and event.origin != person.location
                elapsed = (person.initial_unanchored or (person.day is not None
                           and chapter.time is not None and chapter.time > person.day))
                if mismatch or (person.location != event.destination and not event.travel and not elapsed):
                    emit(Diagnostic(
                        "E102", "error", f"{world.person(event.actor)} 位置不连续，前次位于 {world.place(person.location)}，本次前往 {world.place(event.destination)}",
                        event.at("to"), (person.location_span,), "核对出发地，补足时间跨度或用 travel: true 标明旅程。",
                    ))
            if isinstance(event, (TransferItemEvent, UseItemEvent)):
                item = world.items[event.item]
                if item.owner != event.actor:
                    emit(Diagnostic("E301", "error", f"{world.item(event.item)} 属于 {world.person(item.owner)}，{world.person(event.actor)} 无权使用或转交",
                                    event.at("item"), (item.span,), "补录 transfer_item 或更正持有者。"))
        elif isinstance(event, (PlantClueEvent, TouchClueEvent, ResolveClueEvent)):
            clue = world.clues.get(event.clue)
            if isinstance(event, PlantClueEvent):
                if clue is not None:
                    ctx.block_sync = True
                    previous = clue.span if clue.closed else clue.planted_span or clue.span
                    emit(Diagnostic("E402", "error", f"伏笔 {event.clue} 已埋设，不能重复埋设",
                                    event.at("clue"), (previous,), "推进已有伏笔或使用新的 ID。"))
            elif not clue or clue.closed:
                ctx.block_sync = True
                emit(Diagnostic("E402", "error", f"伏笔 {event.clue} 已关闭或不存在",
                                event.at("clue"), (clue.span,) if clue else (), "仅可推进或回收已埋设且未关闭的伏笔。"))

    def on_book_end(self, ctx: Context) -> None:
        for key, clue in ctx.world.clues.items():
            age = ctx.main_count - clue.last
            if not clue.closed and age > ctx.clue_timeout:
                ctx.diagnostics.append(Diagnostic(
                    "W401", "warning", f"伏笔 {key} 已有 {age} 章未推进", clue.span,
                    hint="用 touch_clue 推进或 resolve_clue 回收。",
                ))
