# 测试报告：x0 固件（`Build-MCU-094`）命令前缀 / 工厂模式 / utest 实测（2026-12-15）

> 证据来源：用户提供的 SSCOM 串口原始抓取
> `C:\Users\x-jwwang\Desktop\sscom_ghh\sscom\SaveWindows2026_12_15_20-03-56.TXT`
> （共 248KB；**注：抓取含大量 NUL 填充字节与 ANSI 转义，证据区段已被 NUL 截断** → 部分完成标志可能缺失）。
> 归档副本：[`../03_development/archive/serial_log_20261215_x0_firmware_factory.txt`](../03_development/archive/serial_log_20261215_x0_firmware_factory.txt)。
> 执行者：用户（手工 SSCOM 操作）。本报告由 Document Agent 依据原始数据落档，**未修改任何源码**。

> **⚠ 范围更正（用户 2026-12-16）**：**本固件没有 FTP、没有推流（RTMP），没有 WiFi，没有 eMMC**；具备 `echo` + 拍照 + 录像 + utest。
> 因此：① `ftp_server`/`ftp_ready`/FTP 下载 **不存在** → photo/video 判据**不得依赖 FTP 产物**（必须 `ftp_download: false` 走纯串口判据）；② `cam_run live`（推流）**无对应功能** → rtmp 相关命令/判据/场景**作废**；③ WiFi 模块与 `wifi_connect` **作废**；④ eMMC 模块、`mkfs`/`mount`/`cd`、`preclean` 的 `cd /` **作废**。
> 意图验证链路 = **`echo`（哨兵）+ 拍照 + 录像 + utest**。

## 用户回填（2026-12-16，**权威**，覆盖下文相应待确认项）

| # | 问题 | 用户确认 | 影响 |
|---|---|---|---|
| A1 | WiFi | **无** | prepare 去掉 `wifi_connect`；wifi 模块作废 |
| A2 | eMMC | **无** | 去掉 `emmc` 模块 + `preclean` 的 `cd /` |
| A3 | 存盘路径 | **无 `/emmc/PIC` `/emmc/VIDEO` 打印** | photo/video **不打路径**；纯串口判据 |
| A3 | **photo 完成串** | **`Capture completed successfully.`**（唯一） | **`PHOTO_CAPTURE_EXPECT` 不变**（旧值即正确）→ **§三 的改串建议作废** |
| A3 | **video 完成串** | **`Video recording completed successfully.`**（唯一） | **`VIDEO_STOP_EXPECT` 不变**（旧值即正确） |
| A4 | utest 用例名 | **`imu_probe`** | 确认 `imu_commands.TESTCASE` 须由 `imu_test` 改为 `imu_probe`（复核发现 1 成立） |
| B1 | `echo` 前缀 | **`--terminal` 识别不了串口**（检测失败，未取得 echo 前缀证据） | 见 §八「新阻塞项：`--terminal` 串口检测失败」 |

## 一、结论速览

| 项 | 结论 | 证据强度 |
|---|---|---|
| **固件版本** | `build=BUILD-MCU-094-R165-AL22-ENTRY-R4`，profile `X0_FACTORY`，board `EVB_X0`，baseline `MANTIS-X0-BL001` | 实测（banner） |
| **msh 提示符** | 仍为 `msh />`（**有斜杠**，与旧固件一致）；ADR-013 的 `utest` 指纹（认 `msh >` 无斜杠）**对本固件【仍】有效但非必需**（default 指纹也匹配 `msh />`） | 实测 |
| **命令前缀包络** | 所有业务命令需加前缀 `x0 media vx cmd <cam_*>`（拍照/录像/推流）、`x0 media vx utest_run <case>`（utest）、`x0 mode factory`（工厂模式） | 实测（见 §2） |
| **日志刷屏** | 常态刷屏：`[CPU_PROFILE] end_ms=..`（~1s/行）、`[USBVX_LINK]/[USBVX_RX]`、`[FACTORY] alive`，外加相机初始化巨量日志 | 实测 |
| **拍照完成标志** | 抓到 `[App Usb] Capture Stop Success: total frames = 1`；**旧 `Capture completed successfully.` 未在证据中出现**（受 NUL 截断影响，需真机确认） | 待确认 |
| **utest result 行** | `[  PASSED  ] [ result   ] testcase (<name>)` **格式未变**（旧 ADR-012 正则仍适用） | 实测 |
| **utest case 集** | **已变更**：新增 `imu_probe`/`key_test`/`pmic_rw`/`cam_test`/`led_test`，去掉 `filesystem`/`i2c_test`/`qspi_test`（见 §4） | 用户声明 + 日志 |
| **工厂模式入口** | `x0 mode factory` 触发 `MODE ... target=FACTORY phase=ACCEPTED ... reboot=1`；**需重复多遍才能起**（实测一区段发了 10 遍） | 实测 |

## 二、命令前缀包络（实测原文）

SSCOM 发送侧观测到的**带前缀**命令（固件 `[VX_UART_TX] cmd="..."` 显示的是**剥离前缀后的内层命令**，说明固件侧路由器已解析并分发）：

| 类别 | 发送侧（PC→板）原文 | 固件剥离后内层 | 次数 |
|---|---|---|---|
| 工厂模式 | `x0 mode factory` | （模式切换，非 msh 命令） | 10 |
| 拍照 | `x0 media vx cmd cam_run photo` | `cam_run photo` | 3 |
| 录像设置 | `x0 media vx cmd cam_set video 3k fps 30 eis 2 format h265 bitrate 18000000 gop 30 vui 709` | `cam_set video <关键字式全参数>` | 3 |
| utest | `x0 media vx utest_run flash_read` | `utest_run flash_read` | 29 |
| utest | `x0 media vx utest_run cam_test` | `utest_run cam_test` | 6 |

要点：

1. **`cmd` 子前缀只用于 cam/media 命令族**（`cam_run` / `cam_set`）；utest 用**独立子前缀** `utest_run`（不带 `cmd`）。二者共用外层 `x0 media vx `。
2. 固件回显 `[VX_CMD] phase=TX rc=OK` / `rc=NOT_READY`：`rc=NOT_READY` 出现在**未进入 factory 就绪态**时（相机未 open）。**TODO-CONFIRM**：`rc=NOT_READY` 是否为可重试中间态，还是硬失败。
3. `cam_set video ...` 三条均 `rc=NOT_READY`（该区段相机尚未就绪）——说明**下发时机（cam open 之前）会影响接受度**，需真机厘清与 `cam_run` 的先后依赖。
4. **WiFi / eMMC / FTP / `echo` 哨兵 的前缀形态在本抓取中【无样本】**（未出现 `mkfs`/`mount`/`ftp_server`/`wifi`/`echo`）→ **TODO-CONFIRM**：这些命令是否需要 `x0 ...` 前缀？若不处理将直接卡死 normal/stress（WiFi/FTP/eMMC 全链路）。

## 三、拍照流程完成标志（实测原文）

一次 `cam_run photo` 后，固件相机流程尾部（剥离 ANSI 后）：

```
I/NO_TAG: photo start output=4032x3024 high_speed=1
I/NO_TAG: cam open success
I/NO_TAG: cam init success
I/NO_TAG: cam start success
I/NO_TAG: [JPEG] lastPIC1 encDone@265676107
I/cam: [usb_thre][csc_prv_stop:1226]ok! ...
I/NO_TAG: cam stop success
I/NO_TAG: cam deinit success
I/NO_TAG: cam close success
I/NO_TAG: cam exit success
I/NO_TAG: jpeg deinit success @...
I/NO_TAG: [JPEG] lastPIC1 encDone@266527999
I/NO_TAG: thumbnail sent 9817 bytes
[App Usb] Capture Stop Success: total frames = 1
```

- **抓到的新完成标志**：`[App Usb] Capture Stop Success: total frames = 1`（相机流程+缩略图打印完后出现，**天然是「全部日志打完」的完成点**，语义与旧 `Capture completed successfully.` 对应）。
- 旧 `PHOTO_CAPTURE_EXPECT = "Capture completed successfully."` 在证据中**0 命中**（受 NUL 截断影响，不能 100% 否定；见 TODO-CONFIRM）。
- **存盘路径 `/emmc/PIC/...` 在本抓取中 0 命中**（本区段可能未落盘或日志被截断）→ **photo 的「扫描存盘目录」判据需真机重新取证**。

**~~建议（待真机确认后拍板）~~ 已作废（用户 2026-12-16 确认）**：photo 完成串**仍是旧值 `Capture completed successfully.`**（不打存盘路径）→ `PHOTO_CAPTURE_EXPECT` **保持旧值不变**。本抓取中的 `[App Usb] Capture Stop Success` 属固件正常调试日志，**非判据**。

## 四、utest 变更

### 4.1 result 行格式（未变，实测）

```
[32m[121328] I/utest: [  PASSED  ] [ result   ] testcase (flash_read)
[32m[121328] I/utest: [==========] [ utest    ] 1 tests from 16 testcase ran.
```
→ 旧 `UTEST_RESULT_RE` / `UTEST_RESULT_ANY_RE` **仍适用**（`[  PASSED  ] [ result   ] testcase (<name>)` 逐字一致）。

### 4.2 case 集与命令（用户声明 + 日志佐证）

用户声明**新命令形态**为 `x0 media vx utest_run <case>`，新 case 集：

```
flash_read, imu_probe, pvt_test, key_test, pmic_rw,
efuse_test, cam_test, pvt_auto_test, flash_xip_speed, led_test
```

与工程现状（`drivers/utest/`，ADR-012）对照：

| 现状（旧 8 case） | 新固件 | 变化 |
|---|---|---|
| `efuse_test` | `efuse_test` | 保留 |
| `filesystem` | — | **移除** |
| `i2c_test` | — | **移除** |
| `imu_test` | `imu_probe` | **改名**（`imu_test`→`imu_probe`） |
| `pvt_auto_test` | `pvt_auto_test` | 保留 |
| `pvt_test` | `pvt_test` | 保留 |
| `flash_xip_speed` | `flash_xip_speed` | 保留 |
| `flash_read` | `flash_read` | 保留 |
| `qspi_test` | — | 移除（现状本就不进场景） |
| — | `key_test` / `pmic_rw` / `cam_test` / `led_test` | **新增 4 项** |

- 日志佐证：`utest_run flash_read`（PASSED）、`utest_run cam_test`（PASSED，unit `cam_bringup_test`）确在**带前缀下**跑通。
- **TODO-CONFIRM**：`imu_probe`/`key_test`/`pmic_rw`/`led_test` 的 per-case 业务关键串（`BUSINESS_RES`）与脚本超时**无样本**（本抓取只含 flash_read / cam_test）；`imu_probe` 是否与旧 `imu_test` 业务串一致亦未知。

## 五、工厂模式（`x0 mode factory`）

- 触发帧：`[X0D] type=MODE ... target=FACTORY phase=ACCEPTED rc=OK reboot=1 host_resend=1 window_ms=3000 owner=normal radio_sticky=1 quarantine=0 reason=HOST_REQUEST`
- 随后 `[MANTIS_DIAG] [USB_RESET_PREP] reboot_required=1` → 设备**重启**进入 FACTORY；再 `current=FACTORY ... phase=READY reason=AUTO_USB_INIT_COMPLETE`。
- **一个区段内发了 10 遍 `x0 mode factory`**（用户实测：有时发 1 遍起不来）→ **需「重复发送直至 factory 就绪」** 的幂等引导逻辑。
- **TODO-CONFIRM**：判定「factory 就绪」的可靠标志（候选：`current=FACTORY ... phase=READY` / `studio` / `x0 mode factory` 返回的 `uc_gt` 串）。本抓取见 `studio`/`rc_gt` 尚未确认。

## 六、受影响范围小结（供 ADR / 任务单）

| 层 | 受影响对象 | 说明 |
|---|---|---|
| 协议层 | `drivers/photo_commands.py` / `video_commands.py` / `rtmp_commands.py` / `utest/_common.py` | 命令需加前缀；photo 完成串可能变 |
| 协议层（新） | WiFi / eMMC / FTP 的命令文件 | **前缀形态未知**（TODO-CONFIRM，可能阻塞全链路） |
| 场景/框架 | prepare 阶段 | 新增「factory 模式引导」（重复发送直至就绪） |
| 判据层 | `photo` 完成 expect；`utest` case 集 | 见 §3 / §4 |

**未验证（需真机补样本，本抓取缺）**：video / rtmp 完成串（`Record Start|f_index` / `Video recording completed successfully.` / `publish ready|Push Start` 等）在本固件的形态；WiFi/FTP/eMMC 命令前缀。

## 七、TODO-CONFIRM 汇总

> 已由用户 2026-12-16 回填解决的项以 ~~删除线~~ 标记。

1. ~~WiFi / eMMC / FTP / `echo` 哨兵 是否需 `x0 ...` 前缀~~ → **FTP/WiFi/eMMC 均无此功能**；**🔴 `echo` 哨兵：裸 `echo hello` 被拒（`op=invalid rc=ARG`）→ 须补测带引号 `echo "hello"`**（§10.3）。
2. ~~photo 完成标志是否改为 `Capture Stop Success: total frames`；`/emmc/PIC` 存盘路径是否仍打印~~ → **用户确认：photo=`Capture completed successfully.`（不变），无路径打印**。
3. ~~video 完成串~~ → **用户确认：video=`Video recording completed successfully.`（不变）**；rtmp ~~作废~~（无推流）。
4. ~~`imu_probe` 是否等价旧 `imu_test`~~ → **用例名确认为 `imu_probe`**（§10.6 业务串已取：`IMU probe: OK -- chip answered (data path up)`）。
5. ~~factory「已就绪」的判定标志~~ → **已确认 = `current=FACTORY` + `phase=READY`**（§10.1）。
6. ~~`[VX_CMD] rc=NOT_READY` 是否可重试~~ → **`rc=NOT_READY`/`[VXOTA] op=BUSY rc=-101` 均为中间态，需容忍重试**（§10.1/§10.3）。
7. ~~新增 4 utest case 的 `BUSINESS_RES`/超时~~ → **§10.6 真机已取全部业务串+耗时**（可回填）。
8. **§八 阻塞项：`--terminal` 自动探测识别不了串口**（已用 `--port COM8` 绕过；原因待定位）。
9. **utest 用例总数 = 16 vs 用户列 10**（§10.5 —— **`utest_list` 不可枚举**，需另途径核对）。
10. **工厂首次进入触发整板 reboot**（§10.1）→ 工厂引导需容忍跨 reboot 重试（超时/次数调参）。
11. **🔴🔴 已确认（架构级）：本固件不识别 `echo`（含带引号）→ `exec_sync` 哨兵机制不可用**（§10.3）；**已拍板 [ADR-021](../02_design/decision_record/ADR-021-x0固件exec_sync哨兵定界失效与替代方案.md) 方案 A**（改用固件回显行哨兵）→ 任务单 [code_task_x0_exec_sync哨兵方案A.md](../03_development/archive/code_task_x0_exec_sync哨兵方案A.md)。



## 八、新阻塞项：`--terminal` 自动探测识别不了串口（2026-12-16）

**现象**（用户）：新固件下用 `python3 -m ATS.main --terminal` **识别不了串口**（`detect_port` 未命中，报「无法确定 EVB 串口」）。

**代码锚点**（Document Agent 定位，**非修复**）：
- `serial_terminal.run_from_args`（`ATS/tools/serial_terminal.py` L200-217）端口 `auto` 时调 `detect_port(...)`，**未传 `fingerprint_set`** → 默认 `default` 指纹集。
- `detect_port` → `_probe_port_baud`：发 `\n` 后读输出，用指纹正则匹配；`default` 指纹集（`_FINGERPRINT_SETS["default"]`）= `JX009 | msh /> | Some IC design company.cn Build` 等。

**可能原因（待真机核实，均未证实，勿猜）**：
1. **指纹不匹配**：新固件 msh 提示符实测是 `msh />`（与旧同），**若指纹含 `msh />` 应能命中** → 但探测是「发 `\n` 唤醒后读」；新固件**常态刷屏**（`[CPU_PROFILE]` 等）会不会**淹没/改变**提示符形态，或 2s `detect_timeout` 内读到的窗口恰好全是刷屏无 `msh />`，需核实。
2. **探测读窗口太短**：`detect_timeout=2.0`，刷屏重时可能错过。
3. **端口/波特率**：`baudrate_candidates` 是否覆盖新固件波特率。
4. **`_probe_port_baud` 的**「读到空即 break」**逻辑**（L635-636）：刷屏时可能**一直不回 msh 提示符**（板子忙），提前 break → 无数据 → 判不匹配。

**取证建议**（用户）：
- 先手动确认端口：`--terminal --port COMx`（跳过探测，直接指定）——**用户已用 `--port COM8` 绕过成功**（见 §十）。
- 或先用 SSCOM 看该端口在 `\n` 后 2s 内是否稳定出现 `msh />`。

**真机补充证据（2026-12-16）**：
- 该板日志**确含 `JX009`**（`JX009 A45 idle ...`）与 `msh />` → **指纹本身不缺**，佐证探测失败是**读窗口/刷屏**问题（非指纹缺失/端口错）。
- 该板**常态刷屏极重**：`[CPU_PROFILE]`（~1s）+ `[USBVX_LINK]` + `[USBVX_RX]`（每 ~1s 两行）+ `[FACTORY] alive`；`\n` 被刷屏淹没、2s 窗口内可能读不到 `msh />` → 指向原因 1/2/4。
- **规避确认有效**：`--port COM8` 直接打开即正常收发（§十）。

**处置（待定，交 Code Agent）**：`detect_port`/`_probe_port_baud` 需适配新固件（加长读窗口 / 跨刷屏找 `msh />` / `\n` 后多次短读而非「空即 break」）；或 terminal/其它入口都要求显式 `--port`。**属脚本侧问题，非固件**。

## 十、真机取证回填（用户 2026-12-16，`--terminal --port COM8` @ 2000000）

> 用户按指引用**显式端口** `--port COM8` 跑了终端（绕过自动探测），逐条发送并回贴原始日志。**关键结论如下。**

### 10.1 B2 工厂就绪标志 —— **已确认**

- 首次 `x0 mode factory`（板在 NORMAL）：`[X0D] type=MODE ... current=NORMAL target=FACTORY phase=ACCEPTED rc=OK reboot=1 ... reason=HOST_REQUEST` → 板**重启**。
- 重启/OTA 窗口内再发 `x0 mode factory`：`[VXOTA] op=BUSY rc=-101`（**BUSY 是中间态，需容忍重试**）。
- 板重初始化后：`[X0D] type=MODE ... current=FACTORY target=FACTORY phase=READY rc=OK ... reason=AUTO_USB_INIT_COMPLETE`（首次就绪）/ 后续重复发送回 `... phase=READY ... reason=ALREADY_SELECTED`。
- **就绪判据确认 = `current=FACTORY` 且 `phase=READY`**。⚠ 注意 `phase=READY` 独立出现于多种 `reason`，故**必须联带 `current=FACTORY`**（印证复核发现 2 的收紧建议）。
- **新事实**：**首次进入工厂态会触发整板 reboot**（`reboot=1`），就绪要等板子重启完成 → 工厂引导**单次等待窗口 8s 偏短**，需容忍跨 reboot 的多次重试 + `[VXOTA] op=BUSY rc=-101` 中间态。

### 10.2 B5 utest —— **`x0 media vx utest_run <case>` 实测跑通**（envelope 规则确认）

- 发 `x0 media vx utest_run flash_read` → 固件剥离前缀后 `[VX_UART_TX] cmd="utest_run flash_read"`（**证明 `x0 media vx ` 是路由器包络，内层仍是 `utest_run ...`**）+ `[VX_UTEST] case=flash_read phase=TX rc=OK`。
- 结果行**逐字一致**：`[  PASSED  ] [ result   ] testcase (flash_read)`；`flash_read` 耗时约 **90ms**（`[28698]`→`[28787]`）。
- **印证 ADR-020**：utest 用 `x0 media vx utest_run ...`（**无 `cmd`**），result 行正则**复用旧值**。
- **新事实**：固件启动打印 `total jx_utest testcase num: (16)` —— **utest 用例总数为 16**（用户此前列 10 个为可运行子集，需核对完整清单，见 §10.5）。

### 10.3 B1 `echo` —— **🔴🔴 判定：本固件不识别 `echo` → `exec_sync` 哨兵机制不可用**（架构级）

**真机实测（2026-12-16 第三轮，5 次复现）**：

| 试发 | 固件回显 |
|---|---|
| `x0 media vx cmd echo "hello"` | `[VX_CMD] phase=TX rc=NOT_READY`（当 cam 命令，未回显） |
| 裸 `echo hello` | `[X0D] type=OP module=none op=invalid case=0 phase=REJECTED rc=ARG` + `rc_raw=-1` |
| **`echo "hello"`（带双引号，= 脚本哨兵形态）** | **同 `op=invalid rc=ARG`（5/5 全拒）** |

→ **结论**：固件顶层 `x0` op 路由器**完全不识别 `echo`**（无论裸/带引号）。脚本 `exec_sync` 发的 `cmd\necho "<哨兵>"` 中，**`echo` 那行永远被 `REJECTED` → 哨兵 token 永不出现在 RX** → `_wait_pattern(sentinel)` 必超时。

**🔴🔴 影响（架构级，最高）**：`exec_sync` 是**同步命令的通用定界机制**，波及（`grep` 实测 27 处引用）：
- `cam_set photo`（photo.py）/ `cam_set video`（video.py ×2）/ `cam_set live bitrate`（rtmp.py）
- `utest_run <case>`（modules/utest/base.py，**全部 8~10 个 utest case**）
- `emmc`（mkfs/mount/cd）、`wifi`（ifconfig/scan）、`preclean`（cd /）、`factory_mode_enter`（`x0 mode factory`）
- **`health_check()`**（`serial_console.py` L582，开串口后自检 `echo "EVBTEST_HELLO"`）→ **连 serial_init 自检都会失败**！

> 注：本固件范围已收窄（无 emmc/wifi/ftp/rtmp），但 **`cam_set video/photo`、`utest_run`、`factory_mode_enter`、`health_check` 仍用 `exec_sync`** → 这些**仍会因哨兵失效而超时误判**。

**处置（架构级，需新 ADR）**：不能沿用「`cmd + echo 哨兵`」定界。候选方案（待用户/真机定夺，Document Agent 将按定稿出 ADR）：
1. **借用固件认可的 `x0` 状态查询串作哨兵**：如发命令后附一条固件会回显的查询命令（本固件有 `[X0D] type=MEDIA request=status`、`current=NORMAL ... phase=` 等状态行）→ 用「状态行出现」当定界。
2. **去哨兵，改用「业务 expect + 固定短超时」**：`exec_sync` 退化为「发命令 → 等 expect 或短超时」；对 `cam_set`（无正向回显）则依赖后续业务（与现状 rtmp/video 的 exec_async 思路一致）。
3. **改用固件命令自带回显行定界**：固件对 cam 命令回 `[VX_CMD] phase=TX rc=...`、对 utest 回 `[VX_UTEST] case=... phase=TX` —— 这些**是固件真实回显**（非 echo），可作「命令已送达」哨兵，但**须真机确认其到达时序**。

**待真机确认（方案 3 关键）**：`[VX_CMD]` / `[VX_UTEST]` / `[X0D] type=MEDIA` 等**固件自带回显行的到达时延与可靠性**（是否总能出现、是否早于业务完成）。

### 10.4 其他真机观测

- **msh 提示符**：`[VX_UART_RX] msh />` 确认存在（**有斜杠**，与旧固件同）。
- **板指纹**：日志出现 `JX009 A45`（`default` 指纹集含 `JX009`）→ 自动探测**理论上应命中**，佐证 §八 探测失败属读窗口/刷屏问题，非指纹缺失。
- **板级故障（与本次适配无关，留档）**：该板 `module=display state=FAILED rc=ID ... reason=INIT_OR_PROBE_FAILED`（`[DISPLAY] ... phase=FAIL rc=-5 state=FAULT`），MODE 落 `phase=DEGRADED rc=IO`。**显示模块硬件 fail**，不影响我们的 cam/utest 命令（无 display 测试）。

### 10.5 其他：`utest_list` 不可用于枚举用例（返回 MEDIA 状态）

- 用户发 **`x0 media vx utest_list`**（多次）→ 回 `[X0D] type=MEDIA schema=1 request=status session=0 phase=FAIL rc=NOT_READY kind=NONE state=IDLE ... photo_profile=none`。
- 解读：`x0 media vx` 下非 `utest_run` 的 token 被当作 **MEDIA 状态查询**（录像/媒体状态 schema），**不是 testcase 清单**；且 `rc=NOT_READY`。
- **结论**：**无法用 `utest_list` 取 16 项清单**。16 来自**固件启动横幅**（`total jx_utest testcase num: (16)`）。

### 10.6 B5 utest 业务串 + 耗时（**真机实测，2026-12-16 第二轮**）

> 用户第二轮逐条 `x0 media vx utest_run <case>`，**全部 PASSED**。业务串摘录（供 `BUSINESS_RES` 落地）：

| case | unit | 业务串（RX 原文，剥离 ANSI） | 耗时（ms 时间戳差） |
|---|---|---|---|
| `imu_probe` | `jx_imu_probe_test` | `IMU probe: OK -- chip answered (data path up)` | [17961]→[17981] ≈ **20ms** |
| `pvt_test` | `jx_pvt_single_voltage_test` / `_single_temp_test` / `_convenience_test` | `PVT single voltage: 0.788V`；`PVT single temperature: 35.115C`；`PVT: vol=0.790V, temp=35.827C`；`PVT convenience: vol=0.790V, temp=35.827C` | [22627]→[22632] ≈ **5ms** |
| `pmic_rw` | `jx_pmic_rw_test` | `PMIC BUCK2: OK (wrote 0x15, restored 0x14)`；`PMIC LDO0: OK (wrote 0x65, restored 0x64)`；`PMIC rw test: PASSED` | [27866]→[27871] ≈ **5ms** |
| `efuse_test` | `jx_efuse_uart_baud_test` / `_flash_vendor_test` | `EFUSE uart_baud[63:32] = 0x000f4240 (expect 0x000f4240)`；`EFUSE flash_vendor[15:14] = 0x1 (expect 0x1)` | [32418]→[32418] ≈ **<1ms** |
| `cam_test` | `cam_bringup_test` | `cam bu start with custom cfg case 0`；`succeed probe cam nums: 1`；`cam bu end!`；`[top][perf] ...` | [41280]→[48394] ≈ **7.1s** |
| `pvt_auto_test` | `jx_pvt_auto_test` / `jx_pvt_dual_auto_test` | `PVT0 auto monitor started (irq=69)`；`PVT1 auto monitor started (irq=70)` | [48395]→[52395] ≈ **4.0s** |
| `flash_xip_speed` | `jx_flash_test_xip_speed_unit` | `flash xip read speed: 6826 KB/s (size=1024 KB, time=150 ms)` | [53979]→[54129] ≈ **150ms** |
| `led_test` | `jx_led_test` | `LED test: red (ok)` / `green (ok)` / `blue (ok)` / `white (ok)`；`LED test: PASSED` | [59971]→[65989] ≈ **6.0s** |
| `flash_read` | `jx_flash_test_read_unit` | （无业务串，仅 result 行） | ≈ 90ms |

**要点**：
- **业务串均已取得**，可回填 `BUSINESS_RES`（`key`/`pmic_rw`/`cam`/`led` 暂空者）。
- **耗时**：多数极快（<20ms）；**慢的 3 个**：`cam_test`≈7.1s、`led_test`≈6.0s（4 色 ×1.5s）、`pvt_auto_test`≈4.0s → 脚本超时（现默认 10~40s）**均够**，无需加大。
- **🔴 `cam_test`/`pvt_auto_test` 输出里含 `utest` 汇总行与下一 case 交错**：用户 `pvt_auto_test` 紧接 `cam_test` 后发时，日志出现 `cam_test` 的 result 行**滞后**（`cam_test` 的 `[  PASSED  ]` 出现在 `pvt_auto_test` 启动后）——`cam_test`/`pvt_auto_test` 均约 4~7s，**串行发命令时若上一 case 未跑完就发下一条会串台**。→ 脚本须**等上一条 result 行确认后再发下一条**（`exec_sync` 等哨兵本身即串行，天然规避；但若靠 result 行判据需确保等到）。
- **业务串务必取稳定短串**（如上表），勿取 `[top][perf]`/`deinit` 等易变行。
- 该板 `display` 模块 `state=FAILED rc=ID`（硬件 fail），但**不影响 cam/utest**。
- **`utest` 总数 16**：本轮实测这 9 个 case 的 `1 tests from 16 testcase ran.` 均为 **16** —— 即固件 utest 总注册 16 项，工程当前 10 模块只是**子集**（其余 6 项名未知，`utest_list` 取不到）。


