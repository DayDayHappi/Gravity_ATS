# 20261225_1828 stress 按轮数定时发送 memtrace（ADR-026）

> 依据任务单 [code_task_stress定时memtrace.md](../archive/code_task_stress定时memtrace.md)（ADR-026 Accepted）。
> Level 2（`Task` 新增可选调度字段 + Runner 按轮次跳过 + 新模块 `memtrace` + stress 场景接线）。
> 作用分支 `apoll_vx100_utest`。**未改 `docs/01_architecture/`、`docs/02_design/`、`docs/05_handoff/`**。

## Change

### 1. `ATS/core/scenario.py`（`Task` 新字段）

- `Task` 新增可选字段 `every_n_cycles: int = 1`（缺省 1 = 每轮执行，向后兼容；字段位于末尾，
  既有字段顺序/默认值不变）。

### 2. `ATS/core/scenario_manager.py`（解析 + 校验）

- 新增 `_parse_every_n_cycles(raw, scenario_name, module_name)`：
  - `None`/缺失 → 1；
  - 合法正整数 int（或纯数字字符串）→ 取整数值；
  - 非法（`bool` / 0 / 负数 / 非数值串 / float / list 等）→ 抛 `ScenarioError`，
    message 含字段名 `every_n_cycles`、场景名、模块名与实际值（fail-closed）。
- `_parse_scenario` 构造 `Task(...)` 时补 `every_n_cycles=_parse_every_n_cycles(...)`；
  `validate_scenario` / 其它解析校验逻辑未动。

### 3. `ATS/core/runner.py`（按轮次跳过）

- `_run_tasks(cycle)` 遍历 `self.scenario.tasks` 时，在查找模块/记录结果**之前**：
  - `every_n = getattr(task, "every_n_cycles", 1) or 1`；
  - `every_n > 1 and cycle % every_n != 0` → 仅 `logger.debug(...)` 说明跳过并 `continue`；
  - 跳过轮不调用模块、不产生 `TestResult`、不更新 `module_status`（不影响 fail-fast/依赖）。
- 命中轮行为与现有一致；`repeat` 与 `every_n_cycles` 正交。

### 4. 新模块 `ATS/modules/memtrace.py`

- `@register("memtrace")` 的 `MemtraceModule(TestModule)`：
  - `run(ctx, console, params=None)`：`self.config = self._merge(params)`；
  - 命令取 `command`（缺键用 `MEMTRACE_COMMAND_DEFAULT`）；空/非字符串 → `self._error(...)`；
  - `console is None` → `logger.warn`，返回 `self._pass(...)`（detail/message 记「无 console，未发送」）；
  - 正常：`console.send_raw(f"{cmd}\n")` 一次，`logger.info` 后返回 `self._pass(...)`；
  - `send_raw` 抛异常 → `logger.warn`，返回 `self._pass(...)`（message 记告警），不 FAIL/不抛异常；
  - 模块内无循环、无场景感知、无 `exec_sync`/`exec_async`、不等回显。

### 5. `ATS/drivers/memtrace_commands.py`（新增，缺省常量）

- `MEMTRACE_COMMAND_DEFAULT = "memtrace"`；docstring 注明 ADR-025 参照与 ADR-011 配置化例外
  （运行时以 `config/modules/memtrace.yaml` 为准）。

### 6. `ATS/config/modules/memtrace.yaml`（新增）

```yaml
command: "memtrace"     # 发送内容（字面串；缺省常量 drivers/memtrace_commands.py）
```

### 7. `ATS/modules/__init__.py`

- 追加 `from . import memtrace  # noqa: F401`（触发注册）。

### 8. `ATS/config/scenarios/stress.yaml`

- `tasks` 末尾（`rtmp` 之后、`cleanup` 之前）追加：

```yaml
- module: memtrace
  repeat: 1
  every_n_cycles: 5        # 每隔 N 轮发送一次；TODO-CONFIRM
```

- 其它 tasks / prepare / cleanup / loop / health_monitor 未动；其它场景零修改。

## Files

- `ATS/core/scenario.py`（`Task.every_n_cycles`）
- `ATS/core/scenario_manager.py`（`_parse_every_n_cycles` + `_parse_scenario` 传参）
- `ATS/core/runner.py`（`_run_tasks` 轮次跳过 + docstring）
- `ATS/modules/memtrace.py`（新增）
- `ATS/modules/__init__.py`（注册 import）
- `ATS/drivers/memtrace_commands.py`（新增，缺省常量）
- `ATS/config/modules/memtrace.yaml`（新增）
- `ATS/config/scenarios/stress.yaml`（tasks 末尾加 memtrace task）
- `tests/test_stress_memtrace.py`（新增，21 例）
- `docs/03_development/devlog/README.md`（本索引）
- 新增本 devlog

## Reason

用户需求（ADR-026）：stress 模式下每隔可配置轮数（scenario loop cycle）向主串口发送一次
`memtrace`，轮数间隔放 scenario 层（`Task.every_n_cycles`）、命令放 module 层
（`modules/memtrace.yaml`）；发送不等回显、不作判据；既有场景/AON 行为零影响。

## Verification

- `python -m unittest tests.test_stress_memtrace` → **21 tests OK**。
  覆盖：
  1. 解析/校验（缺省=1、字符串 task、合法 N、null=1、0/-1/"x"/"0"/"True"/1.5/空串/[] → ScenarioError）；
  2. 调度语义（`every_n_cycles=2, count=6` → 仅 cycle 2/4/6 调用并记结果；缺省每轮调用）；
  3. repeat 正交（`repeat=2, every_n_cycles=2, count=4` → cycle 2/4 各 2 次，rep 1/2）；
  4. memtrace 模块（`send_raw("memtrace\n")` 一次；override/yaml 改 command 随之变；
     缺 command 回退常量；非法 command → ERROR；AST 断言无循环、无 exec_sync/exec_async；
     注册在 `list_modules`）；
  5. 不作判据（send_raw 抛异常 → PASS + 告警；console=None → PASS + 告警）；
  6. stress 接线（tasks 25→26、末尾 memtrace repeat 1 / every_n_cycles 5、rtmp 在前、
     loop.count=40、静态校验通过、`--dry-run stress` 返回 0；其它场景 tasks 无 memtrace 且
     `every_n_cycles` 全为 1）。
- `python -m unittest discover -s tests` → **258 tests，仅 1 既有基线失败**
  （`test_x0_sentinel` x0_cam photo 6≠8，历史基线漂移，与本次无关）。
- `python -m ATS.main --scenario stress --dry-run` → exit 0；`--list-modules` 含 `memtrace`；
  全部 18 个场景 `--dry-run` → exit 0。
- `grep -n "memtrace" ATS/modules/memtrace.py` → 仅 docstring/日志文案/缺省常量 import，
  业务发送内容运行时取自 yaml `command`（测试已用 `memtrace_v2`/`memtrace_yaml` 证明）。
- 未改 `serial_console.py` / `logger.py` / `aon_capture.py` / `aon.yaml` / `system.yaml` / 其它场景。

## Known limitation / TODO-CONFIRM

| # | 项 | 当前取值/行为 |
|---|---|---|
| 1 | 「轮数」定义 | `scenario.loop` 的 cycle（stress `count: 40`；第 5/10/…/40 轮发送，共 8 次） |
| 2 | `every_n_cycles` 默认值/位置 | stress 默认 5，放 tasks 末尾（rtmp 之后）；缺省 1 = 每轮 |
| 3 | 命令配置位置 | 默认 `config/modules/memtrace.yaml`（沿用 ADR-024/025 yaml 配置化例外），是否认可扩大该例外待用户确认 |
| 4 | 失败/无 console 语义 | 仅 warn、模块返回 PASS（不作判据；对齐 ADR-025） |
| 5 | 报告结果 | 每个命中轮记一条 `memtrace` PASS（`repeat` 按声明）；是否需静默不记待用户确认 |
| 6 | 真机 | **待**：`--scenario stress`（小 loop.count 冒烟）确认 `serial.log` 每 N 轮出现 `TX> memtrace`、stress 判据照常；serial.log TX 行样例 `TX> memtrace`（实际格式由 logger `log_serial_raw` 决定，待真机回填） |
