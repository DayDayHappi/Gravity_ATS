# ADR-023：AON 双串口模式（uart0 / uart2 同开 + 双日志）

## Background

- 新增需求（用户 2026-12-25）：新增一种测试模式 **AON**，需要**同时打开两个串口**（`uart0`、`uart2`），串口号在配置中声明；启动时按配置同时打开两串口，并把**两个串口的日志都保存**。要求**不影响现有其他模式**、不破坏当前架构。
- 现状约束（已核对源码）：
  - 单一 `ctx.console`（`serial_init` 探测 + 就绪 + 自检）是全部现有模块的唯一控制通道（`ATS/core/scenario_manager.py` / `runner.py`）。
  - `--scenario <name>` 只能加载 `ATS/config/scenarios/<name>.yaml`（`core/config.py load_scenario`，且必须含 `scenario:` 段）。
  - 日志层是单文件通道 `serial.log`（全局 `_SERIAL_FP`，`core/logger.py`）。
  - `power_switch_init` 探测控制器时仅排除 `system.serial.port` 与 `ctx.console.port`（`scenario_manager.py`），若不排除 AON 串口有误改其波特率风险。
  - 场景 `tasks` 不能为空（`_parse_scenario` 空 tasks 抛 `ScenarioError`）。
  - 当前 `system.yaml` 的 `power_switch.enabled: true`（默认硬件能力），AON 若声明 `power_switch_init` 必须在 AON 侧关闭，否则会误探测。

## Problem

1. 如何在**不改现有单串口链路**的前提下，为 AON 增加第二串口与双份日志？
2. `aon.yaml` 的位置与配置分层如何与「配置三层」约定（ADR-005）共存？

## Decision

采用 **方案 A**（用户 2026-12-25 拍板），并已确认 Q1~Q6：

### D0 —— 已确认口径（用户 2026-12-25）

| # | 项 | 定案 |
|---|----|------|
| Q1 | 角色 | `uart0` = 主控台（`ctx.console`）；后续需每隔固定时间向 `uart0` 发送 `mentrace`（**本次不实现**，预留通道）；`uart2` = 仅采集日志（`ctx.aon_uart2`） |
| Q2 | AON 场景行为 | **本次不发任何命令**：两串口只打开 + 持续采集日志（读线程）。新增最小 `aon_capture` 模块承接非空 tasks（只等待，不发串口命令，见 D5） |
| Q3 | 端口/波特率 | `aon.yaml` 显式端口（不支持 `auto`）；`uart0`/`uart2` 波特率**均为 2000000** |
| Q4 | 日志文件名 | AON 为 **`uart0.log` + `uart2.log`**；非 AON 场景仍为 `serial.log`（逐字不变） |
| Q5 | power_switch | AON 场景**具备** `power_switch` 能力（声明 `power_switch_init`/`power_switch_close` 接线），**本次不启用**（`aon.yaml` 内 `power_switch.enabled: false`，默认关）；启用时排除 uart0/uart2 端口 |
| Q6 | 旧残留 | 已清理（`tests/aon_demo/`、`logs/aon/`、旧 `__pycache__` 中 `aon_uart/aon_commands/test_aon_dual_uart`）；本 ADR 不以其为实现依据 |

### D1 —— 配置分层（环境/流程分离）

| 层 | 文件 | 内容 |
|----|------|------|
| AON 环境绑定 | `ATS/config/aon.yaml` | 两串口硬件参数：`uart0.{port,baudrate}`、`uart2.{port,baudrate}`；`power_switch.{enabled: false}`（AON 专属能力开关） |
| AON 流程 | `ATS/config/scenarios/aon.yaml` | `scenario:` 段：prepare / tasks / cleanup |
| AON 采集模块参数 | `ATS/config/modules/aon.yaml` | `aon_capture` 的采集时长等（见 D5） |

- 不把 AON 硬件参数塞进 `system.yaml`（避免污染全部场景），也不把环境参数混入场景层。
- `aon.yaml` 只由 AON 启动动作读取；其它场景零读取、零影响。
- 协议指纹/判据/超时等常量仍按 ADR-011 沉淀到 `ATS/drivers/aon_commands.py`，不写 yaml、不内联业务层。

### D2 —— 启动/关闭动作为加法式

- 新增 prepare 动作 `aon_dual_serial_init`：读取 `config/aon.yaml`，**同时打开** `uart0`、`uart2` 两个串口，各自启动读线程；**不发送任何字节**（不调用 `serial_init` 的自动探测 / `wait_for_ready` / `health_check`，不向串口写探测/回车）。
- 新增 cleanup 动作 `aon_dual_serial_close`：关闭两串口（幂等）。
- 仅 `scenarios/aon.yaml` 声明这两个动作；现有 `serial_init` / `close_serial` 与其它场景**逐字不变**。
- 上下文：`ctx.console = uart0 控制台`；`ctx.aon_uart2 = uart2 控制台`。
- 配置校验 fail-closed：`uart0.port`/`uart2.port` 必填、非空、**不得相同**、打开失败立即 `ScenarioError`（先关闭已打开的口）；`aon` 场景若声明 `aon_dual_serial_init` 则 cleanup 必含 `aon_dual_serial_close`。
- **本次 AON 全程零 TX**：两个 `SerialConsole` 只读不收发命令（`send_raw` 等也不由启动动作调用）。

### D3 —— 双串口日志

- 复用 `SerialConsole`（增加可选日志通道/文件名参数，默认行为不变），**不新增第二套串口协议栈**（不复制读线程/环形缓冲）。如实施发现 `SerialConsole` 复用有硬阻塞，先回报再定，不静默另写驱动。
- 日志文件（**用户定案 Q4**）：
  - AON 模式：`uart0` → `uart0.log`，`uart2` → `uart2.log`（两文件分别写，**不写 `serial.log`**）；
  - 非 AON 模式：仍为 `serial.log`（**逐字不变**，不产生 `uart0.log`/`uart2.log`）。
- `logger` 支持按通道/文件名独立文件句柄 + 写锁；`close_run_logs()` / `close()` 一并关闭；非 AON 场景不产生 AON 日志文件。
- 第二日志与现有日志格式一致：毫秒时间戳、ANSI 原始字节、`errors="replace"` 容错。
- `system.yaml` 的 `upload.artifacts` 本次不改（是否追加 `uart0.log`/`uart2.log` 为 TODO-CONFIRM；ADR-017 上传允许缺失文件跳过）。

### D4 —— power_switch 能力（已接线、本次不启用）

- `aon.yaml` 新增 `power_switch.enabled: false`（AON 专属开关，默认关）；`scenarios/aon.yaml` 声明 `prepare` 含 `power_switch_init`、`cleanup` 含 `power_switch_close`（能力接线预留）。
- 本次 `enabled: false` → `power_switch_init` 在 AON 下**不探测、不 open 控制器串口**（即使 `system.yaml` 的 `power_switch.enabled: true` 也不响应；AON 侧开关优先，避免误探测）。
- 未来启用时：复用 ADR-015 `PowerSwitch`（硬件参数取 `system.yaml` 的 `power_switch.port/baudrate/reboot_delay`），且 `power_switch_init` 候选端口排除 `uart0`/`uart2` 两端口。
- 非 AON 场景的 `power_switch_init` 行为不变（仍读 `system.yaml`）。

### D5 —— AON tasks（`aon_capture` 占位任务）

- 框架 `_parse_scenario` 要求 tasks 非空；AON 本次不发任何命令，新增轻量模块 `aon_capture`（`@register("aon_capture")`）：
  - **一次测试动作 = 等待/保活（不发任何串口命令），采集时长由参数 `capture_duration` 驱动**（由 task.duration 或 modules/aon.yaml 提供，默认 TODO-CONFIRM）；到点返回 PASS（如 "双串口采集完成"）。
  - 模块内不写 `for` 循环、不感知场景类型（ADR-007）；参数接口走 modules 配置。可支持外部 Ctrl+C 停止（Runner 现有中断语义）。
- `config/modules/aon.yaml` 存 `capture_duration` 等参数；`scenarios/aon.yaml` の tasks 声明 `- module: aon_capture`，duration 由 scenario 驱动。

### D6 —— 不影响现有链路

- 现有模块、Runner、Reporter、`serial_init`、现有场景 yaml、`system.yaml` 不改语义。
- `--scenario aon` 的日志/报告目录沿用现有「场景/日期/时间戳」规则，`main.py` 目录解析零改动。
- Windows 打包脚本递归复制 `ATS/config`，新增 yaml 自动进包；是否加 `run_aon.bat` 启动器 TODO-CONFIRM。

## Alternative

- **方案 B（未采纳）**：把 `uart0`/`uart2` 直接写进 `config/scenarios/aon.yaml` 的 `scenario` 段。实现略少一个文件，但把环境参数放进场景层，违反配置三层约定，且后续其它场景复用双串口能力时无法共享。
- **不采纳**：复用 `serial_init` 打开两个串口——`serial_init` 含探测/就绪/自检，会向 AON 串口发字节，违反「AON 本次不发任何命令」且影响现有行为。
- **不采纳**：新增独立 `AonUart` 驱动复制一套 SerialConsole——形成第二套串口协议栈，维护成本与行为漂移风险高。

## Impact

- 新增 `ATS/config/aon.yaml`、`ATS/config/scenarios/aon.yaml`、`ATS/config/modules/aon.yaml`、`ATS/drivers/aon_commands.py`、`ATS/modules/aon_capture.py`。
- 修改（加法式、默认行为不变）：`ATS/core/config.py`（读取 `aon.yaml` 的 loader）、`ATS/core/logger.py`（多日志通道/文件名）、`ATS/core/serial_console.py`（可选日志通道/文件名）、`ATS/core/scenario_manager.py`（新增 `aon_dual_serial_init` / `aon_dual_serial_close` 动作、AON power_switch 开关覆盖、场景契约校验）、`ATS/core/context.py`（注释登记 `aon_uart2` 等 key）。
- 离线单测新增：配置校验（必填/端口冲突/缺失）、双日志文件（AON→`uart0.log`+`uart2.log`，非 AON→`serial.log` 且不产生 AON 日志）、零 TX 断言（AON init 不向串口写字节）、power_switch AON 开关关闭时不探测、场景契约校验。
- Windows 打包脚本递归复制 `ATS/config`，新增 yaml 自动进包。

## Status

**Accepted（Document Agent 2026-12-25）**——方案 A 与 Q1~Q6 已由用户确认。
**已实施（Code Agent，devlog `20261225_1536`）+ 真机通过**：`config/aon.yaml`（`uart0`/`uart2` 均 2000000、`power_switch.enabled: false`）、`config/scenarios/aon.yaml`（prepare `aon_dual_serial_init`+`power_switch_init`；tasks `aon_capture` duration 60；cleanup `power_switch_close`+`aon_dual_serial_close`）、`config/modules/aon.yaml`（`capture_duration`）；`config.load_aon_config` + 契约校验；`logger` 多通道（`channel=` 参数，uart0→`uart0.log`、uart2→`uart2.log`，懒加载，`close_run_logs` 全关）；`SerialConsole` 可选 `log_channel`（默认 `"serial"` 逐字不变）；`aon_dual_serial_init` 只 open 两串口（零 TX、失败回滚）；`aon_capture` 采集（后续 ADR-024 加存活判据）；`drivers/aon_commands.py` 预留 `mentrace` 常量（ADR-025 起改为 yaml 配置）；AON `power_switch.enabled: false` 覆盖 `system.yaml`（不探测），启用时候选排除 uart0/uart2。离线 20 新测 OK（`tests/test_aon_dual_uart.py`），`discover` 216 仅 1 既有基线失败（`test_x0_sentinel` x0_cam photo 6≠8）。**真机通过**（`logs/aon/20261225/20261225_155825` 零 TX 双日志 PASS；`logs/aon/20261225/20261225_163035` 含 ADR-024 liveness PASS）。**口径修订**：ADR-024 加存活判据；ADR-025 起采集期可按配置定时向 uart0 发 `memtrace`（init 仍零 TX；uart2 始终零 TX）。任务单 [code_task_aon双串口模式.md](../03_development/archive/code_task_aon双串口模式.md)。

**仍待确认 / 观察（低优先）**：
- `aon_capture` 默认 `capture_duration` 60s（TODO-CONFIRM，可配）。
- `upload.artifacts` 是否追加 `uart0.log`/`uart2.log`（本次不改）。
- AON 场景下 `init_logger` 仍创建空 `serial.log`（既有 `init_logger` 固定打开；AON 仅写 `uart0.log`/`uart2.log`）——是否接受空 `serial.log` 待用户确认。
- AON `power_switch` 显式端口分支（`system.yaml power_switch.port` 非 auto）未做「不得等于 uart0/uart2」校验，未来启用时需补。

## 关联

- [ADR-005](ADR-005-配置三层与Scenario层.md)：配置三层与 Scenario 层。
- [ADR-007](ADR-007-模块红线.md)：模块红线（一次测试动作 + 参数接口；循环由 Scenario/Runner 驱动）。
- [ADR-011](ADR-011-串口协议集中化.md)：协议与判据分离（`aon_commands.py` 唯一来源；后续 uart0 定时 `mentrace` 等协议常量也落此处）。
- [ADR-013](ADR-013-串口探测指纹按场景分派.md)：指纹集按场景分派（如需 AON 指纹集，沿用该机制并保留 `default` 逐字不变）。
- [ADR-015](ADR-015-串口上下电控制模块.md)：power_switch 能力（AON 复用，本次不启用）。
