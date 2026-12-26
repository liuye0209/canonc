# canonc v0.1.5 · 小说连续性编译器

*Prose is probabilistic. Continuity should be deterministic.*

本地检查 Markdown 小说。事件由作者声明，程序不联网，也不从正文推断事件。

## 它长什么样

在仓库根目录运行 `canonc check examples/demo-novel` 的实际输出：

```text
warning[W401] 伏笔 blue_wax 已有 3 章未推进
 --> examples/demo-novel/chapters/01.md:6:11
6 |     clue: blue_wax
  |           ^
  = 建议 用 touch_clue 推进或 resolve_clue 回收。

error[E102] 林舟 (lin) 位置不连续，前次位于 雾港 (port)，本次前往 雁关 (pass)
 --> examples/demo-novel/chapters/02.md:7:9
7 |     to: pass
  |         ^
  = 关联位置 examples/demo-novel/bible.yaml:5:29
  = 建议 核对出发地，补足时间跨度或用 travel: true 标明旅程。

error[E101] 沈砚 (shen) 已死亡，无法行动或复活
 --> examples/demo-novel/chapters/02.md:10:12
10 |     actor: shen
   |            ^
  = 关联位置 examples/demo-novel/chapters/01.md:9:13
  = 建议 核对死亡事件或改为倒叙。

warning[W103] 正文再次提到已故的沈砚 (shen)
 --> examples/demo-novel/chapters/02.md:15:1
15 | 沈砚取出官印，往通关文书上一按。
   | ^
  = 关联位置 examples/demo-novel/chapters/01.md:9:13
  = 建议 核对人物指代，回忆章节可标记 flashback。

warning[W501] 段落近重复「沈砚站在雁关的长街尽头，听见风把远处的钟声一寸寸吹碎在雨里。」
 --> examples/demo-novel/chapters/02.md:18:1
18 | 沈砚站在雁关的长街尽头，听见风把远处的钟声一寸寸吹碎在雨里。
   | ^
  = 关联位置 examples/demo-novel/chapters/01.md:13:1
  = 建议 对照前文，删去重复叙述或补充新信息。

error[E402] 伏笔 red_thread 已关闭或不存在
 --> examples/demo-novel/chapters/04.md:6:11
6 |     clue: red_thread
  |           ^
  = 建议 仅可推进或回收已埋设且未关闭的伏笔。

error[E201] main 时间从第 5 天倒退到第 3 天
 --> examples/demo-novel/chapters/05.md:3:7
3 | time: 3
  |       ^
  = 关联位置 examples/demo-novel/chapters/04.md:3:7
  = 建议 修正时间或标记 timeline: flashback。

warning[W502] 「说来也怪」在窗口中出现 4 次
 --> examples/demo-novel/chapters/05.md:5:11
5 | 说来也怪，城门开了。说来也怪，守军却不见了。
  |                     ^
  = 关联位置 examples/demo-novel/chapters/04.md:8:1
  = 建议 精简口癖或变化措辞。

4 个错误，4 个警告
```

## 快速运行

使用 Python 3.11+。在项目根目录执行以下命令（激活虚拟环境前使用 `python3`，激活后使用 `python`）：

```sh
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -e '.[dev]'
pytest
canonc --version
canonc check examples/demo-novel
canonc check examples/demo-novel --format json
canonc trace examples/demo-novel --entity seal
canonc init my-novel
canonc check my-novel --strict
```

`canonc --version` 输出当前版本号（`canonc 0.1.5`）。示例中的 `draft.txt` 和 `rules.yaml` 需自备。

已有 PyYAML 时，无需全局安装 `canonc`，在仓库根目录直接运行：

```sh
PYTHONPATH=src python3 -m canonc check examples/demo-novel
PYTHONPATH=src python3 -m canonc check examples/demo-novel/chapters --text-only
PYTHONPATH=src python3 -m canonc check draft.txt --text-only --format json
```

## 退出码与输出流

- `check` 无错误时返回 0，有错误时返回 1，输入/配置/系统错误（`E000`）返回 2。运行 `canonc check examples/demo-novel` 会报告 4 个错误，4 个警告，返回 1。
- `trace` 查询已定义或有事件轨迹的实体时返回 0，即使存在剧情错误（如示例中的 `seal`）。实体不存在或输入解析失败时，`trace` 向标准错误输出提示并返回 2。
- `--strict` 将警告提升为错误，保留 `W` 编号。JSON 顶层字段为 `diagnostics`，行列从 1 起算。
- 输出流非 TTY 或设置了 `NO_COLOR` 时禁用颜色（按实际输出流判断）。
- 输入、配置或系统错误 `E000` 不可忽略，均返回 2。

<details>
<summary>E000 输出流细节（stdout / stderr 分流规则）</summary>

- 命令行参数错误、`--ignore E000` 和未知规则码以纯文本写入标准错误（`stderr`），即使指定了 `--format json`。
- `check` 解析项目或章节失败（如 `canonc.yaml` 配置非法、缺少必需的 `bible.yaml`、其 YAML 语法错误或实体定义非法），以及文件访问失败时，将 `E000` 诊断写入标准输出（`stdout`）。
- `check` 校验 `bible.yaml` 的 `rules` 或读取、解析、校验 `--config` 文件时产生的 `RuleConfigError`，将 `E000` 诊断写入标准错误（`stderr`）。
- 上述 `check` 的 `E000` 诊断默认使用终端格式，`--format json` 将其改为 JSON，输出流保持不变。
- `init` 和 `trace` 的输入或文件访问错误均写入 `stderr`，包括 `trace` 找不到指定实体的情况。

</details>

## 新建项目与筛选诊断

`canonc init my-novel` 生成中文设定文件 `bible.yaml` 和首章 `chapters/01.md`。
任一文件已存在时，命令在写入前停止并返回 2。确认可以覆盖这两个文件后，运行
`canonc init my-novel --force`。其他章节和已有的 `canonc.yaml` 保留。
查询拼错的实体 ID 时，`trace` 提示核对设定，并最多列出三个近似 ID。

```sh
canonc check examples/demo-novel/chapters --text-only --strict
canonc check examples/demo-novel --ignore W502,W401 --ignore w103 --format json
canonc check my-novel --strict --config rules.yaml
canonc check my-novel --recent 5 --format json
canonc check draft.txt --text-only --config rules.yaml --ignore W501 --format json
```

`--recent N` 按全书相对路径逐段自然排序，只显示最后 N 章的主定位诊断。N 必须是正整数，
达到总章数时保留全部。仍解析和回放全书，前文状态、查重、口癖和关联位置照常参与。
它不隐藏设定文件错误或 `E000`。统计和 `--strict` 退出码只看筛选后的结果。

`--ignore` 接受逗号分隔的规则码，可重复使用，大小写不限。过滤只影响报告、统计与退出码，
不改变事件回放。`--strict` 下，只要过滤后仍有错误或警告就返回 1。

## 输入约定

传入小说目录，优先递归读取 `chapters/` 下的 Markdown，跳过隐藏文件和隐藏目录，按相对路径逐段自然排序（如 `vol1/2.md`、`vol1/10.md`、`vol2/01.md`）。直接传入 `chapters/` 或其子目录也会递归读取，默认模式下会自动向上定位项目根目录中的 `bible.yaml` 和 `canonc.yaml`。没有 `chapters/` 目录时只读取根目录下的 Markdown。
传入单个 Markdown 文件只回放该文件。默认 `check` 和 `trace` 都需要项目根目录下的 `bible.yaml`，缺失时返回 2。

`canonc check <path> --text-only` 只运行 W501 和 W502，不读取 `bible.yaml`，也不替换人名和地名。
可传单个 `.md` 或 `.txt` 文件，或传入目录。若有 `chapters/`，只扫描该子目录，否则只扫描当前目录。
两种文件按相对路径混合自然排序。自动跳过文件开头由两行 `---` 包围的 YAML 章节头，保留原始行号。
支持组合使用 `--strict`、`--ignore`、`--config` 和 `--format json`。

自动读取的设定、默认配置和章节不能通过符号链接越出项目根目录，目录循环也会报 `E000`（且不预览越界文件内容）。`--text-only` 指定目录时以该目录为根，显式 `--config` 可引用外部文件。

文件采用 UTF-8。字段名与实体 ID 使用非空字符串。`bible.yaml` 中人物、地点、物品和伏笔 ID 必须跨类别唯一。`clues` 映射以 ID 为键、非空字符串为值，只声明 ID，埋设仍需 `plant_clue`。
避免 YAML 隐式类型，例如将 `"yes"`、`"01"` 加引号。重复键、未知字段及 YAML 别名会报错。

`bible.yaml` 声明初始状态。地点 ID 对应显示名，物品均视为唯一。

```yaml
locations: {port: 雾港, pass: 雁关}
characters:
  lin: {name: 林舟, status: alive, location: port, time: 1}
  shen: {name: 沈砚}
items:
  seal: {name: 青铜印, owner: lin}
```

章节头可省略，正文按空行分段。以下示例列出全部事件。

```markdown
---
title: 过关
time: 2
timeline: main
pov_thread: main
events:
  - {type: move, actor: lin, from: port, to: pass, travel: true}
  - {type: use_item, actor: lin, item: seal}
  - {type: transfer_item, item: seal, from: lin, to: shen}
  - {type: plant_clue, clue: wax}
  - {type: touch_clue, clue: wax}
  - {type: resolve_clue, clue: wax}
  - {type: status_change, actor: shen, status: dead}
---
林舟在关前交出了官印。
```

## 回放语义（要点）

按章开始、事件前、章末、全书结束依次执行规则；状态类规则覆盖死者行动/复活（`E101`）、已故者提及（`W103`）、位置连续性（`E102`）、分视角时间单调性（`E201`）、物品归属（`E301`）与伏笔生命周期（`W401`/`E402`），并支持倒叙锚点重建与逐段正文豁免。

<details>
<summary>展开完整回放语义、倒叙与正文豁免说明</summary>

- 节点、事件、段落使用原文件坐标。按章开始、事件前、章末、全书结束调用规则。自定义规则可继承 `BaseRule`，为每次 `compile_book` 传入新的 `Registry` 替换默认规则。
- 人物和物品可选填 `name`。诊断和轨迹按「显示名 (id)」展示人物、地点和物品，无显示名时使用 ID。查询轨迹仍用 ID。事件诊断定位到 YAML 字段值，关联位置指向上一次状态来源。
- `E101` 检查死者行动或复活，转交时检查双方，同一人只报一次。命中后跳过该事件的移动和归属校验，物品不转移。规则可在事件前设置 `ctx.block_sync = True`，其余规则照常诊断。被阻断的事件不修改世界、不写入历史或轨迹。
- `W103` 按章首状态查找已故者姓名。每章每位已故角色仅在首次未被豁免的提及处报告一次，不同角色分别报告。本章内才死亡的人物不触发。悼念、回忆等字面提及默认只警告，`--strict` 下升级为错误。
- `E102` 检查出发地不符或跨地点缺少旅程，定位到 `to`。初始位置未标时间时，首次移动无需证明时间跨度。距上次位置记录至少一天或显式 `travel: true` 可跨地点。`from` 可省略。存活者的移动即使报错仍同步到目的地。
- `E201` 按 `pov_thread` 独立校验时间。章节 `time` 以非负整数天计，也可写作 `day`，两者不能同时声明。缺省时间不更新锚点。各线共享实体。
- `E301` 定位到 `item`。存活者转交物品时，即使归属冲突也按 `to` 更新持有人。`use_item` 只记录使用，始终保留持有人和归属来源。
- `W401` 在书末检查尚未关闭的伏笔，距埋设或最近推进超过 `clue_timeout` 时告警。重复埋设、无效推进或无效回收报 `E402`，定位到 `clue`。重复埋设不会重新计龄或重开已回收的伏笔。

### 倒叙

```yaml
timeline: flashback
anchor_day: 20
time: 20
events:
  - {type: use_item, actor: lin, item: seal}
```

`anchor_day` 必须是非负整数，仅在倒叙生效。从初始状态按章序重放此前主线的已提交事件，有日期的章节仅在日期不晚于锚点时参与回放。无日期章仅在所属 `pov_thread` 尚未出现晚于锚点的章节时参与回放。重建不重复发出诊断或轨迹。`W103` 按重建后的章首状态检查。未指定锚点时沿用从初始状态独立回放、跳过 `W103` 的行为。倒叙本章保留诊断与带标记的轨迹，结束后丢弃临时状态，不改写主线时间或伏笔章龄。

### 正文豁免

```markdown
<!-- canonc-ignore-next: W103, W501 -->

林舟想起沈砚在雾港说过的话。
```

指令独占一行，可列出 `W103`、`W501`、`W502`，大小写不限。空行不消耗指令，只有下一非空段落跳过所列规则，也不进入对应的复读索引或计数。指令行不参与正文拼接，后续行号仍按原文件计算。

</details>

## 配置

推荐优先使用**轻量规则配置**（写在 `bible.yaml` 顶层 `rules:`，或保存为独立 YAML 并通过 `--config rules.yaml` 加载；独立文件可省略外层 `rules`，直接以小写规则码作顶层键）。项目级默认配置仍可放在 `canonc.yaml`（支持 `near_duplicate` 及旧式 `clue_timeout` / `repetition` / `phrase_burst`，见文末附录）。

```yaml
rules:
  w401:
    stale_chapters: 5              # 默认 5（超过此章数未推进则告警）
  w501:
    min_chars: 20                  # 默认 20
    threshold: 0.6                 # 示例值；默认 Jaccard 0.45 / 包含度 0.65
    window_chapters: 20            # 示例值（含当前章）；默认 6，设为 null 开启全书查重
  w502:
    window: 5                      # 默认 5（含当前章）
    max_count: 3                   # 默认允许 3 次（超过即 ≥4 次告警）
    extra_phrases: [其实, 说来也怪]  # 示例值；默认 []
    ignore_phrases: [点了点头]       # 示例值；默认 []
```

配置优先级从低到高为 **内置默认 → `canonc.yaml` → `bible.yaml.rules` → `--config`**。
`canonc.yaml` 提供项目级默认配置，`bible.yaml` 的 `rules` 按单书设定覆盖，`--config` 用于本次运行。后者按字段覆盖前者，列表整体替换。

`check <dir> --text-only` 自动读取 `<dir>/canonc.yaml`，跳过 `bible.yaml`。
要让 W501 / W502 的自定义设置在正文模式生效，请在 `canonc.yaml` 中使用 `near_duplicate` / `repetition` / `phrase_burst`，或通过 `--config` 传入上面的轻量配置；仅写在 `bible.yaml` 中不会生效。`--text-only` 直接传入 `chapters/` 目录时以该目录为根，不会向上查找项目根目录的 `canonc.yaml`，使用项目级默认配置请传入项目根目录。

### 默认值与校验规则

- 章数、字数和次数均须为正整数（`>= 1`）。伏笔超过 `stale_chapters` 章未推进时告警（默认 5）。
- 相似度阈值须为有限数值，满足 `0 < value <= 1`，可写 `1` 或 `1.0`。`threshold` 同时设置 Jaccard（默认 `0.45`）和包含度阈值（默认 `0.65`）。调低 `min_chars`（默认 `20`）时，字符元组长度与最少重合字数也会限制在该值以内，便于检查短段落。
- `w502.window` 包含当前章（默认 `5`）。次数超过 `max_count` 才告警（对应默认 `min_count: 4`，即允许 3 次），设置后对普通短语和关注短语都生效。`extra_phrases` 在默认扫描范围外追加字面匹配，沿用普通短语次数阈值。`ignore_phrases` 优先排除。两项均为非空字符串组成的列表，可用 `[]` 清空。

### W501 跨章窗口（`near_duplicate` 与 `w501.window_chapters`）

在 `canonc.yaml`、`bible.yaml.rules` 和 `--config` 中都可使用 `near_duplicate`（支持 `window_chapters` 和 `threshold`），后两者也接受 `w501.window_chapters`；若同一层级的 `rules` 中同时声明 `w501` 与 `near_duplicate`，`near_duplicate` 覆盖 `w501` 的同名字段。在 `canonc.yaml` 中单独配置窗口的示例：

```yaml
near_duplicate:
  window_chapters: 20  # 示例值（含当前章和前 19 章）；默认 6，设为 null 开启全书无损查重
```

`window_chapters: K` 只与第 i−K+1 章至本章的前序段落比较。`1` 只查本章，`20` 包含本章和前 19 章。**`near_duplicate.window_chapters` / `w501.window_chapters` 默认为 6**（即本章和前 5 章）。
仅修改 `threshold` 或写 `near_duplicate: {}` 都会保留下层窗口（包括 `null`），没有下层配置时仍为 `6`。只有显式设置 `window_chapters: null` 才开启全书无损查重。上层可用正整数重新限定窗口，也可用 `null` 取消下层的整数限制。布尔值、浮点数和字符串不能用作窗口。旧字段 `repetition.window_chapters` 仍只计算前序章数，默认 `5`（等价于含当前章共 6 章）。

## 百万字基准

仓库根目录下使用已安装 PyYAML 的 Python 3.11+ 运行：

```sh
python3 scripts/bench_scale.py --chapters 100 --chars-per-chapter 2000
python3 scripts/bench_scale.py
python3 scripts/bench_scale.py --recent 5
python3 scripts/bench_scale.py --full-book
python3 scripts/bench_scale.py --profile
```

实测环境：Apple M5、16 GB 内存、macOS 27.0、Python 3.12.16（`canonc` v0.1.5）。

**普通计时（开启 `tracemalloc`）：**

| 场景 | W501 窗口 | 命令模式 | 耗时 | `tracemalloc` 峰值 | 诊断数 |
| :--- | :--- | :--- | ---: | ---: | ---: |
| 100 章 × ~2000 字（`--chapters 100 --chars-per-chapter 2000`） | 6（默认） | `check` | 1.574 s | 6.49 MiB | 2588 |
| 100 章 × ~2000 字（`--chapters 100 --chars-per-chapter 2000`） | 6（默认） | `check --text-only` | 1.493 s | 6.37 MiB | 2588 |
| 500 章 × ~2000 字（默认） | 6（默认） | `check` | 8.361 s | 24.93 MiB | 12347 |
| 500 章 × ~2000 字（默认） | 6（默认） | `check --text-only` | 7.975 s | 25.13 MiB | 12347 |
| 500 章 × ~2000 字（`--recent 5`） | 6（默认） | `check --recent 5` | 8.360 s | 10.41 MiB | 120 |
| 500 章 × ~2000 字（`--full-book`） | `null`（全书） | `check` | 36.743 s | 57.67 MiB | 12348 |
| 500 章 × ~2000 字（`--full-book`） | `null`（全书） | `check --text-only` | 35.067 s | 57.54 MiB | 12348 |

**Profile 模式（`--profile`，关闭 `tracemalloc`，改用 `cProfile`；与上表开销口径不同，请勿直接横向比较）：**

| 场景 | W501 窗口 | 命令模式 | 总耗时 | W502 累计耗时（占比） | 诊断数 |
| :--- | :--- | :--- | ---: | ---: | ---: |
| 500 章 × ~2000 字（`--profile`） | 6（默认） | `check` | 3.653 s | 1.856 s（50.8%） | 12347 |
| 500 章 × ~2000 字（`--profile`） | 6（默认） | `check --text-only` | 3.336 s | 1.814 s（54.4%） | 12347 |

基准说明与口径：
- 固定种子生成含事件、完全重复、改写段落和口癖的临时工程，退出时自动清理。模板反复使用少量动作和景物描写，适合高重复压测，耗时不能直接推算到常规小说。
- 默认 500 章，每章约 2000 字。W501 默认比较含当前章的 6 章，传入 `--full-book` 则在临时工程中显式写入 `near_duplicate: {window_chapters: null}`，测量全书无损查重。两种模式下 W502 都统计最近 5 章。
- 每次分别测量完整检查与正文检查，传入 `--recent 5` 再测一次仅报告末五章的完整检查。计时包括解析、推演、规则、排序和终端报告生成，排除造书、解释器启动及终端写出。
- 峰值为 `tracemalloc` 跟踪的 Python 分配量，单位 MiB，不代表进程总驻留内存。
- 使用 `--profile` 时关闭 `tracemalloc`，改用 `cProfile` 报告 W502 章末处理的累计耗时、占比和文本规则热点。两种计时方式的开销不同，请在相同模式下比较。

## 附录：旧式配置（`canonc.yaml`）

`canonc.yaml` 仍完整兼容旧式项目级配置（`clue_timeout`、`repetition`、`phrase_burst`），可省略或仅写需要调整的字段；其中 `repetition.window_chapters` 仅计前序章数（默认 5），而新式 `near_duplicate.window_chapters`（默认 6）包含当前章且优先级高于同文件中的 `repetition`。

<details>
<summary>展开旧式 <code>canonc.yaml</code> 默认值与 W501 / W502 细则</summary>

```yaml
clue_timeout: 5
repetition:
  min_chars: 20
  ngram_size: 3
  window_chapters: 5
  jaccard_threshold: 0.45
  containment_threshold: 0.65
  min_overlap_chars: 18
phrase_burst:
  window_chapters: 5
  min_count: 4
  ignore_phrases: []
  watch_phrases: []
  watch_min_count: 2
```

- W501 标题摘录先压缩空白，超过 40 字时保留前 40 字并追加 `…`，终端源码行完整显示。默认模式将人名和地名替换为「某」，去除标点和空白，跳过不足 `min_chars` 字的段落。在本章和前 `repetition.window_chapters` 章（或含当前章的 `near_duplicate.window_chapters` 章）中比较字符 n 元组集合。Jaccard 或包含度达到对应阈值，且按原顺序匹配的非重叠文本块累计达到 `min_overlap_chars` 字，才报告最佳匹配。
- W502 在含当前章的最近 `window_chapters` 章中统计连续中文 3–8 字短语。达到 `min_count` 次时告警，合并等频子串和相邻重叠片段。连续窗口内同一短语只提示一次。`ignore_phrases: [点了点头]` 屏蔽匹配片段及其内部子串，优先于关注名单。`watch_phrases: [说来也怪, 其实]` 按字面匹配，不限 3–8 字，使用 `watch_min_count` 阈值。

</details>

---

提交 Issue 前，请先对正文、路径和诊断输出脱敏。

## License

MIT License，详见 [LICENSE](LICENSE)。
