# Code Agent 任务单：AON 存活判据

> 由 **Document Agent** 出具（2026-12-25），交 **Code Agent** 执行。
> 决策依据：[ADR-024](../02_design/decision_record/ADR-024-AON存活判据.md)（Accepted）。
> 前置：[ADR-023](../02_design/decision_record/ADR-023-AON双串口模式.md)（已实施）。
> 基线证据：[test_report_20261225_AON双串口基线观测.md](../04_testing/test_report_20261225_AON双串口基线观测.md)。
> 变更级别：**Level 2**（`aon_capture` 模块内部 + `config/modules/aon.yaml` 配置；不改 core）。
> 作用分支：`apoll_vx100_utest`。

---

## 1. 目标（一句话）

`aon_capture` 在 AON 双串口采集期间，按**配置文件中的两条判据串**持续检测存活；某串口超过配置时间未收到判据串 → 判定该串口死机（FAIL）。判据串与超时**不写死**、放 `config/modules/aon.yaml`；仍保持零 TX。

## 2. 已确认口径（用户 2026-12-25）

| # | 口径 | 定案 |
|---|------|------|
| P1 | uart0 判据串 | `Capture completed successfully.` |
| P2 | uart2 判据串 | `AON send cmd: ch2=0xa5c00401 (cmd=4 param=1)` |
| P3 | 判定 | 超过配置时间没有收到该串 → 判定「死机」（该串口 FAIL） |
| P4 | 配置化 | 两条判据串 + 超时**放配置文件**（`config/modules/aon.yaml`），不得写死在代码；后续可能更换 |
| P5 | 零 TX | 仍不发送任何串口命令 |

## 3. 改动锚点

### 3.1 `ATS/config/modules/aon.yaml`

```yaml
# AON 采集模块参数（ADR-023 / ADR-024）
capture_duration: 60          # 采集总时长（秒）
liveness:
  startup_grace_s: 30         # 模块开始后起始静默容忍（秒），期间不判超时；TODO-CONFIRM
  timeout_s: 10               # 上次命中后超过该秒数未再命中 → 判该串口死机；TODO-CONFIRM
  uart0_pattern: "Capture completed successfully."                  # 字面串（按字面匹配，非正则）
  uart2_pattern: "AON send cmd: ch2=0xa5c00401 (cmd=4 param=1)"    # 字面串（注意括号按字面）
```

- `liveness` 缺省/未配置 → 不启用存活判据（退化 ADR-023 原有保活行为，向后兼容）。
- 配置值可为空字符串 → 视为未配置（该通道不判）。`timeout_s`/`startup_grace_s` 缺失用代码缺省常量（10 / 30，集中放 `aon_capture.py` 顶部常量或 `aon_commands.py`，**数值不散落**）。

### 3.2 `ATS/modules/aon_capture.py`

- 新增 listener 订阅：
  - `ctx.console.add_listener(cb_uart0)`、`ctx.aon_uart2.add_listener(cb_uart2)`（`ctx.aon_uart2` 可能为 None → 降级 warn，不崩）；
  - 回调只做：`tail + text` 中字面串查找（`re.escape` 或 `str.find`）、命中则更新该通道 `last_hit = time.monotonic()`、记录命中次数；**不阻塞、不做 IO**（沿用 ADR-016 红线）。
- **跨 chunk 拼接**：每通道保留 `len(pattern)-1` 字符尾串；真机两串均出现跨 chunk 切行（见基线报告），单行匹配会漏检。
- 等待循环（替换现有纯 sleep 循环，仍按 1s 粒度，Ctrl+C 可中断）：
  - `start` 记录模块开始时刻；`deadline = start + capture_duration`；
  - 每秒检查每通道：`now - max(last_hit, start + startup_grace_s) > timeout_s` → 返回 **FAIL**（`TestResult` message 含通道名、超时秒数、判据串片段；detail 可含 已命中次数/最后命中时间）；
  - 默认**首次超时即 FAIL、提前结束模块**（不等 `capture_duration`，TODO-CONFIRM）；
  - 到 `capture_duration` 两通道均未超时 → **PASS**，detail 记录两通道命中次数（如 `uart0 命中 13 次 / uart2 命中 13 次`）；
  - 若某通道**从未命中**且在 `startup_grace_s + timeout_s` 内仍无命中 → 同样 FAIL（死机）。
- `teardown`（或 `finally`）：**移除两个 listener**（防泄漏/重复计数）；模块内不写 `for` 遍历场景（ADR-007）；不调用任何发送方法（零 TX 保持）。
- 任何配置/参数解析失败（如 `timeout_s` 非正数）→ `TestResult` ERROR/FAIL 明确报错，不静默。

### 3.3 `ATS/drivers/aon_commands.py`

- 仅更新 docstring/注释：说明 AON 存活判据串按 ADR-024 放 `config/modules/aon.yaml`（ADR-011 显式例外）；`AON_MENTRACE_COMMAND` 预留不变。

### 3.4 离线测试（增补 `tests/test_aon_dual_uart.py` 或新测试文件）

1. 判据命中：向 listener 喂含 uart0/uart2 判据串的 chunk → 不 FAIL；到点 PASS，detail 含命中次数。
2. 超时判死机：`startup_grace_s=0, timeout_s=0.5, capture_duration=3`，只喂 uart0 不喂 uart2 → 约 0.5s 后 FAIL（message 含 uart2/判据串）。
3. 起始静默：`startup_grace_s=1, timeout_s=0.5`，先等 0.8s 再喂 → 不误判。
4. 跨 chunk 切行：把 `Capture completed successfully.` 拆成两半分两次喂 → 仍识别命中；uart2 判据拆成 3 段 → 仍命中。
5. 配置化：改 `uart0_pattern` 为新串后，旧串不再命中、新串命中（证明未写死）。
6. 括号按字面：uart2 pattern 整体作为字面串匹配（不是正则分组）。
7. 零 TX：`aon_capture` 期间 console 发送方法调用次数 == 0（沿用现有测试断言）；teardown 后 listener 已移除。
8. 缺省 `liveness` 不配置 → 行为与 ADR-023 原版一致（到点 PASS）。

## 4. 验收标准（离线）

1. `python -m unittest discover -s tests` 全过（仅允许既有基线失败 `test_x0_sentinel` x0_cam photo 6≠8）。
2. `python -m ATS.main --scenario aon --dry-run` exit 0。
3. `grep -rn "Capture completed successfully\|AON send cmd: ch2" ATS/modules/aon_capture.py ATS/core ATS/drivers` → **0 命中**（判据串只出现在 `config/modules/aon.yaml`，不写死进代码；测试文件除外）。
4. 不修改 `ATS/core/*`（除注释以外零改动）、其它模块/场景。
5. 真机（另案）：跑 `--scenario aon`，确认正常时 PASS；人为制造某串静默超时 → FAIL 且 message 指出通道。

## 5. 明确不做（红线）

- ❌ 不在代码中写死两条判据串（只能读 config）。
- ❌ 不向任何串口发送字节（零 TX 保持）；不在 listener 中阻塞/IO。
- ❌ 不新增第二套串口协议栈；不改 `SerialConsole`/`logger` 行为。
- ❌ 不改其它模块/场景/`system.yaml`。
- ❌ 不修改 `docs/01_architecture/`、`02_design/`、`05_handoff/`（Document Agent 负责同步；本任务单/ADR 除外）。

## 6. 交付要求

1. 新建 `docs/03_development/devlog/<YYYYMMDD>_<HHMM>_aon存活判据.md`（Change/Files/Reason/Verification/Known limitation），更新 `docs/03_development/devlog/README.md` 索引。
2. devlog 列出最终配置键值（`liveness.*`）、超时判定逻辑、跨 chunk 处理方式、离线测试结果、真机验证状态与剩余 TODO（timeout/grace 取值、超时后是否立即 FAIL、是否拆 per-channel）。
