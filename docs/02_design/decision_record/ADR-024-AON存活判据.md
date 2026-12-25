# ADR-024：AON 双串口存活判据（可配置模式串 + 超时判死机）

## Background

- 前置：ADR-023 已实施 AON 双串口模式——`aon_dual_serial_init` 同时打开 `uart0`/`uart2`（零 TX），`aon_capture` 目前只按 `capture_duration` 保活到点 PASS，**无存活判定**。
- 新增需求（用户 2026-12-25）：AON 场景增加**存活判据**——持续检测两个串口的关键标志串，**超过配置时间未收到即判定死机**；两条判定语句**不得写死**，必须放配置文件（后续可能更换）。
  - uart0 判据：`Capture completed successfully.`
  - uart2 判据：`AON send cmd: ch2=0xa5c00401 (cmd=4 param=1)`
- 真机基线（[test_report_20261225_AON双串口基线观测.md](../../04_testing/test_report_20261225_AON双串口基线观测.md)，`logs/aon/20261225/20261225_155825`，60s）：
  - uart0 `Capture completed successfully.` 命中 13 次，间隔 2.78~3.41s（均 2.92s），首次命中在模块开始后 **23.6s**；
  - uart2 `AON send cmd: ch2=0xa5c00401 (cmd=4 param=1)` 命中 13 次，间隔 1.56~4.21s（均 2.81s），首次命中 **23.6s**；
  - 两串均出现**跨 chunk 切行**（uart0 1 次、uart2 2 次）→ 判据匹配必须跨 chunk 拼接，不能只按单行。
- **与 ADR-011 的冲突（显式例外）**：ADR-011 规定「判据/协议串留 `drivers/*_commands.py`，不进 yaml」。本需求明确要求「判据串放配置文件，可更换、不写死」，属**用户拍板的 AON 专属例外**（详见 Decision D3 / Alternative）。

## Problem

1. 如何判定两个串口「存活/死机」？判据串与超时如何配置化且可更换？
2. 起始静默（首次命中前约 23.6s）如何处理，避免启动即误判死机？
3. 跨 chunk 切行时判据匹配如何避免漏检？

## Decision

### D1 —— 配置位置（`config/modules/aon.yaml`，模块参数层）

```yaml
# AON 采集模块参数（ADR-023 / ADR-024）
capture_duration: 60          # 采集总时长（秒）
liveness:
  startup_grace_s: 30         # 起始静默容忍（模块开始起算，期间不计超时）；TODO-CONFIRM
  timeout_s: 10               # 上一次命中后超过该秒数未再命中 → 判该串口死机；TODO-CONFIRM
  uart0_pattern: "Capture completed successfully."              # 字面串（非正则）
  uart2_pattern: "AON send cmd: ch2=0xa5c00401 (cmd=4 param=1)" # 字面串（非正则）
```

- 判据串与超时**全部放 yaml**（用户要求，可随固件版本更换，不改代码）；`liveness` 未配置时**不启用存活判据**（退化为 ADR-023 原保活行为，向后兼容）。
- `*_pattern` 按**字面串**匹配（内部 `re.escape`），不是正则——避免 `(cmd=4 param=1)` 这类括号被当正则分组；如需正则另行约定（TODO-CONFIRM）。

### D2 —— 存活判定语义

- `aon_capture` 用 `ctx.console.add_listener(...)`（uart0）与 `ctx.aon_uart2.add_listener(...)`（uart2）订阅原始 RX；**仍零 TX**；listener 回调中只做匹配与记录时间戳（不做 IO/阻塞，复用 ADR-016 红线）。
- 匹配**跨 chunk 拼接**：每通道维护滚动尾串（保留 `len(pattern)-1` 字符），对 `tail + chunk` 做字面串查找，命中即更新该通道 `last_hit`（单调时钟）。`Capture completed successfully.` 与 uart2 判据真机均出现过跨 chunk 切行。
- 超时判定：`aon_capture` 等待循环每秒检查——
  - 在 `startup_grace_s` 内不判超时（首次命中前）；
  - 之后某通道 `now - max(last_hit, start+startup_grace_s) > timeout_s` → **判定该串口死机**（首次超时即返回 **FAIL**，message 含通道/超时/判据串；默认提前结束模块，不等到 `capture_duration`）——
  - 若到达 `capture_duration` 前两通道均未超时 → **PASS**（detail 记录两通道命中次数）。
- 判定默认 `timeout_s: 10`（基线最大间隔 4.21s，留余量；**未真机验证**，TODO-CONFIRM）；`startup_grace_s: 30`（基线首次命中 23.6s）。
- 模块 teardown/结束**移除 listener**（防泄漏/重复计数）。

### D3 —— 对 ADR-011 的显式例外

- 本条判据串**按用户要求放 yaml**（`config/modules/aon.yaml`），**不**进 `drivers/aon_commands.py`；这是 AON 的**显式例外**，其它模块仍遵守 ADR-011（协议串留 `*_commands.py`）。
- `drivers/aon_commands.py` 只保留与 yaml 无关的预留常量（`AON_MENTRACE_COMMAND`）与注释，并注明「判据串以 `config/modules/aon.yaml` 为准（ADR-024 例外）」。

## Alternative

- **按 ADR-011 放 `aon_commands.py`、yaml 只放切换键（如 `liveness: true`）**：与既有架构一致，但用户明确要求「判据语句放配置、可更换」，故不采纳（记录为冲突，用户 2026-12-25 明确选配置化）。
- **单通道超时后继续等到 `capture_duration` 再 FAIL**：便于收集完整日志；但与「判定为死机」的即时报错语义不符，默认不采纳（`on_timeout` 可配，TODO-CONFIRM）。
- **per-channel `timeout_s`（uart0/uart2 各自独立）**：更灵活；当前统一值 + 可后续扩展，先按共用 `timeout_s`（TODO-CONFIRM 是否拆分）。
- **只按单行匹配**：真机已证跨 chunk 切行会漏检，否决。

## Impact

- 修改：`ATS/config/modules/aon.yaml`（新增 `liveness.*`）；`ATS/modules/aon_capture.py`（listener 订阅 + 跨 chunk 匹配 + 超时判 FAIL + teardown 移除）；`ATS/drivers/aon_commands.py`（注释注明判据串例外位置）；离线测试 `tests/test_aon_dual_uart.py` 增补用例。
- 不改：`SerialConsole`、`logger`、`scenario_manager`、其它模块/场景；AON 仍零 TX。
- 文档：`module_design.md`（aon_capture 判据）、`interface_spec.md`（modules/aon.yaml 字段）、`data_flow.md`、handoff 同步。

## Status

**Accepted（Document Agent 2026-12-25）**——用户需求已明确。
**已实施（Code Agent，devlog `20261225_1629`）**：`config/modules/aon.yaml` 增 `liveness.*`（`startup_grace_s: 30` / `timeout_s: 10` / 两条 `*_pattern`）；`modules/aon_capture.py` 重写为 `_ChannelWatch`（listener 订阅 + 跨 chunk 尾串拼接 + 字面匹配 + `last_hit`）+ `_monitor` 超时立即 FAIL + `finally`/`teardown` 移除 listener；`liveness` 缺省退化纯保活；非法配置 ERROR；零 TX。离线 31 测 OK（`tests/test_aon_dual_uart.py`），`discover` 227 仅 1 既有基线失败（x0_cam photo 6≠8）。**真机已验证通过**（`logs/aon/20261225/20261225_163035`：PASS，uart0 命中 20 / uart2 命中 19，零 TX、双日志落盘）。任务单 [code_task_aon存活判据.md](../03_development/archive/code_task_aon存活判据.md)。
**口径修订（ADR-025）**：原「零 TX」修订为「init 零 TX + 采集期唯一允许的 uart0 定时 memtrace」；liveness 判据不变。

**TODO-CONFIRM（低优先，不在本次阻塞）**：
1. `timeout_s` / `startup_grace_s` 终值（当前 10s / 30s；真机通过后可再校准）。
2. 超时后是否立即 FAIL 结束模块（当前默认：是）。
3. `uart0`/`uart2` 是否共用同一 `timeout_s`（当前共用）。
4. 判据串是否一律按字面串（当前是）；是否需要正则模式。
5. 是否将 `uart0.log`/`uart2.log` 加入 `system.yaml upload.artifacts`（沿用 ADR-023 TODO）。

## 关联

- [ADR-011](ADR-011-串口协议集中化.md)：协议/判据集中化——本 ADR 为 AON 判据串配置化的**显式例外**。
- [ADR-014](ADR-014-检测关键字符串集中化与配置选择.md)：`detect_strings` 选择键范式（对照：本次直接配置判据串）。
- [ADR-023](ADR-023-AON双串口模式.md)：AON 双串口模式（本 ADR 的前置）。
- [ADR-016](ADR-016-板卡健康监测与可插拔恢复机制.md)：listener 回调禁止阻塞的红线（沿用）。
