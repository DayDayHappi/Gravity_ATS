# Code Agent 任务单：x0 固件命令前缀包络 + 工厂模式引导（app 重构适配）

> **⚠ 范围更正（用户 2026-12-16，覆盖本任务单下文相关行）**：本固件**无 FTP、无推流（RTMP）功能**，具备 **`echo` + 拍照 + 录像**。
> - §1.5「支持推流命令」**作废**；§2 表中「推流启/停/码率」三条 **作废**（本固件无 `cam_run live`）。
> - §2 表「WiFi/eMMC/FTP/echo」**收窄为仅 `echo`**（B1 只需探 `echo` 前缀）。
> - §4「rtmp 起/停/heartbeat」判据取证 **作废**。
> - §6 B1 **收窄为仅 `echo`**；B3 **不含 rtmp**。
> - §9 真机验收「rtmp」项 **作废**；应改为新建「无 FTP/无推流」x0 专用场景（photo/video `ftp_download:false`，prepare 仅 `serial_init + factory_mode_enter + preclean`）。
> - §7 阶段 2 删除「rtmp 判据」「WiFi/eMMC/FTP 前缀」，改「`echo` 前缀 + 无网络 x0 场景」。
> 下文按历史原文保留；实施以本更正经 [test_guide_20261215](../../04_testing/test_guide_20261215_x0真机验证.md) 为准。

> 由 Document Agent 出具，交 Code Agent 执行。
> **状态：部分就绪，待用户/真机补证据后分阶段实施**（需求来源：用户 2026-12-15）。
> 作用分支：`apoll_vx100_utest`。
> 设计依据：[ADR-020](../../02_design/decision_record/ADR-020-x0固件命令前缀包络与工厂引导.md)。
> 证据：[test_report_20261215](../../04_testing/test_report_20261215_x0固件_app重构实测.md)（原始抓取见 archive 同名 txt）。
> 变更级别：**Level 2**（新增包络层 + prepare 动作 + 判据更新），涉及 `drivers/` / `core/` / `config/` / 场景。

## 1. 背景（用户 2026-12-15 口述 + 真机日志）

新固件（`Build-MCU-094`，profile `X0_FACTORY`，board `EVB_X0`）相对旧固件：

1. 常态刷屏打印日志。
2. 所有业务命令加固定前缀（见 §2 对照表）。
3. 串口返回日志变化 → 判据需改。
4. 启动前需发 `x0 mode factory`，**且需发 ≥5 遍**（有时 1 遍起不来）。
5. 该固件**既支持 cam 拍照/录像/推流命令，也支持 utest 命令**（utest 命令 `x0 media vx utest_run <case>`，case 集见 §5）。

## 2. 命令前缀对照表（**唯一权威**，来自真机日志）

| 类别 | 内层命令（现状 `commands.*` 常量） | 新固件实际发送形态 |
|---|---|---|
| 拍照 | `cam_run photo` | `x0 media vx cmd cam_run photo` |
| 录像启 | `cam_run video start` | `x0 media vx cmd cam_run video start` |
| 录像停 | `cam_run video stop` | `x0 media vx cmd cam_run video stop` |
| 录像设置 | `cam_set video <关键字式全参数>` | `x0 media vx cmd cam_set video ...` |
| 推流启 | `cam_run live start <url>` | `x0 media vx cmd cam_run live start <url>` |
| 推流停 | `cam_run live stop` | `x0 media vx cmd cam_run live stop` |
| 推流码率 | `cam_set live bitrate <N>` | `x0 media vx cmd cam_set live bitrate <N>` |
| utest | `utest_run <case>` | `x0 media vx utest_run <case>`（**无 `cmd`**） |
| 工厂模式 | （新增） | `x0 mode factory` |
| WiFi / eMMC / FTP / echo 哨兵 | `wifi ...` / `mkfs` / `mount` / `ftp_server` / `echo "..."` | **形态未知（TODO-CONFIRM）** |

**规则（已实测确认）**：
- cam/media 命令族（`cam_*`）统一 `x0 media vx cmd <内层命令>`。
- utest 用独立子前缀：`x0 media vx utest_run <case>`（**外层同 `x0 media vx`，但**不带 `cmd`）。
- 工厂：`x0 mode factory`（无 `media vx`）。

## 3. 架构要求（ADR-020 核心）

1. **包络在通信层实现，不写进模块命令常量**：`drivers/<module>_commands.py` 的 `*_COMMAND` 保持**内层原文**（如 `cam_run photo`）；新增包络层按固件 profile 在发送前拼接 `x0 ...`。包络规则是协议 → 收敛单一来源（建议 `drivers/x0_envelope.py`；若放 `serial_console.py` 内则用不可变映射）。
2. **固件分派键**：新增选择键（建议复用/类比 `serial_fingerprint`；或新增 `scenario.firmware_profile`，由 `scenario.py` 解析 + `scenario_manager.py` 透传到 console）。
   - **默认（未声明）= 旧固件 = 不加任何前缀**（旧链路逐字不动）。
   - 声明 `x0`（或类似）= 启用 `x0 ...` 包络。
3. **工厂引导 = prepare 动作**：新增 `@prepare_action("factory_mode_enter")`（名字自定），语义 = **循环发送 `x0 mode factory` 直至「工厂态就绪」标志出现**（次数上限 + 间隔，默认 ≥5 次；用户实测有时 1 遍起不来）。
   - **就绪判据 = 真实状态串（TODO-CONFIRM）**，候选 `current=FACTORY ... phase=READY ... reason=AUTO_USB_INIT_COMPLETE`。
   - **严禁用命令回显或 `[VX_CMD] rc=` 当作就绪判据**（红线「哨兵 ≠ 业务完成」）。
4. **判据串按证据逐文件更新**（见 §4/§5），仍遵守 ADR-011 单一来源。
5. **禁止**：在 `modules/*.py` 内联 `x0 ...`；把 `x0 ...` 写进 yaml；破坏旧固件链路。

## 4. 判据更新（证据驱动，**先取证再改**）

| 对象 | 现状 expect | 新固件实测 | 处置 |
|---|---|---|---|
| photo 完成 | `Capture completed successfully.` | 抓到 `[App Usb] Capture Stop Success: total frames = N`；旧串在证据中 0 命中（受 NUL 截断） | **先真机取证确认**，再改（可能 `旧串\|Capture Stop Success`） |
| photo 存盘路径扫描 | `/emmc/PIC/<ts>/` | 证据 0 命中 | **真机取证** |
| video 启动 | `Record Start\|f_index\s*=` | 无样本 | **真机取证** |
| video 停止 | `Video recording completed successfully.` | 无样本 | **真机取证** |
| rtmp 起 | `publish ready\|Push Start` | 无样本 | **真机取证** |
| rtmp 停 | `Push Stop\|Stop requested` | 无样本 | **真机取证** |
| rtmp heartbeat | `f_index\s*=\s*\d+` | 无样本 | **真机取证** |
| utest result 行 | `[  PASSED  ] [ result   ] testcase (<name>)` | **逐字一致** | **无需改** |

> 结论：**判据更新必须在真机取到新固件原文后进行**；本任务先做「包络 + 工厂引导 + 分派」的**结构性改造**，判据串按取证结果二次提交。

## 5. utest case 集变更

新固件 case 集（用户声明，日志佐证 flash_read/cam_test）：

```
flash_read, imu_probe, pvt_test, key_test, pmic_rw,
efuse_test, cam_test, pvt_auto_test, flash_xip_speed, led_test
```

相对工程现状（`drivers/utest/` + `modules/utest/`，ADR-012）：
- **保留**：`efuse_test`、`pvt_auto_test`、`pvt_test`、`flash_xip_speed`、`flash_read`
- **改名**：`imu_test` → `imu_probe`（**TODO-CONFIRM**：BUSINESS_RES/超时是否一致）
- **移除**：`filesystem`、`i2c_test`（`qspi_test` 本就不进场景）
- **新增 4 项**：`key_test`、`pmic_rw`、`cam_test`（unit `cam_bringup_test`）、`led_test`

**要求**：
- 每 case 一模块（ADR-012 范式不变：`drivers/utest/<case>_commands.py` + `modules/utest/<case>.py` + `_common.py` 超时映射 + `_MODULE_FILE_MAP` + `scenarios/utest.yaml`）。
- **新增 4 case 的 BUSINESS_RES / 超时无样本**（TODO-CONFIRM）：先按「仅 result 行判据（BUSINESS_RES 为空）+ 超时给保守默认」，真机取证后补齐业务串。
- `imu_probe`：先按超时/业务串沿用（待真机核对）。
- `utest_run` 命令经 §3 包络层自动获得 `x0 media vx ` 前缀（**注意 utest 无 `cmd` 子前缀**）。

## 6. 待用户/真机补证据（**阻塞项**）

| # | 阻塞项 | 影响 | 建议取证方式 |
|---|---|---|---|
| B1 | **WiFi / eMMC / FTP / echo 哨兵 的前缀形态** | 不解决则 normal/stress 的 WiFi 连接、FTP 服务、`cd/mkfs/mount`、`exec_sync` 哨兵全挂 | 真机发 `echo "TEST"` / `wifi ...` / `ftp_server` 看是否需要 `x0 ...` 前缀；或用户直接给固件命令手册 |
| B2 | factory「就绪」判据原文 | prepare 引导动作的完成条件 | 真机观察 `x0 mode factory` 成功后串口原文 |
| B3 | photo/video/rtmp 各完成串原文 | 判据更新 | 真机各跑一次，抓完整日志 |
| B4 | 新增 4 个 utest case 的 BUSINESS_RES / 超时 | utest 判据 | 真机各跑一次 utest |
| B5 | `[VX_CMD] rc=NOT_READY` 语义 | 是否需重试/等待就绪 | 真机观察 |
| B6 | `imu_probe` 是否等价旧 `imu_test` | 判据 | 真机对比 |

## 7. 分阶段实施建议

- **阶段 1（可立即做，不依赖 B1~B6）**：包络层 + 固件分派键 + `factory_mode_enter` prepare 动作骨架 + utest case 集调整（新增/改名/移除模块与场景）。判据串**暂不动**（B3/B4 未到）。
- **阶段 2（B1~B6 到齐后）**：判据串更新（photo/video/rtmp）+ 新增 utest case 业务串补齐 + WiFi/eMMC/FTP 前缀（若需要）。

## 8. 禁止做法

- ❌ 在 `modules/*.py` 内联 `x0 ...` 前缀（违反 ADR-011）。
- ❌ 把前缀/命令写进 yaml（ADR-011）。
- ❌ 用命令回显 / `[VX_CMD] rc=` 当工厂就绪或业务完成判据。
- ❌ 改旧固件链路（未声明固件 profile 时必须逐字不变）。
- ❌ 在未取证前「猜」photo/video/rtmp 完成串。
- ❌ 修改 `docs/01_architecture/`、`02_design/`、`04_testing/`、`05_handoff/`（Document Agent 负责）。

## 9. 验收标准

### 离线
1. 未声明固件 profile 的场景：发送命令**不含** `x0` 前缀（回归旧链路，逐字不变）。
2. 声明 `x0` 的场景：`grep` 确认 cam 命令发 `x0 media vx cmd ...`、utest 发 `x0 media vx utest_run ...`。
3. `grep -rn "cam_run\|utest_run" ATS/modules` 内层前缀 0 命中（业务零内联）。
4. `python -m unittest discover -s tests` 全过（补包络单测）。

### 真机
1. 新固件场景：prepare 能进入 factory 态（重复发送直至就绪）。
2. photo/video/rtmp/utest 全 PASS（判据按 B3/B4 取证回填后）。
3. 记录每条命令 TX 原文与完成串，回填 devlog。

## 10. 交付要求（Code Agent）
- 新建 `docs/03_development/devlog/<YYYYMMDD>_<HHMM>_x0命令前缀与工厂引导.md`（Change/Files/Reason/Verification/遗留 TODO-CONFIRM），索引追加。
- 逐条列出最终生效的前缀包络规则与 `*_COMMAND` 内层值（供 Document Agent 同步 `module_design.md`/`data_flow.md`/`test_case.md`）。
- 未取证项**显式列 TODO-CONFIRM**，不得静默猜测。
