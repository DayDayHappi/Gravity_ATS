# Code Agent 任务单：`stress` 场景启用板卡健康监测（monitor-only）

> 由 Document Agent 出具，交 Code Agent 执行。
> **状态：✅ 已实施（2026-12-15，devlog `20261215_1548`）** —— 离线 `--dry-run stress` exit 0，真机待验证。
> 依据：2026-12-11 真机日志（见 §2）；用户 2026-12-15 拍板选 **方案 A**。
> 作用分支：`feat/windows_rebuild_app_arch`。
> 变更级别：**Level 1**（纯场景配置，不改源码/协议/接口，**无需新 ADR**）。
> 依据：[ADR-016](../../02_design/decision_record/ADR-016-板卡健康监测与可插拔恢复机制.md)、真机日志 `logs/stress/20261211/20261211_225644`。

## 1. 目标

给 `ATS/config/scenarios/stress.yaml` 接入**仅监测（monitor-only）**的健康监测能力：

- 板子死机（串口静默超 `inactivity_timeout`）→ SUSPECTED → 安全点**主动 probe 3 次**（`confirm_failures: 3`）→ UNRESPONSIVE → **FAIL + 中止整个 Scenario**，不再盲发命令。
- **不启用 recovery**（不接 PowerSwitch、不自动重启）——本次仅止血，不做自动恢复。

## 2. 背景（真机证据，2026-12-11）

日志 `logs/stress/20261211/20261211_225644`：

| 事实 | 证据 |
|------|------|
| 板子在 **02:27:15.821** 死亡（cycle 13 `photo[heif-3m]` 打完 `cam start success` 后永久静默，无 `RV_Backtrace`/panic，属静默型挂死） | `serial.log` L192232 为最后一条 RX；之后至 04:37 结束零 RX |
| 死后脚本**盲发 953 条命令、约 2h10m** | 全 run 共 2069 条 TX，其中 46% 在死后 |
| 后果 | video FAIL 448、rtmp FAIL 28、photo（FTP 死）SKIP 215；最终通过率 30.7% |
| **健康监测从未运行** | `run.log` 无任何 `SUSPECTED/UNRESPONSIVE/健康确认`；`power_switch_init` 报「无候选串口，跳过」 |

**根因链（配置缺口，非代码缺陷）**：

1. `stress.yaml` 未声明 `health_monitor` → `enabled` 默认 false。
2. `_action_health_monitor_start`（`core/scenario_manager.py`）遇 `enabled=false` 直接 return → `ctx.board_health_monitor=None`。
3. `Runner._recovery_checkpoint`（`core/runner.py`）拿到 `None` → 直接 return，**从不检查健康**。
4. 当前唯一启用健康监测的场景是 `recovery_validation.yaml`；`stress` 从未接线。

## 3. 精确改动

**目标文件**：`ATS/config/scenarios/stress.yaml`（仅改场景 YAML，三处）。

### 3.1 顶部 scenario 块：新增 `health_monitor.enabled`

在 `preview` 块之后、`prepare` 块之前插入：

```yaml
  health_monitor:
    enabled: true           # 仅监测：死机识别 + 中止，不自动恢复（ADR-016 monitor-only）
```

（**不新增 `recovery` 块** → `recovery.enabled` 默认 false → monitor-only 语义。）

### 3.2 `prepare`：追加 `health_monitor_start`（置于最后）

```yaml
  prepare:
    - serial_init
    - power_switch_init
    - wifi_connect
    - preclean
    - ftp_ready
    - preview_start
    - health_monitor_start      # ← 新增（ADR-016 推荐顺序：...preview_start → health_monitor_start）
```

### 3.3 `cleanup`：`health_monitor_stop` 置**首位**

```yaml
  cleanup:
    - health_monitor_stop       # ← 新增，必须最先（防止正常清理被误判为死机）
    - stop_stream
    - preview_stop
    - power_switch_close
    - close_serial
```

`power_switch_init` / `power_switch_close` 保持不动（未接控制器时 `power_switch_init` 只 warn、零影响；本机即为此情形）。

> 契约校验已现成：`_validate_scenario_runtime_contract` 要求 `health_monitor.enabled=true` 时 prepare 含 `health_monitor_start`、cleanup 含 `health_monitor_stop`，且 `health_monitor_stop` 早于 `power_switch_close`/`close_serial`——上述排布满足。**禁止**为了让校验通过而改校验逻辑。

## 4. 预期行为（monitor-only）

死机后（以本次日志为例，last_rx=02:27:15）：

1. watchdog 后台每 2s 比对 `last_rx`，超 `inactivity_timeout: 60s` → 置 SUSPECTED（~02:28:15）。
2. 下一个模块完成的安全点，Runner 执行 `confirm_health()`：`confirm_failures: 3` 次 `health_check`（`echo EVBTEST_HELLO`）——死板必全失败 → UNRESPONSIVE。
3. Coordinator 不存在 → Runner 记 `board_health FAIL` 并 `ScenarioAbort` → **退出整个循环、正常 cleanup**。

→ 即「死机后最多再发 3 次 probe 就停」，替代现状 953 条盲发。

## 5. 验收

- **离线**：`python3 -m ATS.main --scenario stress --dry-run`（或等效）通过契约校验，无 `ScenarioError`；`--list-scenarios` 正常。
- **真机（回归正常路径）**：板子健康时全程无 `SUSPECTED` 误报、`run.log` 无 `板卡疑似无响应`；photo/video/rtmp 正常跑。
- **真机（死机路径）**：人为让板子挂死（或跑至其自然死机），确认日志出现 `板卡疑似无响应（SUSPECTED）` → `confirm_failures` 次失败 → `board_health FAIL` → `ScenarioAbort`，**后续不再 TX**。

## 6. 边界与风险（务必对照）

1. **BUG-007 已离线修复（A+B）**（devlog `20261009_1051`）：录像前阻塞式 FTP LIST 死代码已删、`dfs_video_start` 成功回显后清残留恢复标志 → 「FTP 盲区假 SUSPECTED」触发源已消除。**但其真机回归仍待做**（`recovery_validation`）；本次 stress 首次带监测跑真机，需关注是否出现**无害 SUSPECTED**。
2. **`inactivity_timeout: 60s` 未与 photo 下载静默对齐**：photo 下载（WiFi/TCP）期间无串口输出，若单次超过 60s 可致假 SUSPECTED。若真机观测到误报，**属阈值校准问题**（改 `config/modules/board_health.yaml`，本次不动），**不得**因此关闭监测或改判据逻辑。
3. **能力边界（ADR-016）**：只识别「串口静默型整板无响应」；若板子仍刷后台日志（`last_rx` 持续更新）则不进 SUSPECTED——本次死机属前者，可命中。

## 7. 禁止做法

- **禁止**新增 `recovery` 块或接 PowerSwitch（本次只做 monitor-only）。
- **禁止**修改 `application/` 源码、`runner.py` 判据、`board_health.yaml` 参数（本次纯场景配置）。
- **禁止**为绕过契约校验而改 `_validate_scenario_runtime_contract`。
- 改代码/配置须按红线在 `03_development/devlog/` 新建记录并更新其 README 索引。

## 8. 关联

- 设计：[ADR-016](../../02_design/decision_record/ADR-016-板卡健康监测与可插拔恢复机制.md)（monitor-only 语义见 §Alternative / Runner `_recovery_checkpoint` monitor-only 分支）
- 参考场景：`recovery_validation.yaml`（monitor+recovery 完整接线样例）
- 相关 bugfix：[BUG-007](../bugfix/BUG-007-健康监测FTP盲区致录像启动即被打断.md)
- 待办：[next_step.md](../../05_handoff/next_step.md)
