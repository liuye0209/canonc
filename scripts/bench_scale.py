"""Generate a reproducible book and measure local check including terminal rendering."""
import argparse
import cProfile
import gc
import pstats
import random
import sys
import tempfile
import time
import tracemalloc
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from canonc.engine.pipeline import compile_book
from canonc.models.config import DEFAULT_WINDOW_CHAPTERS
from canonc.reporters.terminal import render
from canonc.rules.text import Catchphrases


def generate(root: Path, chapters: int, size: int) -> None:
    rng = random.Random(501502)
    pick = rng.choice
    (root / "bible.yaml").write_text(
        "locations: {port: 雾港}\ncharacters: {lin: {name: 林舟, location: port}}\n"
        "items: {seal: {name: 铜印, owner: lin}}\n", encoding="utf-8")
    folder = root / "chapters"
    folder.mkdir()
    previous = ""
    for day in range(1, chapters + 1):
        header = (f"---\ntitle: 雾港手记第{day}章\ntime: {day}\n"
                  "events: [{type: use_item, actor: lin, item: seal}]\n---\n")
        parts = ["林舟收起铜印，把当天的见闻一笔一画地记进了随身的册子。"]
        if day % 8 == 0:
            parts.append("说来也怪，" * 4 + "雨停了。")
        if day % 5 == 0:
            parts.append("翌日，" + previous[3:])
        remaining = size - sum(map(len, parts))
        first = True
        while remaining > 0:
            sentences = []
            for _ in range(4):
                place = pick("东西南北青白石云松柳竹沙平江玉金红碧海河") + pick("桥巷街岛湾渡山镇村岭寺庄楼坡坝港城亭湖滩")
                name = pick("张王李赵何陈许吴沈方苏周谢陆林") + pick("青明远平江玉云清月昭兰竹海宁川") + pick("舟风雪山河华天安禾阳书君秋雨松")
                action = pick(("赶到", "走过", "离开", "绕过", "回到", "路过", "奔向"))
                sight = pick(("望见", "瞧见", "看见", "发现", "认出"))
                scene = pick(("船夫在卸货", "渔火渐次亮起", "几只白鹭掠过水面", "驿卒牵着马", "细雨打湿了石阶", "有人撑着油纸伞"))
                sentences.append(f"{name}{action}{place}，{sight}{scene}。")
            paragraph = "".join(sentences)[:remaining]
            if first:
                first = False
                previous = paragraph
            parts.append(paragraph)
            remaining -= len(paragraph)
        (folder / f"{day}.md").write_text(header + "\n\n".join(parts) + "\n", encoding="utf-8")


def measure(root: Path, label: str, *, profile: bool = False, **options) -> None:
    gc.collect()
    if profile:
        profiler = cProfile.Profile()
        profiler.enable()
    else:
        tracemalloc.start()
    start = time.perf_counter()
    result = compile_book(root, require_bible=not options.get("text_only"), **options)
    render(result.diagnostics)
    elapsed = time.perf_counter() - start
    if profile:
        profiler.disable()
        stats = pstats.Stats(profiler)
        code = Catchphrases.on_chapter_end.__code__
        seconds = stats.stats[code.co_filename, code.co_firstlineno, code.co_name][3]
        print(f"{label}: {elapsed:.3f} s, W502 {seconds:.3f} s ({seconds / elapsed:.1%}), "
              f"{len(result.diagnostics)} diagnostics", flush=True)
        stats.sort_stats("cumulative").print_stats(r"text\.py:", 16)
        return
    peak = tracemalloc.get_traced_memory()[1]
    tracemalloc.stop()
    print(f"{label}: {elapsed:.3f} s, {peak / 2**20:.2f} MiB, {len(result.diagnostics)} diagnostics", flush=True)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--chapters", type=int, default=500)
    parser.add_argument("--chars-per-chapter", type=int, default=2000)
    parser.add_argument("--recent", type=int)
    parser.add_argument("--profile", action="store_true", help="use cProfile instead of tracemalloc")
    parser.add_argument("--full-book", action="store_true", help="set near_duplicate.window_chapters to null")
    args = parser.parse_args()
    if any(n is not None and n < 1 for n in (args.chapters, args.chars_per_chapter, args.recent)):
        parser.error("all sizes must be positive")
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        generate(root, args.chapters, args.chars_per_chapter)
        if args.full_book:
            (root / "canonc.yaml").write_text("near_duplicate: {window_chapters: null}", encoding="utf-8")
        print("window_chapters:", "null (full book)" if args.full_book else f"{DEFAULT_WINDOW_CHAPTERS} (default)")
        measure(root, "check", profile=args.profile)
        measure(root, "check --text-only", profile=args.profile, text_only=True)
        if args.recent:
            measure(root, f"check --recent {args.recent}", profile=args.profile, recent=args.recent)


if __name__ == "__main__":
    main()
