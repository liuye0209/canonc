import io
import json
import re
import shutil
import sys
from pathlib import Path

import pytest

from canonc.cli import main

DEMO = str(Path(__file__).resolve().parents[1] / "examples" / "demo-novel")


def test_init(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    folder = tmp_path / "novel"
    assert main(["init", str(folder)]) == 0
    assert main(["check", str(folder)]) == 0
    path = folder / "chapters/01.md"
    path.write_text("保留原文", encoding="utf-8")
    assert main(["init", str(folder)]) == 2
    assert path.read_text(encoding="utf-8") == "保留原文"
    assert "拒绝覆盖" in capsys.readouterr().err


def test_redirect_after_read(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    with io.TextIOWrapper(io.BytesIO(b"ab"), encoding="utf-8") as stream:
        assert stream.read(1) == "a"
        with monkeypatch.context() as patch:
            patch.setattr(sys, "stdout", stream)
            assert main(["init", str(tmp_path)]) == 0


def test_demo_json(capsys: pytest.CaptureFixture[str]) -> None:
    args = ["check", DEMO, "--format", "json"]
    assert main(args) == 1
    output = capsys.readouterr().out
    assert main(args) == 1
    assert capsys.readouterr().out == output
    data = json.loads(output)["diagnostics"]
    assert {row["code"] for row in data} == {
        "E101", "E102", "W103", "E201", "W401", "E402", "W501", "W502",
    }
    assert all(set(row) == {"code", "severity", "message", "span", "related_spans", "hint"}
               and row["hint"] for row in data)
    assert sum(row["severity"] == "error" for row in data) == 4


def test_strict(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    path = tmp_path / "1.md"
    path.write_text("自然而然。" * 4, encoding="utf-8")
    args = ["check", str(path), "--text-only", "--format", "json"]
    for flags, code, severity in [([], 0, "warning"), (["--strict"], 1, "error")]:
        assert main(args + flags) == code
        result, = json.loads(capsys.readouterr().out)["diagnostics"]
        assert (result["code"], result["severity"]) == ("W502", severity)


@pytest.mark.parametrize(("name", "source", "line"), [
    ("canonc.yaml", "clue_timeout: -1", 1),
    ("bible.yaml", "items:\n  ring:\n    owner: unknown", 3),
    ("1.md", "---\nevents:\n - type: move\n   actor: ghost\n---", 4),
    ("1.md", "---\ntime: 3", 1),
])
def test_input_error(tmp_path: Path, capsys: pytest.CaptureFixture[str],
                     name: str, source: str, line: int) -> None:
    (tmp_path / "bible.yaml").write_text("{}", encoding="utf-8")
    (tmp_path / name).write_text(source, encoding="utf-8")
    assert main(["check", str(tmp_path), "--format", "json"]) == 2
    d, = json.loads(capsys.readouterr().out)["diagnostics"]
    assert d["span"]["line"] == line and d["span"]["file"].endswith(name)
    assert main(["trace", str(tmp_path), "--entity", "seal"]) == 2
    output = capsys.readouterr()
    assert not output.out and f"{name}:{line}:" in output.err


@pytest.mark.parametrize(("entity", "fragment"), [
    ("shen", "alive → dead"), ("seal", "林舟 (lin) 使用 青铜印 (seal)"), ("blue_wax", "埋设"),
])
def test_trace(capsys: pytest.CaptureFixture[str], entity: str, fragment: str) -> None:
    assert main(["trace", DEMO, "--entity", entity]) == 0
    output = capsys.readouterr()
    assert fragment in output.out and not output.err


def test_trace_missing_and_idle(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["trace", DEMO, "--entity", "missing"]) == 2
    output = capsys.readouterr()
    assert not output.out and "找不到指定实体" in output.err and "missing" in output.err
    assert main(["trace", DEMO, "--entity", "port"]) == 0
    output = capsys.readouterr()
    assert "port" in output.out and not output.err


@pytest.mark.parametrize(("tty", "disable"), [(True, False), (True, True), (False, False)])
def test_color(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str],
               tty: bool, disable: bool) -> None:
    monkeypatch.setattr(sys.stdout, "isatty", lambda: tty)
    if disable:
        monkeypatch.setenv("NO_COLOR", "")
    else:
        monkeypatch.delenv("NO_COLOR", raising=False)
    assert main(["check", DEMO]) == 1
    output = capsys.readouterr().out
    assert ("\x1b[" in output) == (tty and not disable)
    assert "02.md:10:12" in output and "actor: shen" in output and "建议" in output


def test_w103_strict(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    (tmp_path / "bible.yaml").write_text("characters: {shen: {name: 沈砚, status: dead}}", encoding="utf-8")
    (tmp_path / "1.md").write_text("他想起了沈砚。", encoding="utf-8")
    for flags, code, severity in [([], 0, "warning"), (["--strict"], 1, "error")]:
        assert main(["check", str(tmp_path), "--format", "json", *flags]) == code
        d, = json.loads(capsys.readouterr().out)["diagnostics"]
        assert (d["code"], d["severity"]) == ("W103", severity)
        assert "沈砚 (shen)" in d["message"]


@pytest.mark.parametrize("value", ["-1", "1.5", "true", '"20"', "null"])
def test_bad_anchor(tmp_path: Path, capsys: pytest.CaptureFixture[str], value: str) -> None:
    (tmp_path / "bible.yaml").write_text("{}", encoding="utf-8")
    (tmp_path / "1.md").write_text(f"---\ntimeline: flashback\nanchor_day: {value}\n---", encoding="utf-8")
    assert main(["check", str(tmp_path)]) == 2
    assert "1.md:3:13" in capsys.readouterr().out


def test_demo_fields(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["check", DEMO, "--format", "json"]) == 1
    rows = json.loads(capsys.readouterr().out)["diagnostics"]
    assert {d["code"]: (d["span"]["line"], d["span"]["col"]) for d in rows
            if d["severity"] == "error"} == {
        "E101": (10, 12), "E102": (7, 9), "E201": (3, 7), "E402": (6, 11),
    }
    dead, = [d for d in rows if d["code"] == "E101"]
    assert "沈砚 (shen)" in dead["message"]


def test_random_hash_seed_json() -> None:
    import os
    import subprocess

    env = os.environ.copy()
    env.pop("PYTHONPATH", None)
    outputs = []
    for seed in ("1", "42", "random", "random"):
        result = subprocess.run(
            [sys.executable, "-m", "canonc", "check", DEMO, "--format", "json"],
            env={**env, "PYTHONHASHSEED": seed},
            capture_output=True,
        )
        assert result.returncode == 1 and not result.stderr
        outputs.append(result.stdout)
    assert len(set(outputs)) == 1


def test_check_order_and_repetition(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    book = tmp_path / "book"
    shutil.copytree(DEMO, book)
    for path in (book / "chapters").glob("*.md"):
        path.rename(path.with_name(f"{int(path.stem) if path.stem != '05' else 10}.md"))
    args = ["check", str(book)]
    assert main(args + ["--format", "json"]) == 1
    rows = json.loads(capsys.readouterr().out)["diagnostics"]
    keys = [(int(Path(d["span"]["file"]).stem), d["span"]["line"], d["span"]["col"],
             d["code"], d["message"]) for d in rows]
    assert keys == sorted(keys)
    assert keys[0][:4] == (1, 6, 11, "W401")
    repeated, = [d for d in rows if d["code"] == "W501"]
    source = book / "chapters/1.md"
    assert repeated["related_spans"] == [{"file": str(source), "line": 13, "col": 1}]
    assert "沈砚站在雁关的长街尽头，听见风" in repeated["message"]
    assert main(args) == 1
    output = capsys.readouterr().out
    assert f"= 关联位置 {source}:13:1" in output.split("warning[W501]")[1].split("\n\n")[0]
    assert re.findall(r"^(?:error|warning)\[(\w+)\] (.*)\n --> (.*)$", output, re.M) == [
        (code, message, f"{book / 'chapters' / f'{number}.md'}:{line}:{col}")
        for number, line, col, code, message in keys
    ]


def test_text_only_directory(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    paragraph = "小船沿着夜色中的河流驶入一片深不见底的芦苇荡。"
    for name in ("10.md", "2.txt", "1.rst"):
        (tmp_path / name).write_text(paragraph + "\n\n自然而然。" * 2, encoding="utf-8")
    args = ["check", str(tmp_path), "--format", "json"]
    assert main(args) == 2
    error, = json.loads(capsys.readouterr().out)["diagnostics"]
    assert error["span"]["file"] == str(tmp_path / "bible.yaml")
    args.append("--text-only")
    assert main(args) == 0
    output = capsys.readouterr().out
    assert main(args) == 0
    assert capsys.readouterr().out == output
    rows = json.loads(output)["diagnostics"]
    assert [(d["code"], Path(d["span"]["file"]).name) for d in rows] == [
        ("W501", "10.md"), ("W502", "10.md"),
    ]
    assert rows[0]["related_spans"][0]["file"] == str(tmp_path / "2.txt")


@pytest.mark.parametrize("suffix", [".md", ".txt"])
def test_text_only_file(tmp_path: Path, capsys: pytest.CaptureFixture[str], suffix: str) -> None:
    path = tmp_path / ("chapter" + suffix)
    path.write_text("---\nauthor: 自然而然。\nevents: [{type: move, actor: ghost}]\n---\n"
                    + "自然而然。" * 4, encoding="utf-8")
    assert main(["check", str(path), "--text-only", "--format", "json"]) == 0
    d, = json.loads(capsys.readouterr().out)["diagnostics"]
    assert d["code"] == "W502" and "4 次" in d["message"]
    assert d["span"]["line"] == 5


def test_text_only_prefers_chapters(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    (tmp_path / "chapters").mkdir()
    (tmp_path / "bible.yaml").write_text("characters: {a: {name: 沈砚, status: dead}}", encoding="utf-8")
    (tmp_path / "1.md").write_text("自然而然。" * 4, encoding="utf-8")
    (tmp_path / "chapters/2.txt").write_text("沈砚。", encoding="utf-8")
    assert main(["check", str(tmp_path), "--text-only", "--format", "json"]) == 0
    assert json.loads(capsys.readouterr().out)["diagnostics"] == []
