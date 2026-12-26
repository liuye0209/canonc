import json
import os
import subprocess
import sys
import tomllib
from pathlib import Path

import pytest

from canonc import __version__
from canonc.cli import main
from canonc.engine.pipeline import BUILTIN_CODES, compile_book
from canonc.models.config import Config
from canonc.parser.config_parser import rule_config
from canonc.parser.yaml_loader import load_yaml

ROOT = Path(__file__).resolve().parents[1]
DEMO = ROOT / "examples/demo-novel"


def test_metadata():
    project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]
    assert project["version"] == __version__ == "0.1.5"
    assert project["dependencies"] == ["PyYAML>=6"]
    assert f"v{__version__}" in (ROOT / "README.md").read_text(encoding="utf-8")


@pytest.mark.parametrize("target", ["bible.yaml", "chapters/01.md"])
def test_init_conflict_and_force(tmp_path, capsys, target):
    other = tmp_path / ("bible.yaml" if target.startswith("chapters") else "chapters/01.md")
    existing = tmp_path / target
    existing.parent.mkdir(exist_ok=True)
    existing.write_text("保留", encoding="utf-8")
    args = ["init", str(tmp_path)]
    assert main(args) == 2
    output = capsys.readouterr()
    assert not output.out and str(existing) in output.err and "--force" in output.err
    assert existing.read_text(encoding="utf-8") == "保留" and not other.exists()
    assert main(args + ["--force"]) == 0
    assert "# rules:" in (tmp_path / "bible.yaml").read_text(encoding="utf-8")
    world = compile_book(tmp_path).world
    assert world.items["seal"].owner in world.characters and world.locations
    assert main(["check", str(tmp_path), "--strict"]) == 0
    assert "0 个错误，0 个警告" in capsys.readouterr().out


def test_trace_no_match(capsys):
    assert main(["trace", str(DEMO), "--entity", "zzzzz"]) == 2
    out = capsys.readouterr()
    assert not out.out and "bible.yaml:1:1" in out.err
    assert "实体 ID" in out.err and "你是否" not in out.err and "输入路径" not in out.err


@pytest.mark.parametrize("text_only", [True, False])
@pytest.mark.parametrize("strict", [True, False])
@pytest.mark.parametrize("as_json", [True, False])
def test_ignore_matrix(capsys, text_only, strict, as_json):
    args = ["check", str(DEMO), "--ignore", "w502,W401", "--ignore", "w103"]
    if text_only:
        args += ["--text-only"]
    if strict:
        args += ["--strict"]
    if as_json:
        args += ["--format", "json"]
    assert main(args) == int(strict or not text_only)
    output = capsys.readouterr()
    assert not output.err
    if as_json:
        codes = {row["code"] for row in json.loads(output.out)["diagnostics"]}
        assert codes == ({"W501"} if text_only else BUILTIN_CODES - {"W502", "W401", "W103", "E301"})
    else:
        errors = (0 if text_only else 4) + int(strict)
        assert output.out.endswith(f"{errors} 个错误，{int(not strict)} 个警告\n")
    assert main(args + ["--ignore", "W501,E101,E102,E201,E301,E402"]) == 0
    output = capsys.readouterr()
    if as_json:
        assert json.loads(output.out)["diagnostics"] == []
    else:
        assert output.out == "0 个错误，0 个警告\n"


@pytest.mark.parametrize("code", ["W999", "W502,"])
def test_bad_ignore(capsys, code):
    assert main(["check", str(DEMO), "--ignore", code, "--format", "json"]) == 2
    output = capsys.readouterr()
    assert not output.out and "未知规则码" in output.err


@pytest.mark.parametrize("source", [
    "w999: {}", "w501: {threshol: 0.1}", "w502: {window: 0}", "w502: {max_count: false}",
    "w401: {stale_chapters: -1}", "w501: {min_chars: 2.5}", "w501: {threshold: 1.1}",
    "w501: {threshold: -0.1}", "w501: {threshold: 0}", "w501: {threshold: .nan}",
    "w502: {extra_phrases: 甲}", "w502: {ignore_phrases: [1]}", "w401: []",
    "rules: null", "rules: {}\nwrong: {}", "rules: [",
])
def test_bad_config(tmp_path, capsys, source):
    path = tmp_path / "rules.yaml"
    path.write_text(source, encoding="utf-8")
    assert main(["check", str(DEMO), "--text-only", "--config", str(path), "--format", "json"]) == 2
    output = capsys.readouterr()
    assert not output.out and json.loads(output.err)["diagnostics"][0]["span"]["file"] == str(path)


def test_bad_bible_rules(tmp_path, capsys):
    (tmp_path / "bible.yaml").write_text("rules: {w401: {stale_chapters: true}}", encoding="utf-8")
    assert main(["check", str(tmp_path)]) == 2
    output = capsys.readouterr()
    assert not output.out and "stale_chapters" in output.err


def test_merge_fields(tmp_path):
    bible = load_yaml("rules: {w501: {min_chars: 2}, w502: {window: 1, extra_phrases: [甲]}}", "b")
    path = tmp_path / "rules.yml"
    path.write_text("w501: {min_chars: 25, threshold: 1}\nw502: {extra_phrases: [乙, 乙]}", encoding="utf-8")
    config = rule_config(Config(), bible, path)
    assert config.repetition.min_chars == 25 and config.repetition.min_overlap_chars == 18
    assert config.repetition.jaccard_threshold == config.repetition.containment_threshold == 1.0
    assert config.phrase_burst.window_chapters == 1
    assert config.phrase_burst.extra_phrases == ("乙",)


def test_config_effects(tmp_path, capsys):
    (tmp_path / "bible.yaml").write_text(
        "rules:\n  w401: {stale_chapters: 1}\n  w501: {min_chars: 5, threshold: 1.0}\n"
        "  w502: {window: 2, max_count: 1, extra_phrases: [其实], ignore_phrases: [自然而然]}", encoding="utf-8")
    (tmp_path / "1.md").write_text("---\nevents: [{type: plant_clue, clue: x}]\n---\n"
                                   "其实，自然而然。\n\n城外，落雨，了。", encoding="utf-8")
    (tmp_path / "2.md").write_text("其实，自然而然。\n\n城外，落雨，了。", encoding="utf-8")
    (tmp_path / "3.md").write_text("天晴。", encoding="utf-8")
    rows = compile_book(tmp_path).diagnostics
    assert [d.code for d in rows] == ["W401", "W501", "W502", "W501"]
    assert "其实" in rows[2].message
    path = tmp_path / "rules.yaml"
    path.write_text("rules: {w401: {stale_chapters: 2}, w502: {window: 1}}", encoding="utf-8")
    args = ["check", str(tmp_path), "--config", str(path), "--strict", "--ignore", "W501"]
    assert main(args) == 0
    assert capsys.readouterr().out == "0 个错误，0 个警告\n"


def test_config_and_trace_hash_seeds(tmp_path):
    env = os.environ.copy()
    env.pop("PYTHONPATH", None)
    (tmp_path / "bible.yaml").write_text("locations: {seal: 印, seek: 寻, seem: 似, seed: 种}", encoding="utf-8")
    (tmp_path / "1.md").write_text("其实，忽然。" * 3, encoding="utf-8")
    config = tmp_path / "custom.yaml"
    config.write_text("w502: {extra_phrases: [其实, 忽然], max_count: 2}", encoding="utf-8")
    for command, code in [
        (["trace", str(tmp_path), "--entity", "seel"], 2),
        (["check", str(tmp_path), "--text-only", "--strict", "--format", "json",
          "--ignore", "w501", "--config", str(config)], 1),
    ]:
        outputs = set()
        for seed in ("7", "random", "random"):
            result = subprocess.run([sys.executable, "-m", "canonc", *command], capture_output=True,
                                    env={**env, "PYTHONHASHSEED": seed})
            assert result.returncode == code
            outputs.add((result.stdout, result.stderr))
        (out, err), = outputs
        if code == 2:
            assert not out and "你是否想查：seem、seek、seed" in err.decode()
        else:
            assert not err and len(json.loads(out)["diagnostics"]) == 2


@pytest.mark.parametrize(("threshold", "expected"), [(0.5, 1), (1.0, 0)])
def test_threshold(tmp_path, threshold, expected):
    (tmp_path / "1.md").write_text("城外落雨了甲。\n\n城外落雨了乙。", encoding="utf-8")
    config = tmp_path / "rules.yaml"
    config.write_text(f"w501: {{min_chars: 5, threshold: {threshold}}}", encoding="utf-8")
    result = compile_book(tmp_path, text_only=True, config_path=config)
    assert [d.code for d in result.diagnostics] == ["W501"] * expected


@pytest.mark.parametrize("count", [2, 3])
def test_max_count_and_exclusions(tmp_path, count):
    (tmp_path / "1.md").write_text("自然而然，其实，忽然。" * count, encoding="utf-8")
    config = tmp_path / "rules.yaml"
    config.write_text("w502: {max_count: 2, extra_phrases: [其实, 忽然], ignore_phrases: [忽然]}", encoding="utf-8")
    rows = compile_book(tmp_path, text_only=True, config_path=config).diagnostics
    assert [d.message for d in rows] == ([] if count == 2 else [
        "「自然而然」在窗口中出现 3 次", "「其实」在窗口中出现 3 次"])


@pytest.mark.parametrize("args", [
    [str(DEMO), "--ignore", "E000", "--format", "json"],
    [str(DEMO / "chapters"), "--text-only", "--ignore", "E000"],
    [str(DEMO / "chapters"), "--text-only", "--ignore", "w501, e000"],
])
def test_e000_cannot_be_ignored(capsys, args):
    assert "E000" not in BUILTIN_CODES
    assert main(["check", *args]) == 2
    output = capsys.readouterr()
    assert not output.out and "--ignore 不能忽略 E000" in output.err


def test_text_only_project_config(tmp_path, capsys):
    (tmp_path / "chapters").mkdir()
    (tmp_path / "chapters/1.md").write_text("其实。其实。", encoding="utf-8")
    (tmp_path / "bible.yaml").write_text("rules: {w502: {ignore_phrases: [其实]}}", encoding="utf-8")
    (tmp_path / "canonc.yaml").write_text("phrase_burst: {watch_phrases: [其实]}", encoding="utf-8-sig")
    args = ["check", str(tmp_path), "--text-only", "--strict"]
    assert main(args) == 1
    assert "error[W502]" in capsys.readouterr().out
    override = tmp_path / "override.yaml"
    override.write_text("w502: {ignore_phrases: [其实]}", encoding="utf-8-sig")
    assert main(args + ["--config", str(override)]) == 0
    assert capsys.readouterr().out == "0 个错误，0 个警告\n"


def test_init_utf8_lf(tmp_path, capsys):
    from canonc.cli import TEMPLATE

    assert main(["init", str(tmp_path)]) == 0
    for name, content in TEMPLATE.items():
        assert (tmp_path / name).read_bytes() == content.encode("utf-8")


@pytest.mark.parametrize(("command", "flags", "status", "position", "snippet"), [
    ("check", [], 2, "01.md:4:12", "actor: ghost"),
    ("check", ["--text-only", "--strict"], 1, "01.md:8:3", "他想自然而然。"),
    ("trace", ["--entity", "lin"], 2, "01.md:4:12", "actor: ghost"),
])
def test_bom_newlines(tmp_path, capsys, command, flags, status, position, snippet):
    bible = "characters:\n  lin: {name: 林舟}\n"
    chapter = ("---\nevents:\n  - type: move\n    actor: ghost\n    to: town\n---\n"
               "自然而然。自然而然。自然而然。\n他想自然而然。\n")
    for encoding, newline in [("utf-8", "\n"), ("utf-8-sig", "\r\n"), ("utf-8-sig", "\r")]:
        for name, source in [("bible.yaml", bible), ("01.md", chapter)]:
            (tmp_path / name).write_bytes(source.replace("\n", newline).encode(encoding))
        assert main([command, str(tmp_path), *flags]) == status
        output = capsys.readouterr()
        diagnostic = output.err if command == "trace" else output.out
        assert position in diagnostic and snippet in diagnostic and "^" in diagnostic
        assert "\r" not in output.out + output.err
        if newline == "\n":
            baseline = output
        else:
            assert output == baseline


@pytest.mark.parametrize(("args", "status", "fragment"), [
    (["check", str(DEMO), "--text-only"], 0, "个警告"),
    (["trace", str(DEMO), "--entity", "seel"], 2, "找不到指定实体"),
])
def test_utf8_console(args, status, fragment):
    env = os.environ.copy()
    env.pop("PYTHONPATH", None)
    env["PYTHONIOENCODING"] = "gbk"
    result = subprocess.run([sys.executable, "-m", "canonc", *args], capture_output=True,
                            env=env)
    assert result.returncode == status
    output = result.stdout + result.stderr
    assert fragment in output.decode("utf-8") and b"\r" not in output
