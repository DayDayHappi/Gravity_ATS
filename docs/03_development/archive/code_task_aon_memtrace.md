# Code Agent 任务单：AON uart0 定时发送 memtrace

> 由 **Document Agent** 出具（2026-12-25），交 **Code Agent** 执行。
> 决策依据：[ADR-025](../02_design/decision_record/ADR-025-AON定时发送memtrace.md)（Accepted）。
> 前置：[ADR-023](../02_design/decision_record/ADR-023-AON双串口模式.md)、[ADR-024](../02_design/decision_record/ADR-024-AON存活判据.md)（均已实施·真机通过）。
> 变更级别：**Level 2**（`aon_capture` 模块内部 + `config/modules/aon.yaml`；不改 core/Runner）。
> 作用分支：`apoll_vx100_utest`。

---

## 1. 目标（一句话）

AON 采集期间，**每隔 30s 向 uart0 发送一次 `memtrace`**（定时任务）；命令/间隔/开关**放 `config/modules/aon.yaml`**（不写死，可更换）；uart2 仍零 TX；不影响 ADR-024 存活判据与其它场景。

## 2. 已确认口径（用户 2026-12-25）

| # | 口径 | 定案 |
|---|------|------|
| M1 | 发送目标 | `uart0` = `ctx.console`（AON 主控台） |
| M2 | 发送内容 | 用户口述为 **`memtrace`**（旧占位为 `mentrace`，**默认以 `memtrace` 写入 yaml**，TODO-CONFIRM） |
| M3 | 间隔 | **30s**（`memtrace.interval_s: 30`，可配） |
| M4 | 配置化 | 命令/间隔/开关放 `config/modules/aon.yaml`，**不得写死在代码** |
| M5 | 其它 | uart2 仍零 TX；不动 liveness 判据；不动其它场景/模块 |

## 3. 改动锚点

### 3.1 `ATS/config/modules/aon.yaml`

```yaml
# AON 采集模块参数（ADR-023 / ADR-024 / ADR-025）
capture_duration: 60          # 采集总时长（秒）
liveness:                     # 存活判据（ADR-024；缺省/判据串空 → 退化为纯保活）
  startup_grace_s: 30
  timeout_s: 10
  uart0_pattern: "Capture completed successfully."
  uart2_pattern: "AON send cmd: ch2=0xa5c00401 (cmd=4 param=1)"
memtrace:                     # uart0 定时上行（ADR-025；缺省/未配置 → 不发）
  enabled: true
  interval_s: 30              # 发送间隔（秒）
  command: "memtrace"         # 发送内容（字面串；TODO-CONFIRM memtrace vs mentrace）
  first_delay_s: 0            # 首次发送相对模块开始的延时（0=立即发一次，之后每 interval_s）
```

- **未配置 `memtrace` 段或 `enabled: false` → 不发**（保持旧零 TX 路径，向后兼容）。

### 3.2 `ATS/modules/aon_capture.py`

- 解析 `memtrace` 配置：`enabled`、`interval_s`、`command`、`first_delay_s`。
  - 非法（`enabled: true` 但 `interval_s<=0` / `command` 空 / 非数值）→ `TestResult ERROR`（明确报错，不静默）。
  - 缺省常量集中模块顶部：`DEFAULT_MEMTRACE_INTERVAL_S = 30.0`、`DEFAULT_MEMTRACE_FIRST_DELAY_S = 0.0`、`DEFAULT_MEMTRACE_COMMAND = "memtrace"`（仅 yaml 缺键时用；**运行时以 yaml 为准**）。
- 发送时机：`start = time.monotonic()`；`next_send = start + max(0, first_delay_s)`；循环（`_monitor` 与退化 `_wait` **两条路径都接入**）每轮检查 `now >= next_send`：
  - 调 `self._send_memtrace(uart0_console)`；`next_send += interval_s`；`send_count += 1`；
  - 只发到 `capture_duration` 前（`now < deadline`）；`uart0_console is None` → warn 跳过。
- `_send_memtrace(console)`：
  - `console.send_raw(f"{command}\n")`（裸写，记 TX 入 `uart0.log`；**不用** `exec_sync`/`exec_async`，不等回显、不判 FAIL）；
  - 异常 → warn 留痕（不直接 FAIL，死机由 liveness 判）；
  - 每次发送 `logger.info(f"aon_capture: TX uart0 定时发送 {command!r} 第 {n} 次（间隔 {interval_s}s）")`。
- 统计与 detail：PASS 分支 detail 追加 `memtrace 发送 N 次`；超时 FAIL 分支 detail 也带已发送次数。**不得**把发送动作/次数变成 PASS/FAIL 的判据（判定仍只看 ADR-024 liveness）。
- 不得在 listener 回调里发送（listener 只匹配；发送在等待循环线程里按时间点触发）。
- 模块内不写 `for` 遍历场景/模块（ADR-007）；不新建线程/定时器（复用现有等待循环）。
- teardown/结束：循环退出即停；不发停止命令。

### 3.3 `ATS/drivers/aon_commands.py`

- 保留缺省占位常量（建议 `AON_MEMTRACE_COMMAND_DEFAULT = "memtrace"`，或保留旧名 + 注释）；**docstring 注明**：AON 定时发送命令/间隔/开关与 liveness 判据串一样放 `config/modules/aon.yaml`（ADR-024/025 配置化例外，不扩大范围）；命令拼写以 yaml 为准（TODO-CONFIRM）。

### 3.4 离线测试（增补 `tests/test_aon_dual_uart.py`）

1. 定时发送：`memtrace.enabled: true, interval_s: 0.2, first_delay_s: 0, command: "memtrace", capture_duration: 0.7` + fake console 记录 `send_raw` → 发送 ≥2 次（约 0/0.2/0.4/0.6），每次内容 == `b"memtrace\n"`（或 str，按 send_raw 约定）；发送次数进 detail。
2. 首次时机：`first_delay_s: 0.3, interval_s: 0.2, duration: 0.6` → 首次约在 0.3s（不是 0）。
3. 开关关：`enabled: false` / 缺 `memtrace` 段 → **0 次发送**（旧零 TX 行为）。
4. 只发 uart0：`ctx.aon_uart2` 的 fake console `send_raw` 调用 == 0（uart2 零 TX）。
5. 配置化：改 `command: "memtrace_v2"` → 发送内容随之变（证明未写死）；改 `interval_s` 影响次数。
6. 非法配置：`enabled: true, interval_s: 0` → `ERROR`（不抛异常崩）。
7. 不判据化：即使 `send_raw` 抛异常 → 仅 warn，不因此 FAIL（liveness 仍决定结论）；liveness 超时 FAIL 仍按 ADR-024 行为（detail 带已发次数）。
8. 与 liveness 共存：启用 liveness 且命中正常时，PASS detail 同时含两通道命中次数与 memtrace 发送次数；`uart0.log` 中出现 `TX> memtrace`（用真实 logger 临时目录验证 TX 行可落盘）。
9. 零 TX 路径回归：`memtrace` 未配置 + `liveness` 未配置 → 纯保活且零 TX（与原 ADR-023 行为逐字一致）。
10. `uart2.log` 无 TX 行（TX 只去 uart0.log）。

## 4. 验收标准（离线）

1. `python -m unittest discover -s tests` 全过（只允许既有基线失败 `test_x0_sentinel` x0_cam photo 6≠8）。
2. `python -m ATS.main --scenario aon --dry-run` exit 0。
3. `grep -rn "memtrace" ATS/modules/aon_capture.py` → 仅允许缺省常量/注释命中（不得在业务逻辑内硬编码命令串，运行时读 yaml）。
4. 其它场景/模块零改动；`SerialConsole`/`logger`/`runner` 不改。
5. 真机（另案）：跑 `--scenario aon`，`uart0.log` 每 ~30s 出现一条 `TX> memtrace`；板子收到后可能回显（不判 FAIL）；`uart2.log` 无新增 TX；存活判据结论不变；PASS detail 含发送次数。

## 5. 明确不做（红线）

- ❌ 不把命令/间隔写死进代码（只能 yaml 配置；缺省常量仅兜底）。
- ❌ 不向 uart2 发送任何字节；不在 listener 回调中发送/阻塞。
- ❌ 不用 `exec_sync`/`exec_async` 发（不引入哨兵/expect；不把回显当判据）。
- ❌ 不把「memtrace 发送成功/次数」纳入 PASS/FAIL 判据（liveness 仍是唯一存活判据）。
- ❌ 不改 `aon_dual_serial_init`（仍零 TX）、不改其它模块/场景/`system.yaml`。
- ❌ 不修改 `docs/01_architecture/`、`02_design/`、`05_handoff/`（Document Agent 负责同步；本任务单/ADR 除外）。

## 6. 交付要求

1. 新建 `docs/03_development/devlog/<YYYYMMDD>_<HHMM>_aon_memtrace定时发送.md`（Change/Files/Reason/Verification/Known limitation），更新 `docs/03_development/devlog/README.md` 索引。
2. devlog 列出：`memtrace.*` 生效配置、首次/间隔/次数实测、零 TX 路径回归结果、`uart0.log` TX 行样例、剩余 TODO（拼写确认、首压时机、间隔终值、是否需回显校验）。
