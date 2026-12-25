# ADR-025：AON uart0 定时发送 memtrace（每 30s）

## Background

- 前置：ADR-023（AON 双串口同开 + `uart0.log`/`uart2.log`）与 ADR-024（`aon_capture` 存活判据 listener）均已实施并真机验证通过（`logs/aon/20261225/20261225_163035`：PASS，uart0 命中 20 / uart2 命中 19）。
- 新增需求（用户 2026-12-25）：**增加定时任务，每隔 30s 向 uart0 发送一次 `memtrace`**。
  - 此前的预留形态（ADR-023 Q1）：「后续每隔固定时间向 uart0 发送 `mentrace`」——本次**正式实施**定时发送；**命令拼写以用户最新口述 `memtrace` 为准**（旧文档/常量 `AON_MENTRACE_COMMAND = "mentrace"` 为占位，见 TODO-CONFIRM 1）。
- 现状约束（源码核对）：
  - `uart0` = `ctx.console`（`SerialConsole`，`aon_dual_serial_init` 打开，`log_channel="uart0"`）；`ctx.aon_uart2` 为仅采集串口。
  - `SerialConsole.send_raw(data)` 裸写字节并 `logger.log_serial_raw("TX>", data, channel=self._log_channel)` → 会记入 `uart0.log`；`_write_safe` 走分片 + 哨兵路径（不适合定时短命令，无业务注意义）。
  - `aon_capture` 目前是 `run()` 内 `_monitor` 等待循环（ADR-024），模块 `duration_key="capture_duration"`，`liveness` 判定。模块内禁止 `for` 遍历场景（ADR-007），但**模块内定时器/等待循环属实现细节**（ADR-024 已有等待循环）。
  - 此前已声明「零 TX」的红线（ADR-023/024）需**明确修订为「AON 唯一允许的 TX 是 uart0 定时 memtrace」**；uart2 仍零 TX；不再发送其它任何探测/自检/回车。

## Problem

1. 「每隔 30s 向 uart0 发 memtrace」放在哪（模块/动作/新模块）？与 `aon_capture` 现有等待循环如何共存？
2. 发送内容、间隔、首次时机、结束时机如何配置化（不写死）？
3. 发送是否记入 `uart0.log`（TX 行）？是否需要回显/期望判据（不应以此判 FAIL，否则与 ADR-024 liveness 判据混淆）？
4. 定时发送与 ADR-024 的「零 TX」表述冲突如何处理（修订口径）。

## Decision

### D1 —— 归属与实现位置（`aon_capture` 内定时，配置化）

- **在 `aon_capture.run()` 的等待循环内定时发送**（与 `_monitor` 同循环，避免引入线程/新调度器；不新建模块、不改 Runner/Scenario）。
  - 理由：`aon_capture` 已是 AON 唯一 task（`capture_duration` 驱动）；发送是「任务内定时动作」而非独立测试项（不满足「一次测试动作 + 参数接口」的新模块边界）；且需与 liveness 等待循环共用 duration 边界。
  - **不新增第二套线程/定时器**：在现有 `_monitor` / `_wait` 循环每轮（1s 粒度）检查是否到期 → 调 `self._send_memtrace(uart0_console)`；不阻塞 listener 回调（listener 仍只做匹配，ADR-016 红线不变）。
  - 无 `liveness`（退化纯保活）路径的 `_wait` 循环**同样**支持定时发送（与是否启用存活判据解耦）。
- `uart0` 通道取 `ctx.console`（== `console` 参数）；若 `None` → warn 跳过发送，不崩。

### D2 —— 配置化（`config/modules/aon.yaml`，不写死）

```yaml
memtrace:
  enabled: true              # 是否定时发送（false / 缺省 → 不发，保持旧零 TX 行为）
  interval_s: 30             # 发送间隔（秒）；TODO-CONFIRM
  command: "memtrace"        # 发送内容（字面串；TODO-CONFIRM 拼写：memtrace vs mentrace）
  first_delay_s: 0           # 首次发送相对模块开始/上次发送的延时（秒）；0=立即发一次；TODO-CONFIRM
```

- 命令/间隔/开关**放 yaml**（与 ADR-024 `liveness.*` 同一「AON 配置化例外」口径；不写进代码、不写进 `aon_commands.py`——此处与 ADR-011 的例外**沿用 ADR-024 D3**；`aon_commands.py` 的 `AON_MENTRACE_COMMAND` 仅保留作**缺省/占位**，运行时以 yaml 为准）。
- 缺省行为（yaml 缺 `memtrace` 段 / `enabled: false`）→ **不发**（向后兼容，保持「纯零 TX」旧路径）。
- 发送实现用 `console.send_raw(f"{cmd}\n")`（裸写 + 换行；记 TX 入 `uart0.log`）；**不**用 `exec_sync`/`exec_async`（不设 expect、不等回显、不判 FAIL）——发送是「保活/唤醒 uart0」而非业务测试命令，避免把板子回显当判据（哨兵 ≠ 业务完成红线）。
- 非法配置（`interval_s<=0`、`command` 空串）→ `TestResult ERROR`（明确报错，不静默）。

### D3 —— 发送时机与生命周期

- 定时器以 `time.monotonic()` 计算：`next_send = start + max(0, first_delay_s)`；每次发送后 `next_send += interval_s`；超过 `capture_duration` 不再发。
- 每次发送记录日志：`logger.info(f"aon_capture: TX uart0 定时发送 memtrace 第 {n} 次（间隔 {interval_s}s）")`；累计发送次数进最终 `TestResult.detail`（PASS 分支 detail 增「memtrace 发送 N 次」；FAIL 超时分支 detail 也记录已发次数）。
- 模块结束/teardown 停止定时（循环退出自然停止）；不发「停止」命令。
- 首次发送默认 `first_delay_s: 0`（模块开始即发一次；之后每 30s）——TODO-CONFIRM（可改 30 即首压在 30s）。
- **与 ADR-024 liveness 的关系**：定时发送**不作为存活判据**（不因为发了或未发 memtrace 改变 FAIL），liveness 只看配置的 `uart0_pattern`/`uart2_pattern` 命中；`memtrace` 发送本身失败（串口异常）→ 仅 warn 留痕，不直接判 FAIL（死机由 liveness 判）。
- `uart0.log` 会新增 `TX> memtrace` 行；`uart2.log` 不变（仍零 TX）。`serial.log` 仍空。

### D4 —— 对「零 TX」口径的修订（ADR-023/024）

- ADR-023/024 的「AON 本次全程零 TX」**修订为**：「AON 启动/init 零 TX（无探测/就绪/自检）；采集期**唯一允许的 TX** 是 `memtrace.enabled: true` 时向 uart0 每 `interval_s` 发 `command`（默认 `memtrace`）；uart2 始终零 TX；缺省 `memtrace` 未配置时仍保持全程零 TX。」
- 仅改文档口径，不改已实施的 `aon_dual_serial_init`（仍零 TX）与 liveness 匹配行为。

## Alternative

- **新建独立模块 `aon_memtrace`**：与 `aon_capture` 并行跑定时发送——需要 scenario loop/多 task 编排、定时独立于采集时长；改动面大（Runner/场景/模块契约），且用户只要求「在采集基础上增加定时发送」。不采纳。
- **放到 `aon_dual_serial_init`（prepare 阶段）**：prepare 动作只做一次性初始化，不适合循环定时（生命周期非 tasks 时长）。不采纳。
- **用 `SerialConsole.exec_sync`/`exec_async` 发**：会引入哨兵/expect 判据语义（哨兵 ≠ 业务完成，红线），且 `exec_*` 是阻塞调用（不能在 monitor 循环/listener 中调用）。不采纳；用 `send_raw`。
- **命令写死在代码（`aon_commands.py` 常量）**：与用户「配置化、后续可能更换」的要求（沿用 ADR-024 口径）冲突。不采纳——配置化，代码只留缺省常量。

## Impact

- 修改：`ATS/config/modules/aon.yaml`（新增 `memtrace.{enabled,interval_s,command,first_delay_s}`）；`ATS/modules/aon_capture.py`（等待/monitor 循环内到期发送 + 次数统计 + 非法配置 ERROR；`_send_memtrace`）；`ATS/drivers/aon_commands.py`（注释/缺省常量更新，注明拼写以 yaml 为准）；`tests/test_aon_dual_uart.py` 增补用例。
- 不改：`SerialConsole`、`logger`、`scenario_manager`、`runner`、其余模块/场景、`uart2` 行为；`aon_dual_serial_init` 仍零 TX。
- 文档：`module_design.md`（aon_capture 增「定时上行」）、`interface_spec.md`（modules/aon.yaml 新段）、`data_flow.md`（uart0 TX 流）、ADR-023/024「零 TX」口径修订注记、handoff。

## Status

**Accepted（Document Agent 2026-12-25）**——用户需求已明确。
**已实施（Code Agent，devlog `20261225_1648`）+ 真机验证通过（用户 2026-12-25 确认）**：`config/modules/aon.yaml` 增 `memtrace.{enabled:true, interval_s:30, command:"memtrace", first_delay_s:0}`（缺省/false → 不发）；`modules/aon_capture.py` 增 `_MemtraceScheduler`（模块内定时、不新建线程；`_monitor` 与退化 `_wait` 两循环接入）→ 到期 `uart0_console.send_raw(f"{command}\n")`（仅 uart0，自动记 `TX>` 入 `uart0.log`）；发送异常仅 warn 不 FAIL（不作判据）；非法配置 ERROR；PASS/FAIL detail 追加「memtrace 发送 N 次」；`drivers/aon_commands.py` 加缺省常量 `AON_MEMTRACE_*` + 注释。离线 41 测 OK（`tests/test_aon_dual_uart.py`），`discover` 237 仅 1 既有基线失败（x0_cam photo 6≠8）；`--scenario aon --dry-run` exit 0；未改 `ATS/core/*`。

**真机验证通过**（[test_report_20261225_AON定时memtrace与长跑验证.md](../../04_testing/test_report_20261225_AON定时memtrace与长跑验证.md)）：
- 60s 短跑（`logs/aon/20261225/20261225_164951`）：`TX> memtrace` ×2（间隔 30.06s）、uart2 `TX>` 0 条、PASS（uart0 命中 19 / uart2 命中 18，detail 含「memtrace 发送 2 次」）。
- 2611s 长跑（`logs/aon/20261225/20261225_165153`）：memtrace 发送 **88 次**（间隔 29.92~30.05s），uart2 `TX>` 0；17:35:18 固件 `jpegenc` 线程 `RV_Backtrace` 崩溃 → 17:35:25 liveness 判超时 FAIL（10.1s 未命中，累计命中 818）→ 证明定时发送与存活判据均按设计工作；崩溃属固件问题（记录 known_issue）。

任务单 [code_task_aon_memtrace.md](../03_development/archive/code_task_aon_memtrace.md)。

**遗留（未阻塞，均不影响已验证功能）**：
1. **命令拼写**：yaml 默认 `memtrace`（旧占位 `AON_MENTRACE_COMMAND="mentrace"` 保留常量）；真机已按 `memtrace` 跑通；改拼写只改 yaml `command`，代码零改动。
2. **首次发送时机**：`first_delay_s: 0`（模块开始立即发一次，之后每 30s）——已真机验证。
3. **间隔 30s 终值**（已真机验证 29.92~30.05s 稳定）；`capture_duration: 60` 时发 0s/30s 共 2 次（60s 边界不发）。
4. **回显校验**：不等回显、不设 expect、不作判据；发送异常仅 warn。
5. `memtrace.enabled` yaml 显式 `true`；缺键/缺段 → 不发（旧零 TX 路径）。

## 关联

- [ADR-023](ADR-023-AON双串口模式.md)：AON 双串口模式（前置）；本 ADR 修订其「零 TX」口径。
- [ADR-024](ADR-024-AON存活判据.md)：AON 存活判据（listener 匹配）；本次定时发送与 liveness 解耦（发送不作为判据）。
- [ADR-011](ADR-011-串口协议集中化.md)：协议集中化——AON 配置化例外的延续（沿用 ADR-024 D3，不扩大例外范围）。
- [ADR-015](ADR-015-串口上下电控制模块.md)：power_switch 本次仍不启用。
- [ADR-016](ADR-016-板卡健康监测与可插拔恢复机制.md)：listener 回调禁阻塞红线（发送在等待循环内，不在 listener 回调中）。
