# ADR-026：按轮次间隔的任务与 stress 定时发送 memtrace

## Background

- 现状态：`stress.yaml`（`loop.enable: true, count: 40`）每轮执行固定 tasks：photo×8 + video×16 + rtmp×1；Runner 每 cycle 执行全部 tasks，无「按轮次间隔执行」的机制。
- 已有 memtrace 先例（ADR-025）：AON 场景 `aon_capture` 内按**时间间隔** `memtrace.interval_s` 向 uart0 `send_raw`，不等回显、不作判据；配置在 `config/modules/aon.yaml`（ADR-024/025 的 yaml 配置化例外）。
- 新需求（用户 2026-12-25，stress 模式）：**新增一个定时发送 memtrace 的动作，每隔（可配置）轮数发送一次 `memtrace`**。
- 约束：
  - **ADR-007 模块红线**：循环/重复/周期由 Scenario + Runner 驱动，模块内不写 for 循环、不感知场景类型。
  - **ADR-011 协议集中化**：命令/判据常量沉淀到协议层；AON 的 yaml 命令配置是显式例外（ADR-024/025）。
  - **ADR-016**：串口 listener/健康监测线程不阻塞。
  - `SerialConsole.send_raw(data)` 裸写字节并 `log_serial_raw("TX>", data)` 记入当前通道日志（stress 为 `serial.log`）；`exec_sync`/`exec_async` 带哨兵/expect 语义，不适用。
  - 模块每次 `_run_module` 重新实例化，自身无跨轮状态；`Scenario`/`Runner` 才有 `cycle` 概念。

## Problem

1. 「每隔 N 轮发送一次」由谁承载（模块自计数 vs Runner/Scenario 驱动）？
2. 轮数间隔与命令分别配置在哪一层？
3. memtrace 动作如何实现，发送是否影响 stress 现有判据/健康监测？
4. 如何完全不破坏既有场景与 ADR-025 的 AON 行为？

## Decision

### D0 —— 口径（默认，TODO-CONFIRM）

| # | 项 | 默认口径 |
|---|----|----------|
| 1 | 「轮数」定义 | `scenario.loop` 的 **cycle**（一整轮 tasks 为 1 轮；stress `count: 40`） |
| 2 | 触发时机 | `cycle % every_n_cycles == 0`（即第 N、2N…轮；**1-based**）；默认 `every_n_cycles: 5` |
| 3 | 任务位置 | 放在 `stress.yaml` tasks **末尾（rtmp 之后）** → 该轮全部 tasks 完成后发送 |
| 4 | 发送目标 | `ctx.console`（stress 的 EVB 主串口）；`send_raw(f"{command}\n")` |
| 5 | 发送内容 | 默认 `memtrace`（与 ADR-025 同名），可配置 |
| 6 | 判据 | 不等回显、不设 expect、**不作判据**；发送失败/无 console 仅 warn |

### D1 —— 通用调度：`Task.every_n_cycles`（Scenario 声明 + Runner 驱动）

- `ATS/core/scenario.py` 的 `Task` 新增可选字段 `every_n_cycles: int = 1`（缺省 1 = 每轮执行，**向后兼容**，现有任务零影响）。
- `ATS/core/scenario_manager.py::_parse_scenario`：解析 `t.get("every_n_cycles", 1)`；须为正整数，非法（0/负数/非整数）→ `ScenarioError`（fail-closed）。
- `ATS/core/runner.py::_run_tasks`：对每个 task，若 `every_n_cycles > 1` 且 `cycle % every_n_cycles != 0` → **跳过该 task**（不调用模块、不产生 TestResult，仅 debug 日志）。
  - `cycle` 为 Runner 现有 1-based 计数；触发位置 = task 在 `scenario.tasks` 中的声明位置。
  - `repeat` 与 `every_n_cycles` 正交：命中轮仍按 `repeat` 执行。
  - 不新增线程/定时器，不依赖墙上时间；符合 ADR-007（周期由 Runner 驱动）。
- 失败依赖（`depends` fail-fast）不变：被轮次跳过的 task 不入 `module_status`，不阻断任何依赖。

### D2 —— 新模块 `memtrace`（一次动作 + 参数接口）

- 新增 `ATS/modules/memtrace.py`：`@register("memtrace")`，`MemtraceModule(TestModule)`。
  - 一次动作 = 向 `console` `send_raw(f"{command}\n")` 一次；不做循环、不感知场景/轮次。
  - 命令来源：`config/modules/memtrace.yaml` 的 `command`（缺省常量 `ATS/drivers/memtrace_commands.py::MEMTRACE_COMMAND_DEFAULT = "memtrace"`，仅 yaml 缺键兜底；运行时以 yaml 为准，沿用 ADR-025 的配置化例外，**TODO-CONFIRM 是否扩大例外**）。
  - `command` 非法（空/非字符串）→ `TestResult ERROR`（不静默）。
  - `send_raw` 异常或 `console is None` → 仅 `logger.warn`，模块返回 PASS（detail 记告警），**不影响 stress 结论**（沿用 ADR-025「不作判据」）。
  - 成功：`logger.info` 记发送次数/命令；返回 PASS，detail 记命令文本。
- `ATS/modules/__init__.py` 追加 `from . import memtrace`；配置映射 `ATS/core/config.py::_MODULE_FILE_MAP` 无需改（`memtrace` → `modules/memtrace.yaml` 默认同名）。
- `ATS/config/modules/memtrace.yaml` 新增：
  ```yaml
  command: "memtrace"     # 定时发送内容（字面串；TODO-CONFIRM 配置化例外范围）
  ```
- `stress.yaml` tasks 末尾（`rtmp` 之后）追加：
  ```yaml
  - module: memtrace
    repeat: 1
    every_n_cycles: 5        # 每隔 N 轮（scenario loop cycle）发送一次；TODO-CONFIRM
  ```
- 不新增 prepare/cleanup 动作；不动 `health_monitor` 顺序、`power_switch`、`preview`；`send_raw` 的 `TX>` 自动进 `serial.log`（stress 主串口日志）。

### D3 —— 与 ADR-025（AON memtrace）的关系

- ADR-025 的 `aon_capture` 内**按时间**（`interval_s`）调度 memtrace，仅 AON 场景；本 ADR 不改 `aon_capture.py`/`aon.yaml`/AON 行为。
- 本 ADR 是通用「按轮次间隔任务」（`every_n_cycles`）+ 单动作 `memtrace` 模块；共享 `send_raw` 裸发、不等回显、不作判据语义。
- ADR-011 例外范围：ADR-024/025 已对 AON 的 `liveness.*`/`memtrace.*` 放 yaml；本 ADR 的 `modules/memtrace.yaml` 沿用同一模式（TODO-CONFIRM 是否需用户确认扩大例外）。

## Alternative

- **模块内自计数/ctx 计数器**：违背 ADR-007（周期应由 Scenario/Runner 驱动），且模块每次重新实例化无状态；不采纳。
- **在 `aon_capture` 复用定时器**：模块职责是 AON 采集/存活判据，引入 stress 场景会破坏模块边界；不采纳。
- **Runner 内硬编码 memtrace 发送**：把具体协议/业务动作写进 core，违反分层与 ADR-011；不采纳。
- **scenario 顶层 `periodic_tasks` 新配置块**：表达力与 `Task.every_n_cycles` 重复，改动面更大；不采纳。
- **每次发送都判 FAIL / 等回显**：与 ADR-025 一致采用「不作判据」（回显≠业务完成）；不采纳。

## Impact

- 修改：`ATS/core/scenario.py`（`Task.every_n_cycles`）、`ATS/core/scenario_manager.py`（解析与校验）、`ATS/core/runner.py`（按轮次跳过）、`ATS/modules/memtrace.py`（新增）、`ATS/modules/__init__.py`（import 注册）、`ATS/drivers/memtrace_commands.py`（缺省常量，新增）、`ATS/config/modules/memtrace.yaml`（新增）、`ATS/config/scenarios/stress.yaml`（tasks 末尾加 memtrace task）。
- 不改：`aon_capture.py`、`aon_commands.py`、`serial_console.py`、`logger.py`、其余模块/场景、`system.yaml`。
- 向后兼容：`every_n_cycles` 缺省 1 → 所有既有场景行为逐字不变；`memtrace` 模块只在 stress 被引用。
- 报告影响：每命中轮新增一条 `memtrace` PASS 结果（`repeat` 按声明的次数；TODO-CONFIRM 是否需要不记结果）。
- 文档（待实施后由 Document Agent 同步）：`01_architecture/module_design.md`（memtrace 模块）、`interface_spec.md`（`Task.every_n_cycles`、`modules/memtrace.yaml`、stress tasks）、`data_flow.md`（stress 周期发送流）、`05_handoff/next_step.md`。
- 测试：新增离线单测（任务单 §4）。

## Status

**Accepted（Document Agent 2026-12-25）**——用户需求已明确；默认口径见 D0，待确认项如下。

**TODO-CONFIRM（不阻塞先按默认口径实施）**：
1. 「轮数」= scenario loop cycle（当前默认）还是某 task 的 `repeat`。
2. `every_n_cycles` 默认值（当前 5；stress `loop.count: 40` → 约 8 次发送）与任务位置（当前 tasks 末尾，即每 N 轮结束后发送）。
3. 命令配置放 `config/modules/memtrace.yaml`（沿用 ADR-025 的 yaml 配置化例外）是否认可；否则命令常量只进 `drivers/memtrace_commands.py`（ADR-011 严格口径）。
4. 发送失败/无 console 仅 warn 且模块 PASS（不作判据）是否认可。
5. 每次命中产生一条 `memtrace` PASS 结果是否认可（或希望静默不记入 report）。

## 关联

- [ADR-007](ADR-007-模块红线.md)：模块只做一次动作，周期由 Scenario/Runner 驱动（D1/D2 遵守）。
- [ADR-011](ADR-011-串口协议集中化.md)：协议常量唯一来源；D2 的 yaml 配置化沿用 ADR-024/025 例外（TODO-CONFIRM 范围）。
- [ADR-024](ADR-024-AON存活判据.md) / [ADR-025](ADR-025-AON定时发送memtrace.md)：AON 的 yaml 配置化例外与 `send_raw` 定时 memtrace 语义先例（本 ADR 不改其行为）。
- [ADR-016](ADR-016-板卡健康监测与可插拔恢复机制.md)：迭代/健康监测不阻塞红线（本 ADR 不新增 listener/线程）。
- 任务单：[code_task_stress定时memtrace.md](../../03_development/archive/code_task_stress定时memtrace.md)。
