# Code Agent 任务单：stress 模式下按轮数定时发送 memtrace

> 由 **Document Agent** 出具（2026-12-25），交 **Code Agent** 执行。
> 决策依据：[ADR-026](../../02_design/decision_record/ADR-026-按轮次间隔任务与stress定时memtrace.md)（Accepted，默认口径见 §2）。
> 变更级别：**Level 2**（`Task` 新增可选调度字段 + Runner 跳过逻辑 + 新模块/配置 + stress 场景接线）。
> 作用分支：`apoll_vx100_utest`。
> 相关约定：ADR-005（配置三层）、ADR-007（模块红线）、ADR-011（协议集中化；yaml 例外 TODO-CONFIRM）、ADR-025（memtrace `send_raw` 语义先例）。

---

## 1. 目标（一句话）

stress 模式下**每隔可配置轮数（scenario loop cycle）向主串口 `ctx.console` 发送一次 `memtrace`**；轮数间隔放 scenario 层，命令放 module 层；发送不等回显、不作判据；既有场景/AON 行为零影响。

## 2. 默认口径（用户需求 2026-12-25；细节 TODO-CONFIRM）

| # | 口径 | 定案 / 默认 |
|---|------|-------------|
| M1 | 轮数定义 | `scenario.loop` 的 cycle（1 轮 = 一轮全部 tasks）；`stress.yaml` 现 `count: 40` |
| M2 | 触发条件 | `cycle % every_n_cycles == 0`（1-based；第 N、2N…轮） |
| M3 | 间隔配置 | `Task.every_n_cycles`（scenario 层）；stress 默认 `5`（TODO-CONFIRM） |
| M4 | 发送位置 | `stress.yaml` tasks **末尾（rtmp 之后）** → 该轮 tasks 完成后发送 |
| M5 | 发送动作 | 新模块 `memtrace`；`console.send_raw(f"{command}\n")`；只发一次，不循环 |
| M6 | 发送内容 | 默认 `memtrace`，`config/modules/memtrace.yaml` 的 `command` 可配置 |
| M7 | 判据 | 不等回显/expect、**不作判据**；失败/无 console 仅 warn；不影响 stress 结论 |
| M8 | 其它 | 不改 `aon_capture`/AON、不改 `serial_console`/`logger`、不新增 prepare/cleanup、不加 health 监测动作 |

> 任何口径与用户最新确认冲突时，以用户确认为准并在 devlog 的 TODO-CONFIRM 记录。

## 3. 改动锚点

### 3.1 `ATS/core/scenario.py`（`Task` 新字段）

- 在 `@dataclass class Task` 增加：
  ```python
  every_n_cycles: int = 1   # 每隔 N 个 scenario cycle 执行一次（缺省 1=每轮）
  ```
- 保持现有字段顺序/默认值不变（向后兼容）。

### 3.2 `ATS/core/scenario_manager.py`（解析 + 校验）

- `_parse_scenario` 构造 `Task(...)` 处补 `every_n_cycles=t.get("every_n_cycles", 1)`（注意 `None`/缺失按 1）。
- 校验：必须为正整数（排除 bool/0/负数/非数值字符串）→ 非法抛 `ScenarioError`（含字段名/场景名/实际值，fail-closed）。
- 不改其它解析/校验逻辑（`validate_scenario` 契约不动）。

### 3.3 `ATS/core/runner.py`（按轮次跳过）

- `_run_tasks(cycle)` 遍历 `self.scenario.tasks` 时，在查找模块/记录结果**之前**：
  - `every_n = getattr(task, "every_n_cycles", 1) or 1`
  - 若 `every_n > 1 and cycle % every_n != 0`：仅 `logger.debug(...)` 说明跳过，`continue`；
  - 不调用模块、不产生 `TestResult`、不更新 `module_status`（不影响 fail-fast/依赖；SKIP 也不记）。
- 命中轮行为与现有一致（含 `repeat` 与 `every_n_cycles` 正交）。

### 3.4 `ATS/modules/memtrace.py`（新增模块）

- `@register("memtrace")` 的 `MemtraceModule(TestModule)`：
  - `run(self, ctx, console, params=None)`：
    - `self.config = self._merge(params)`；
    - 命令取 `command`（yaml `config/modules/memtrace.yaml`；缺键用 `drivers/memtrace_commands.py::MEMTRACE_COMMAND_DEFAULT`）；非法（空/非字符串）→ `self._error(...)`；
    - `console` 为 None → `logger.warn(...)`，返回 PASS（detail 记「无 console，未发送」；不作判据）；
    - 正常：`console.send_raw(f"{cmd}\n")`；成功 `logger.info(...)`，返回 `self._pass(...)`（detail 记命令/发送结果）；
    - `send_raw` 抛异常 → `logger.warn(...)`，返回 PASS（detail 记告警），**不得 FAIL/抛异常**；
  - 禁止：for 循环、场景感知、`exec_sync`/`exec_async`、等待回显、判断回显内容；
  - 不在模块内写死命令字面串（默认常量放 `drivers/memtrace_commands.py`，运行时以 yaml 为准）。

### 3.5 `ATS/drivers/memtrace_commands.py`（新文件，缺省常量）

- `MEMTRACE_COMMAND_DEFAULT = "memtrace"`；docstring 注明：定时发送命令/方式参照 ADR-025（yaml 缺键兜底，运行时以 `config/modules/memtrace.yaml` 为准；ADR-011 配置化例外范围 TODO-CONFIRM）。
- 不写 IO/编排、不 import ctx/console。

### 3.6 `ATS/config/modules/memtrace.yaml`（新配置）

```yaml
command: "memtrace"     # 发送内容（字面串；缺省常量 drivers/memtrace_commands.py）
```

### 3.7 `ATS/modules/__init__.py`

- 追加 `from . import memtrace  # noqa: F401`（触发注册）。

### 3.8 `ATS/config/scenarios/stress.yaml`

- `tasks` 末尾（`- module: rtmp` 之后、`cleanup:` 之前）追加：
  ```yaml
  - module: memtrace
    repeat: 1
    every_n_cycles: 5        # 每隔 N 轮（scenario loop cycle）发送一次 memtrace
  ```
- 不改 photo/video/rtmp tasks、prepare、cleanup、loop、health_monitor、注释除新增项说明外不重构。

### 3.9 `ATS/config/scenarios/` 其它场景

- 不修改；`every_n_cycles` 缺省 1 → 行为逐字不变。

## 4. 离线测试（新增 `tests/test_stress_memtrace.py`）

1. **解析/校验**：`every_n_cycles` 缺省=1；合法 N 解析为 N；`0/-1/"x"/True` → `ScenarioError`（load 场景/解析）。
2. **调度语义**：mock 模块 + `LoopConfig(enable=True, count=6)` + `Task(every_n_cycles=2)` → 仅 cycle 2/4/6 调用（3 次），1/3/5 不调用且不产生该 task 的 TestResult；缺省每一轮都调用。
3. **repeat 正交**：`every_n_cycles=2, repeat=2, count=4` → cycle 2/4 各执行 2 次。
4. **memtrace 模块**：fake console 记录 `send_raw` 参数 == `"memtrace\n"`；`override.command="memtrace_v2"` 或 yaml 改 command → 发送随之变；不调用 `exec_sync/exec_async`、不等回显；非法 command → ERROR。
5. **不作判据**：`send_raw` 抛异常 → 模块 PASS + detail 有告警；`console=None` → PASS + 告警；不使 stress 变成 FAIL。
6. **stress 接线**：`--dry-run stress` exit 0；`stress.yaml` tasks 数 25→26（rtmp 后为 memtrace、repeat 1、every_n_cycles 5）；`memtrace` 出现在 `list_modules`。
7. **回归**：既有全部单测通过（允许既有基线失败 `test_x0_sentinel` x0_cam photo 6≠8）；`grep -rn "memtrace" ATS/modules/memtrace.py` 仅常量/注释/日志命中（命令取自 yaml）；未改 `aon_capture.py`/AON 行为。

## 5. 验收标准

1. `python -m unittest discover -s tests` 全过（仅允许既有基线失败 `test_x0_sentinel` x0_cam photo 6≠8）。
2. `python -m ATS.main --scenario stress --dry-run` exit 0；`--list-modules` 含 `memtrace`；既有场景 dry-run 全过。
3. 现有场景逐字兼容：缺省 `every_n_cycles` 行为不变；无 `memtrace` task 的场景不受影响。
4. 未改 `ats/core/serial_console.py`/`logger.py`/`aon_capture.py`/`aon.yaml`/`system.yaml`/其它场景。
5. 真机（另案）：跑 `--scenario stress`（小 loop.count 冒烟），确认 `serial.log` 每 N 轮出现 `TX> memtrace`；stress 判据照常。

## 6. 明确不做（红线）

- ❌ 不在模块内写 for/while 循环或自计数实现周期（周期由 Scenario/Runner 驱动，ADR-007）。
- ❌ 不在 `aon_capture`/AON 配置里塞 stress 逻辑；不改 AON 行为。
- ❌ 不用 `exec_sync`/`exec_async` 发 memtrace（不引入哨兵/expect 判据）。
- ❌ 不把「是否发送成功/回显」纳入 PASS/FAIL 判据。
- ❌ 不修改 `docs/01_architecture/`、`02_design/`、`05_handoff/`（Document Agent 负责同步）；不改源码范围外的文件。
- ❌ 不改其它场景/其它模块/`system.yaml`/`serial_console`/`logger`。

## 7. 交付要求

1. 新建 `docs/03_development/devlog/<YYYYMMDD>_<HHMM>_stress定时memtrace.md`（Change/Files/Reason/Verification/Known limitation），更新 `docs/03_development/devlog/README.md` 索引。
2. devlog 记录：`every_n_cycles` 生效语义/默认值、`memtrace` 发送内容与次数（离线 mock 断言）、零回归证据、TODO-CONFIRM（轮数定义、N 默认值、命令配置位置、失败是否 PASS、是否记 report 结果、serial.log TX 行样例）。
