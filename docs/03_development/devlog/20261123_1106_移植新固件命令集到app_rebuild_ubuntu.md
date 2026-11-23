# 移植新固件命令集到 app_rebuild_ubuntu（拍照/录像/推流三段式语法）

## 问题描述

分支 `feat/windows_rebuild_app_arch` 上包含**新固件命令集**（拍照 `cam_set photo <mode> [size <S>] [num]`
+ `cam_run photo`；录像 `cam_set video {res} {fps} eis {eis} {codec} bitrate {b} gop {g} vui {v}`
+ `cam_run video start/stop`；推流 `cam_run live start/stop`）。Ubuntu 分支 `app_rebuild_ubuntu`
（= `new_arch`，当时两者 tip 相同）仍是旧协议（`dfs_capture_start`/`dfs_video_start`/`rtmp_video_start`、
裸档位 `video_resolution`、字符串 `photo_modes`）。需要把这套固件能力带到 Ubuntu 分支。

> **⚠️ 更正（见 devlog `20261123_1430`）**：本文移植的是 `feat` 的 `3dfe495`，其中录像命令为
> **位置式**（`{res} {fps} eis {eis} {codec}`）。真机验证发现固件**只接受关键字式**
> （`{res} fps {fps} eis {eis} format {codec}`），已由上游 `59c8b6a` 修正；本文录像命令
> 写法与长度（61 字节）**已过时**，以 `20261123_1430` 为准。

**重要澄清**：该分支虽名为 "windows"，但 `git diff new_arch..feat` 的 ATS 主体是**固件协议迁移**，
Windows 平台抽象层只是其中一部分。二者耦合点只有 5 个文件，故本次**只移植协议层**，不带入平台层。

## 根因分析

feat 分支相对 new_arch 的 ATS 差异可分三类：

- **A 类｜固件协议（本次移植）**：不依赖任何平台层，纯命令/参数变更。
- **B 类｜Windows 平台抽象层**：`ATS/platform/*`（serial_ports/console_input/processes/resources）
  + 接入点 `serial_console.py`/`preview_manager.py`/`h265_validator.py`/`rtmp_receiver.py`/`tools/serial_terminal.py`
  + frozen 感知的 `core/config.py`/`context.py`/`runner.py`/`modules/ftp.py`（config_dir 透传）
  + `main.py` power-stress 兜底 + `portal_upload.py`+`system.yaml` ca_cert（ADR-017 门户，与本任务正交）。
  posix 分支只是把 new_arch 现有 Linux 行为复刻，Ubuntu 非必需。
- **C 类｜Windows 打包**：`scripts/build_windows_exe.py`、`setup_windows.ps1`、`setup_windows_config.json`。

## 修复内容

### 移植方式

纯协议文件用 `git checkout feat/windows_rebuild_app_arch -- <path>`；混合文件仅手工取协议相关 hunk。

### 全文件移植（Class A）

| 文件 | 变更要点 |
|------|---------|
| `ATS/drivers/photo_commands.py` | 删 `PHOTO_MODES`/`PHOTO_SET_COMMAND`；新增 `PHOTO_MODE_NAMES`(6)/`PHOTO_SIZES`(7) + `PhotoParams`(冻结 dataclass，`.key`/`.command`) + `resolve_photo_params()`（硬切，拒旧字符串）+ `PhotoParamsError`；`PHOTO_CAPTURE_COMMAND` 改 `cam_run photo` |
| `ATS/drivers/video_commands.py` | 删 `VIDEO_PROFILES`/`VideoProfile`/`resolve_video_profile`；新增取值域常量 + `VideoParams` + `resolve_video_params()`（7 键必填、4k/3k 仅 30fps、3k 仅 eis 2）+ `iter_video_params()` + `VIDEO_SET_COMMAND`（固定字段顺序）；`VIDEO_START/STOP_COMMAND` 改 `cam_run video start/stop`；`VIDEO_SET_ERROR` 加 `busy` |
| `ATS/drivers/rtmp_commands.py` | `RTMP_START/STOP_COMMAND` 改 `cam_run live start {url}`/`cam_run live stop`（注释同步） |
| `ATS/modules/photo.py` | `photo_modes` 元素改结构化映射，经 `resolve_photo_params` 校验；`_test_one` 收 `PhotoParams`，用 `.command` 下发；`mode` 用 `.key`（无空格，去 sanitize） |
| `ATS/modules/video.py` | `_profile`→`_params`，改 `resolve_video_params`；删预期 w×h 尺寸断言；`_VIDEO_FILE_RE` 兼容 h264/h265 |
| `ATS/modules/rtmp.py` | 仅注释（命令串在 commands 层） |
| `ATS/config/modules/photo.yaml` | `photo_modes` 改映射列表格式 |
| `ATS/config/modules/video.yaml` | `video_resolution` → `video_params`（7 键） |
| `scripts/gen_video_matrix.py` | 新增（矩阵生成，纯 `video_commands` 依赖） |

### 场景

- 改参数：`3k_2`、`recovery_validation`、`stress`、`stress_traverse_photo_mode`、`stress_traverse_photo_mode_3k`
- 新增：`photo_only`、`stress_NoFtp_NoRtmp`、`video_matrix`
- 删除：`video_size_traverse.yaml`（feat 已用 `video_matrix` 取代；保留会在新代码下 `video_resolution`
  被静默忽略而误用默认参数）

### 混合文件（手工）

- `ATS/core/scenario_manager.py`：**仅** `_action_preclean` 增加「停推流」
  （`RTMP_STOP_COMMAND` + `RTMP_STOP_EXPECT`/`RTMP_STOP_TIMEOUT`，规避固件 busy 拒绝 `cam_set video`）。
  **未**引入 `config_dir` frozen 透传（Class B）。

### 测试

- 新增 `tests/test_photo_params.py`、`tests/test_video_params.py`
- 改 `tests/test_video_bug007.py`（`video_resolution` → `video_params`）

## 验证结果

- `python3 -m compileall ATS scripts tests`：PASS
- `python3 -m unittest discover -s tests`：**Ran 119 tests, OK**
- 新增参数单测单独运行：`tests.test_photo_params` + `tests.test_video_params` 39 例 OK
- 14 个场景 YAML 全部可解析，`ScenarioManager.load()` 通过；244 个 task 参数集合
  （photo_modes/video_params）全部 `resolve_*` 通过
- `python3 -m ATS.main --list-scenarios`：14 个场景正常列出（含新增 3 个）
- 残留旧协议串扫描（`resolve_video_profile`/`dfs_capture_start`/`rtmp_video_start`/`video_resolution`
  等）：ATS 代码内为 0（仅剩 README/serial_console/preview_manager 注释，属 Class B、未移植）

> 全部为**离线验证**，**未真机**。真机需确认新固件接受三段式语法与 7 参数 `cam_set video`。

## 还会再有吗

- Class B（平台层）与 Class C（Windows 打包）**有意未移植**：本次目标仅「Ubuntu 具备新固件命令能力」。
  若将来要「同一份代码跑 Windows + Ubuntu」，需单独立项（会动到 5 个核心文件 + 引入 `ATS/platform/`）。
- `serial_console.py`/`preview_manager.py` 中的旧命令名注释未同步（属 Class B，不在本次范围）。
- `video_matrix.yaml` 2072 行（可选矩阵）随本次一并带入，未接默认场景。

## 经验沉淀

- **分支名具有误导性**：`feat/windows_rebuild_app_arch` 的主体是固件协议迁移而非平台代码。
  移植前必须 `git diff <base>..<branch>` 逐文件判断类别，不能按分支名想当然。
- **协议与平台解耦干净**：Class A 全在 `drivers/*_commands.py` + `modules/*.py`，零平台依赖
  （已核实 6 个协议/模块文件 import 列表）；平台层只通过 5 个接入点注入，故可最小化移植。
- **配置格式硬切是 Level 2**：`photo_modes`/`video_params` 格式变更会静默失效旧场景（`_merge` 是浅合并），
  故必须同步全部引用旧格式的场景，否则 `video_resolution` 被忽略、误用默认参数。

## 相关文件

- `ATS/drivers/{photo,video,rtmp}_commands.py`
- `ATS/modules/{photo,video,rtmp}.py`
- `ATS/core/scenario_manager.py`
- `ATS/config/modules/{photo,video}.yaml`
- `ATS/config/scenarios/*`（改 5 + 增 3 + 删 1）
- `tests/{test_photo_params,test_video_params,test_video_bug007}.py`
- `scripts/gen_video_matrix.py`
