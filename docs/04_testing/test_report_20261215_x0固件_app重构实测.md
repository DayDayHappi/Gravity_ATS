# 测试报告：x0 固件（`Build-MCU-094`）命令前缀 / 工厂模式 / utest 实测（2026-12-15）

> 证据来源：用户提供的 SSCOM 串口原始抓取
> `C:\Users\x-jwwang\Desktop\sscom_ghh\sscom\SaveWindows2026_12_15_20-03-56.TXT`
> （共 248KB；**注：抓取含大量 NUL 填充字节与 ANSI 转义，证据区段已被 NUL 截断** → 部分完成标志可能缺失）。
> 归档副本：[`../03_development/archive/serial_log_20261215_x0_firmware_factory.txt`](../03_development/archive/serial_log_20261215_x0_firmware_factory.txt)。
> 执行者：用户（手工 SSCOM 操作）。本报告由 Document Agent 依据原始数据落档，**未修改任何源码**。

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

**建议（待真机确认后拍板）**：`PHOTO_CAPTURE_EXPECT` 由 `Capture completed successfully.` 改为 `Capture Stop Success: total frames`（或二者取 `|`）。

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

1. `TODO-CONFIRM`：WiFi / eMMC / FTP / `echo` 哨兵 是否需 `x0 ...` 前缀（本抓取无样本）。
2. `TODO-CONFIRM`：photo 完成标志是否改为 `Capture Stop Success: total frames`；`/emmc/PIC` 存盘路径是否仍打印。
3. `TODO-CONFIRM`：video / rtmp 完成串在本固件形态。
4. `TODO-CONFIRM`：`imu_probe` 是否等价旧 `imu_test`（业务串/超时）；新增 4 case 的 `BUSINESS_RES` / 超时。
5. `TODO-CONFIRM`：factory「已就绪」的判定标志。
6. `TODO-CONFIRM`：`[VX_CMD] rc=NOT_READY` 是否可重试。
