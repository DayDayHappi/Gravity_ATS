# 真机测试指引：x0 固件（`Build-MCU-094`）适配验证（2026-12-15，2026-12-16 修订）

> 目的：在真机上验证 [ADR-020](../02_design/decision_record/ADR-020-x0固件命令前缀包络与工厂引导.md)
> 阶段 1 改造，并**取证**待确认项（B1~B6，见 [test_report_20261215](test_report_20261215_x0固件_app重构实测.md) §七）。
> 执行者：用户（真机）。本指引由 Document Agent 出具，**不改代码**。

> **⚠ 范围更正（用户 2026-12-16）**：**本固件无 WiFi、无 eMMC、无 FTP、无推流（RTMP）功能**；具备 **`echo` + 拍照 + 录像**。
> 故本指引**只测 `echo` / 拍照 / 录像 + utest**；**不测 WiFi/eMMC/FTP/推流**。

> **✅ 用户已回填（2026-12-16，权威）**：A1 WiFi=无；A2 eMMC=无；A3 无 `/emmc/PIC` `/emmc/VIDEO` 路径打印，**photo 完成串=`Capture completed successfully.`、video 完成串=`Video recording completed successfully.`（均不变）**；A4 utest 用例名=`imu_probe`。
> → **photo/video 的 `*_EXPECT` 无需改**；`imu_commands.TESTCASE` **须改为 `imu_probe`**。

> **✅ 已真机跑通（2026-12-16，`--port COM8`）**（详 [test_report §十](test_report_20261215_x0固件_app重构实测.md)）：
> - **工厂就绪 = `current=FACTORY` + `phase=READY`**；**首次进工厂态触发整板 reboot**，重启窗口内回 `[VXOTA] op=BUSY rc=-101`（**需容忍重试**）。
> - **utest `x0 media vx utest_run flash_read` 跑通**（result 行 `[  PASSED  ] [ result   ] testcase (flash_read)`，~90ms）。
> - **🔴🔴 `echo` 被拒（第三轮确认）**：裸 `echo hello` 与**带引号 `echo "hello"`（脚本真实哨兵形态）均 5/5 回 `[X0D] op=invalid rc=ARG`** → **x0 固件不识别 `echo`** → **`exec_sync` 哨兵机制不可用** → 见 [ADR-021](../02_design/decision_record/ADR-021-x0固件exec_sync哨兵定界失效与替代方案.md)（Proposed）。

> **🔴 脚本侧阻塞**：`--terminal` 在新固件下**自动探测识别不了串口** → **须带 `--port COMx`**（用户实测 `--port COM8` 正常）。原因待定位（见 [test_report §八](test_report_20261215_x0固件_app重构实测.md)）。

## 0. 适用场景与预期

| 场景 | 本指引下可跑？ | 预期 |
|---|---|---|
| `--terminal`（**须 `--port COMx`**） | ✅ | 已跑通（取证 `echo` 前缀 + 工厂 + utest） |
| `utest` | ✅ | `utest_imu_probe` 修用例名后应 PASS |
| 新建「无网络纯 cam」x0 场景 | ⏳ 待建 | photo/video `ftp_download:false`；prepare 仅 `serial_init + factory_mode_enter + preclean` |
| `normal` / `stress` / `aging` | ❌ **不可用** | 依赖 WiFi+FTP+推流，**本固件无此功能** |

**建议顺序**：§1 终端取证（**重点补「纯 `echo`」**） → §3 utest（B5 业务串） → §5 回填。

## 1. 第一步（最高优先）：终端模式手工取证

### 1.1 启动终端（**须显式指定端口**）

```bash
python3 -m ATS.main --terminal --port COMx
```

- **必须带 `--port COMx`**：新固件下自动探测（`auto`）**识别不了串口**（已知阻塞）。端口号从设备管理器/SSCOM 看（如 `COM21`）。
- 波特率默认 2000000；若不对可 `--baudrate 2000000`。
- 输入命令回车发送；`TX>`=你发的，`RX<`=板子返回；退出 `exit`。
- 若 `--port` 也不行，先用 SSCOM 确认端口在 `\n` 后能否稳定回 `msh />`。

### 1.2 取证清单（逐条试，记录 RX 原文）

**🔴🔴 B1 — `echo` 哨兵（**已确认不可用**，架构级，见 [ADR-021](../02_design/decision_record/ADR-021-x0固件exec_sync哨兵定界失效与替代方案.md)）**：

真机 2026-12-16 **三轮回测**证实：裸 `echo hello`、**带引号 `echo "hello"`（脚本真实形态）**、`x0 media vx cmd echo "hello"` **全部被固件拒**：
- 裸 / 带引号 → `[X0D] type=OP module=none op=invalid case=0 phase=REJECTED rc=ARG`（**5/5**）
- `… cmd echo` → `[VX_CMD] phase=TX rc=NOT_READY`

→ **x0 固件命令面是 `x0 <路由> <op>`，不认 `echo`** → `exec_sync` 的 `cmd\necho "<哨兵>"` 那行永远被拒、哨兵 token 永不出现 → **`exec_sync` 全线超时**（含 `health_check`）。
**后续动作**：待用户拍板 ADR-021 方案（A：用固件自带回显行 `[VX_CMD]`/`[VX_UTEST]`/`[X0D]` 作哨兵 / B：去哨兵等 expect），再交 Code Agent 实施。**本项无需再取证。**

**B2 — 工厂模式就绪标志**（真机已确认）：

```
x0 mode factory    （连发 5~10 次）
```
> **已确认就绪 = `current=FACTORY` + `phase=READY`**；首次 `reboot=1` 会重启板子，重启窗口内回 `[VXOTA] op=BUSY rc=-101`。

**B3 — 拍照 / 录像（完成串用户已确认不变，此处仅验证带前缀可跑）**：

```
x0 media vx cmd cam_run photo                                 → 应出现 Capture completed successfully.
x0 media vx cmd cam_set video 3k fps 30 eis 2 format h265 bitrate 18000000 gop 30 vui 709
x0 media vx cmd cam_run video start   （等几秒）              → 启动串？
x0 media vx cmd cam_run video stop                            → 应出现 Video recording completed successfully.
```
> photo/video 完成串**已确认不变**，此处只需确认**带 `x0` 前缀能被固件接受并跑通**。

## 2. 前置检查（避免已知坑）

1. **串口端口**：**必须 `--port COMx`**（新固件自动探测失效）。
2. **power_switch 建议先关**：当前 `system.yaml` 的 `power_switch.enabled: true`。只接 EVB、不接控制器时，历史上出现过「误改 EVB 串口波特率致零响应」（known_issue）。首次验证建议改 `false`，或显式 `--port`。
3. **不连 WiFi / 不启 FTP / 不做 eMMC**：本固件无这些功能；测试场景 prepare 不接 `wifi_connect`/`ftp_ready`/`emmc`，photo/video 必须 `ftp_download: false`。

## 3. 第二步：utest 场景

```bash
python3 -m ATS.main --scenario utest --port COMx
```

- 场景声明 `firmware_profile: x0` + prepare `factory_mode_enter`，业务命令自动加 `x0 media vx utest_run <case>`。
- **`utest_imu_probe`** 修复用例名（`imu_test`→`imu_probe`）后应正常。
- **记录**（B5）：每个 case 的 result 行原文 + 业务关键串 + 耗时秒数，尤其新增 4 case（key/pmic_rw/cam/led）。

## 4. 复核已发现的项（真机时一并留意）

| # | 项 | 真机关注点 |
|---|---|---|
| 1 | **`imu_probe` 用例名**（用户已确认 = `imu_probe`） | 看是否仍发 `utest_run imu_test`（应 `imu_probe`）→ **须修 `imu_commands.TESTCASE`** |
| 2 | **factory 就绪正则过宽**（`phase=READY`） | 建议收紧为含 `current=FACTORY` |
| 3 | **`system.firmware.profile` 覆盖与引导判定源不一致** | 仅用 `system.firmware.profile` 覆盖时引导可能 skip |
| 4 | **`--terminal` 识别不了串口**（新阻塞） | 现用 `--port COMx` 绕过；协助定位是否刷屏致 `detect_port` 误判 |

## 5. 取证回填后的下一步（阶段 2）

1. 修 3 项复核（imu_probe 用例名 / factory 正则 / profile 回写）；
2. **`echo` 前缀**（若需要）；
3. 新增 4 utest case 的 `BUSINESS_RES` / 超时（B5）；
4. **新建「无网络纯 cam」x0 专用场景**（photo/video `ftp_download:false`，prepare 仅 `serial_init + factory_mode_enter + preclean`，不接 wifi/ftp/rtmp）；
5. 定位 `--terminal`/`detect_port` 串口识别问题。

## 6. 回填素材模板（贴回用）

```
[B1] echo           : 无前缀 RX=____        加前缀 RX=____
[B2] factory 就绪串 : ____
[B3] photo 带前缀   : 出现 Capture completed successfully.? 是/否
     video start/stop 串: ____ / ____
[B5] flash_read result=____  业务串=____  耗时=__s
     imu_probe  result=____  业务串=____  耗时=__s
     key_test   result=____  业务串=____  耗时=__s
     pmic_rw    result=____  业务串=____  耗时=__s
     cam_test   result=____  业务串=____  耗时=__s
     pvt_auto   result=____  业务串=____  耗时=__s
     led_test   result=____  业务串=____  耗时=__s
```

