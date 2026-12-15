# 20261215_1548_stress 启用健康监测（monitor-only）

## 问题描述

`stress.yaml` 未声明 `health_monitor`，导致 `enabled=false` → `ctx.board_health_monitor=None`
→ Runner `_recovery_checkpoint` 直接跳过，从不检查健康。真机日志
`logs/stress/20261211/20261211_225644`：板子在 `02:27:15`（cycle 13 `photo[heif-3m]`）
静默型挂死后，脚本盲发 953 条命令、约 2h10m，通过率跌至 30.7%。属配置缺口，非代码缺陷。

## 根因分析

1. `stress.yaml` 未声明 `health_monitor` → `enabled` 默认 false。
2. `_action_health_monitor_start`（`core/scenario_manager.py`）遇 `enabled=false` 直接 return。
3. `Runner._recovery_checkpoint`（`core/runner.py`）拿 `None` → 跳过健康检查。
4. 当前唯一启用健康监测的场景是 `recovery_validation.yaml`；`stress` 从未接线。

## 修复内容

**目标文件**：`ATS/config/scenarios/stress.yaml`（仅场景 YAML，三处；Level 1 纯配置，无源码改动）。

| # | 位置 | 改动 |
|---|------|------|
| 1 | `scenario` 块（`preview` 后、`prepare` 前） | 新增 `health_monitor.enabled: true`（**不新增 `recovery` 块** → monitor-only 语义） |
| 2 | `prepare` 末尾 | 追加 `- health_monitor_start`（顺序 `...preview_start → health_monitor_start`） |
| 3 | `cleanup` 首位 | 新增 `- health_monitor_stop`（先于 `power_switch_close`/`close_serial`） |

`power_switch_init` / `power_switch_close` 保持不动（未接控制器时只 warn，零影响）。未动
`application/`、`runner.py` 判据、`board_health.yaml` 参数，未改
`_validate_scenario_runtime_contract`。

### 预期行为（monitor-only）

死机后：watchdog 超 `inactivity_timeout: 60s` → SUSPECTED → 安全点 `confirm_health()` 做
`confirm_failures: 3` 次 `echo EVBTEST_HELLO` probe（死板必全失败）→ UNRESPONSIVE →
Runner 记 `board_health FAIL` + `ScenarioAbort` → 退出整个循环、正常 cleanup。
即「死机后最多再发 3 次 probe 就停」，替代现状 953 条盲发。

## 验证结果

- `python -m ATS.main --scenario stress --dry-run` → exit 0，`场景契约校验通过`（无 ScenarioError）。
- `python -m ATS.main --list-scenarios` → 正常列出 `stress`（exit 0）。
- 未真机。

## 还会再有吗

配置缺口已补齐；契约校验（`_validate_scenario_runtime_contract`）已现成保证接线一致性
（`enabled=true` 必要求 prepare `health_monitor_start` / cleanup `health_monitor_stop`，
且 `health_monitor_stop` 早于 `power_switch_close`/`close_serial`）。

**残留风险（非本任务范围）**：

1. BUG-007「FTP 盲区假 SUSPECTED」A+B 已离线修复（devlog `20261009_1051`），但**真机回归待做**；
   本次 stress 首次带监测跑真机，需关注是否出现无害 SUSPECTED。
2. `inactivity_timeout: 60s` 未与 photo 下载（WiFi/TCP）静默对齐，若单次超 60s 可致假 SUSPECTED。
   属阈值校准问题（改 `config/modules/board_health.yaml`），本次不动。
3. 能力边界（ADR-016）：只识别「串口静默型整板无响应」；若板子仍刷后台日志则不进 SUSPECTED。

## 经验沉淀

「声明式能力 + fail-closed 契约校验」的范式下，场景未声明 `health_monitor.enabled` 即静默
降级、零告警——缺口只会在真机长跑时以「盲发」形式暴露。长跑场景应显式声明所需监测能力。
