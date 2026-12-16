# 真机测试指引：x0 固件（`Build-MCU-094`）适配验证（2026-12-15）

> 目的：在真机上验证 [ADR-020](../02_design/decision_record/ADR-020-x0固件命令前缀包络与工厂引导.md)
> 阶段 1 改造，并**取证**待确认项（B1~B6，见 [test_report_20261215](test_report_20261215_x0固件_app重构实测.md) §七）。
> 现状：阶段 1 已实施（devlog `20261215_2107`）；**判据串（photo/video/rtmp）未取证未改**（B3）；
> **B1（WiFi/eMMC/FTP/echo 前缀）未解** → **normal/stress 暂不可全绿**，不要当回归基线。
> 执行者：用户（真机）。本指引由 Document Agent 出具，**不改代码**。

## 0. 适用场景与预期

| 场景 | 本指引下可跑？ | 预期 |
|---|---|---|
| `--terminal` 手动发命令 | ✅ 可跑 | **首选**，用于 B1/B2/B3 取证 |
| `utest` | ✅ 可跑 | 部分 PASS；`utest_imu_probe` 因用例名问题**必 FAIL**（见 §4 发现 1） |
| `normal` / `stress` | ⚠️ 不建议当基线 | 命令前缀适配了 cam/utest，但 WiFi/eMMC/FTP 前缀未定（B1）+ photo/video/rtmp 判据未改（B3）→ 预计 photo/video/rtmp 完成串判据不匹配 |

**建议顺序**：§1 终端取证（B1/B2/B3） → §3 utest → §5 回填判据后再跑 normal。

## 1. 第一步（最高优先）：终端模式手工探前缀（B1/B2/B3）

这是**决定可行性的关键样本**——尤其 B1（WiFi/FTP/eMMC 命令是否需要 `x0` 前缀）。

### 1.1 启动终端

```bash
python3 -m ATS.main --terminal
```

- 复用 `system.yaml` 的串口参数 + 自动探测（新固件 msh 提示符仍是 `msh />`，default 指纹可匹配）。
- 输入命令回车发送；屏幕显示 `TX>`（你发的）与 `RX<`（板子返回）。
- 退出：`exit`/`quit`/Ctrl+C。

> 备注：终端模式是**裸串口**，**不加 `x0` 包络**（区别于测试运行）——正好用来对比「加/不加前缀」的差异。

### 1.2 取证清单（逐条试，记录 RX 原文）

**B1 — 非 cam 命令的前缀**（最关键）：

| 试发（无前缀） | 再试（加前缀） | 看什么 |
|---|---|---|
| `echo "HELLO"` | `x0 media vx echo "HELLO"`（若无效） | msh 是否回 `HELLO`（→ `exec_sync` 哨兵机制是否仍可用） |
| `mkfs -t elm sd` | — | 是否需要前缀（eMMC 格式化） |
| `mount sd /emmc elm` | — | 同上 |
| `cd /emmc` | — | 同上 |
| `ftp_server` | — | FTP 启动命令是否变 |

> `echo` 哨兵是 `exec_sync` 的定界机制。若 `echo` 也需要前缀，会影响所有 `exec_sync` 调用 → **必须在阶段 2 处理**。

**B2 — 工厂模式就绪标志**：

| 试发 | 看什么 |
|---|---|
| `x0 mode factory`（可连发 2~3 次） | 板子返回里「进入工厂态」的**确定标志串**。关注 `[X0D] type=MODE ... current=FACTORY ... phase=READY ... reason=AUTO_USB_INIT_COMPLETE` 是否稳定出现；是否有更早/更可靠的标志 |

**B3 — photo/video/rtmp 完成串**（判据取证）：

| 试发 | 看什么（完成串原文） |
|---|---|
| `x0 media vx cmd cam_set video 3k fps 30 eis 2 format h265 bitrate 18000000 gop 30 vui 709` 然后 `x0 media vx cmd cam_run photo` | photo 完成串是否 `[App Usb] Capture Stop Success: total frames = N`；是否打印 `/emmc/PIC/...` 存盘路径 |
| `x0 media vx cmd cam_set video ...` 然后 `x0 media vx cmd cam_run video start` / 等 / `cam_run video stop` | 录像启动串（`Record Start`？`f_index`？）、停止完成串原文 |
| `x0 media vx cmd cam_run live start rtmp://...` / `cam_run live stop` | 推流上线串、停止串、heartbeat（`f_index`）原文 |

> **取证要点**：把每条命令的 **TX（含前缀）与 RX（完成串）原文**贴回 devlog/反馈，Document Agent 据此更新 `drivers/*_commands.py` 的 `*_EXPECT`。

## 2. 前置检查（避免已知坑）

1. **串口端口**：`serial.port=auto` 会自动探测；如需固定可 `--port COMx`。先确认板子已到 `msh />`。
2. **power_switch 建议先关**：当前 `system.yaml` 的 `power_switch.enabled: true`。**若只接 EVB、不接上下电控制器**，且 `serial.port=auto`，历史上出现过「误改 EVB 串口波特率致 WiFi 零响应」（known_issue，已离线修复但真机未回归）。**首次验证建议**：把 `power_switch.enabled` 改 `false`，或显式 `--port COMx`，减少变量。
3. **WiFi 交互**：跑 normal 时加 `--no-interactive-wifi` 用 `system.yaml` 默认 SSID（避免卡在交互询问）。

## 3. 第二步：utest 场景

```bash
python3 -m ATS.main --scenario utest
```

- 该场景已声明 `firmware_profile: x0` + prepare `factory_mode_enter`，业务命令自动加 `x0 media vx utest_run <case>` 包络。
- **预期**：`factory_mode_enter` 会循环发 `x0 mode factory` 直至 `phase=READY`（B2 待确认）。
- **已知会 FAIL**：`utest_imu_probe` 会发 `x0 media vx utest_run imu_test`（用例名未改，应发 `imu_probe`）→ 见 §4 发现 1。
- **记录**：每个 case 的 result 行原文（`[  PASSED  ] [ result   ] testcase (<name>)`）与新增 4 case（key/pmic_rw/cam/led）的业务串（B4）。

## 4. 复核已发现的 3 项（真机时一并留意）

| # | 项 | 真机关注点 |
|---|---|---|
| 1 | **`imu_probe` 用例名**（确定性缺陷） | 看串口是否发 `utest_run imu_test`（应 `imu_probe`）→ 必 FAIL。**修法：改 `imu_commands.TESTCASE="imu_probe"`**（用例名已由需求给定，不必等真机） |
| 2 | **factory 就绪正则过宽**（`phase=READY`） | 看 `phase=READY` 是否只在 `current=FACTORY` 出现；建议收紧为含 `current=FACTORY` |
| 3 | **`system.firmware.profile` 覆盖与引导判定源不一致** | 仅用 `system.firmware.profile` 覆盖时引导可能被 skip（本次用场景声明，不受影响） |

## 5. 取证回填后的下一步（阶段 2）

把 §1 取到的原文交回后，由 Document Agent 更新判据（B3）、Code Agent 实施：
1. `photo_commands.PHOTO_CAPTURE_EXPECT` / 存盘路径正则；
2. `video_commands` 起停 expect；
3. `rtmp_commands` 起停 expect + heartbeat；
4. B1：WiFi/eMMC/FTP/`echo` 前缀（若需要）；
5. B4：新增 4 utest case 的 `BUSINESS_RES`。

## 6. 回填素材模板（贴回用）

```
[B1] echo        : 无前缀 RX=____    加前缀 RX=____
[B1] ftp_server  : 无前缀 RX=____
[B1] mkfs/mount/cd: RX=____
[B2] x0 mode factory 成功后就绪串 = ____
[B3] photo 完成串 = ____   存盘路径行 = ____
[B3] video start 串 = ____   stop 完成串 = ____
[B3] rtmp  start 串 = ____   stop 串 = ____   heartbeat 行 = ____
[B4] key_test RX=____  pmic_rw RX=____  cam_test RX=____  led_test RX=____
```
