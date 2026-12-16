# Code Agent 任务单：x0 固件 `exec_sync` 哨兵改「固件回显行」（ADR-021 方案 A）+ 新建 x0 无网络场景

> 由 Document Agent 出具，交 Code Agent 执行。
> **状态：已就绪**（需求来源：用户 2026-12-16 拍板方案 A + 「加一个新的 scenario yaml」）。
> 作用分支：`apoll_vx100_utest`。
> 设计依据：[ADR-021](../../02_design/decision_record/ADR-021-x0固件exec_sync哨兵定界失效与替代方案.md)（Accepted）。
> 配套：[ADR-020](../../02_design/decision_record/ADR-020-x0固件命令前缀包络与工厂引导.md)（包络+工厂引导，阶段 1 已实施）。
> 证据：[test_report_20261215](../../04_testing/test_report_20261215_x0固件_app重构实测.md)（§10.3 `echo` 被拒 5/5；§10.1 工厂；§10.6 utest 业务串）。
> 变更级别：**Level 2**（通信层哨兵机制 + 新场景）。

## 1. 背景

x0 固件（`Build-MCU-094`）顶层是 `x0 <路由> <op>` 命令面，**不识别 `echo`**（真机 5/5：裸/带引号 `echo` 均回 `[X0D] type=OP module=none op=invalid case=0 phase=REJECTED rc=ARG`）。`exec_sync` 现行的「`cmd` + `\n` + `echo "<哨兵>"`」定界**哨兵 token 永不出** → 同步命令全线超时（含 `health_check`）。

**方案 A**：改用固件**自带回显行**作哨兵（是固件真实回显，非 echo），按固件 profile 分派，旧固件**逐字不变**。

## 2. 核心改动（通信层，ADR-011 单一来源）

### 2.1 哨兵正则单一来源
- 在 **`ATS/drivers/x0_envelope.py`**（或新建 `drivers/x0_sentinel.py`）：新增**x0 回显行哨兵映射**（不可变），按命令族给出「命令已送达」正则：
  ```python
  # 命令族 → 固件回显行（哨兵）。来自 test_report_20261215 §2/§10。
  X0_SENTINEL_BY_FAMILY = MappingProxyType({
      "cam":   r"\[VX_CMD\] phase=TX",             # cam_set / cam_run
      "utest": r"\[VX_UTEST\] case=\S+ phase=TX",  # utest_run
      "mode":  r"\[X0D\] type=MODE\b",             # x0 mode factory
      "op":    r"\[X0D\] type=(?:OP|MEDIA)\b",     # 通用 x0 op 兜底
  })
  ```
  （具体正则待真机核对时延；**先按上表**，真机若不稳再收紧。）

### 2.2 `exec_sync` 按 profile 分派哨兵
- `ATS/core/serial_console.py` 的 `exec_sync`：
  - **新增 `sentinel`/`sentinel_re` 参数**（可选，默认 None）：调用方可显式传「该命令族的固件回显行」正则。
  - **x0 profile（`self.firmware_profile` 为 x0）**：
    - **不发** `echo "<token>"` 行（固件不认）；
    - 只发 `cmd\n`；
    - 等 `sentinel_re`（若调用方未传，按命令族自动选：以 `cam_` 开头→cam 哨兵、`utest_run`→utest 哨兵、`x0 mode factory`→mode 哨兵、其它→op 哨兵）；
    - 辅助：z 若既无哨兵回显、也无 `expect` 命中，超时仍判失败（保留 `error_on_no_sentinel` 语义）。
  - **default profile（旧固件）**：**逐字不变**（仍发 `echo "<token>"`、等 token）。**红线**：旧链路零影响。
- 响应提取：x0 profile 下 `resp_raw` 取「哨兵回显行之前的新输出」（沿用 `_extract_response` 思路，把哨兵行参数化）。
- **`exec_async` 不动**（本就不发哨兵）。

### 2.3 `health_check()` 按 profile 换自检命令
- `serial_console.py` 的 `health_check`：default 沿用 `echo "EVBTEST_HELLO"`；**x0 profile** 改发一条**固件会回显的 op**（如 `x0 mode factory`，等 `[X0D] type=MODE`）——`TODO-CONFIRM`：确认该命令在 serial_init 时刻可安全发送（不会触发不想要的 reboot；若会，改用只读 op 如 `x0 media vx utest_list` 的 `[X0D] type=MEDIA` 回显）。

### 2.4 调用方（业务层）传哨兵
- 受影响的 `exec_sync` 调用点传入对应哨兵（或干脆由通信层按命令前缀自动判定，**业务层零改动**——**推荐后者**，符合 ADR-011）：
  - `modules/photo.py`（`cam_set photo`）、`modules/video.py`（`cam_set video` ×2）、`modules/utest/base.py`（`utest_run`）、`scenario_manager.py` 的 `factory_mode_enter`。
  - **优先实现「按命令前缀自动选哨兵」**，业务侧不改；仅当自动判定不可靠时，才在 `*_commands.py` 增 `<ACTION>_SENTINEL` 常量并显式传入。

## 3. 新场景：`ATS/config/scenarios/x0_cam.yaml`（或 `x0_smoke.yaml`）

**目标**：本固件无 WiFi/eMMC/FTP/推流，验证链路 = **普清哨兵 + 拍照 + 录像 + utest**。

```yaml
# x0 固件专用场景（Build-MCU-094）：无 WiFi/eMMC/FTP/推流。
# prepare：serial_init → factory_mode_enter（x0 工厂引导）→ preclean（仅 close 前无 cd？见下）
# tasks：photo（纯拍）+ video（纯录）+ 抽查 utest（可选）
scenario:
  name: x0_cam
  firmware_profile: x0        # ADR-020：命令加 x0 包络；ADR-021：exec_sync 用固件回显行哨兵
  preview:
    enabled: false
  prepare:
    - serial_init
    - factory_mode_enter      # ADR-020：进工厂态（循环发 x0 mode factory 直至 current=FACTORY+phase=READY）
    - preclean                # ⚠ 见 §4：preclean 依赖 cd /（eMMC 命令）+ exec_sync；确认在 x0 下行为
  loop:
    enable: false             # 单轮；如需多轮由人工改
  tasks:
    - module: photo
      override:
        ftp_download: false   # 本固件无 FTP；纯拍
        photo_modes:
          - {mode: single, size: 12m}   # 先用一条可用组合冒烟；全量矩阵另定
    - module: video
      override:
        ftp_download: false   # 本固件无 FTP；纯录
        video_params: {res: "3k", fps: 30, eis: 2, codec: "h265", bitrate: 18000000, gop: 30, vui: "709"}
      duration: 10
    # 可选：抽查 utest（每 case 一模块，硬切）
    - module: utest_flash_read
    - module: utest_imu_probe
  cleanup:
    - close_serial
```

**要点**：
- **不复用 `no_network.yaml`**（它含 `emmc` task + `preclean` 的 `cd /`，本固件无 eMMC）→ **新建 `x0_cam.yaml`**。
- **prepare 的 `preclean`**：现 `preclean` 发 `cd /`（eMMC 命令）+ stop video/rtmp。⚠ 本固件无 eMMC/推流 → **`cd /` 与 rtmp stop 在本固件无意义**（且 `cd /` 是 `exec_sync` → 受 ADR-021 牵连）。→ **`x0_cam.yaml` 的 prepare 建议去掉 `preclean`**，或由 Code Agent 给 `preclean` 加「只发有意义的命令」的 profile 分支（**建议先去掉，最小化**）。
- **`factory_mode_enter` 必须在 `serial_init` 之后**（它需 console；且它会 reboot 板子，之后 `serial_init` 的 wait_for_ready 需能重等——核对顺序）。
- photo `photo_modes` 先放 **1 条**冒烟（全量可用集另见 `photo_only.yaml`，但那些含 `/emmc/PIC` 路径依赖 → 本固件无路径打印，**photo 判据走纯串口 `Capture completed successfully.`**）。
- video 时长先 10s 冒烟。
- **判据串**：photo=`Capture completed successfully.`、video=`Video recording completed successfully.`（旧值不变，用户已确认）。

## 4. 待核对 / TODO-CONFIRM

| # | 项 | 说明 |
|---|---|---|
| C1 | x0 回显行**到达时延** | `[VX_CMD] phase=TX` / `[VX_UTEST] case=... phase=TX` 是否**稳定出现且早于业务完成**（真机确认；不稳则收紧哨兵或退化方案 B） |
| C2 | `health_check` 在 x0 的自检命令 | 用哪条 op 既不 reboot、又回显（§2.3） |
| C3 | `preclean` 在 x0 | `cd /`（eMMC）+ rtmp stop 无意义 → 场景去掉 or 加 profile 分支（§3） |
| C4 | `factory_mode_enter` 与 `serial_init` 顺序 | 工厂引导会 reboot，`wait_for_ready` 需能重等（ADR-020 已涉） |
| C5 | photo 全量可用组合 | 见 `photo_only.yaml` 的 12 条（本固件无路径打印，判据纯串口） |

## 5. 禁止做法

- ❌ 改旧固件 default profile 的 `exec_sync` 行为（**逐字不变**）。
- ❌ 业务层内联固件回显正则（哨兵正则收敛通信层，ADR-011）。
- ❌ x0 走 `exec_async` 时再发哨兵（async 本不发）。
- ❌ 把固件回显行当**业务完成**判据（它只表「命令被接受」，红线「哨兵 ≠ 业务完成」）。
- ❌ 修改 `docs/`（Document Agent 负责）。

## 6. 验收标准

### 离线
1. **default profile 回归**：`exec_sync` 仍发 `echo "<token>"`（逐字不变）——旧固件单测/dry-run 全过。
2. **x0 profile**：`exec_sync` **不发** `echo`；等固件回显行哨兵；`grep` 确认业务层零内联。
3. `x0_cam.yaml` 可 `--dry-run`（exit 0）+ `--list-scenarios` 识别。
4. 补单测：x0 哨兵选择（按命令前缀）、default 不变、health_check 双 profile。

### 真机
1. x0 固件跑 `x0_cam`：photo/video 全 PASS（纯串口判据）。
2. 串口日志确认 `exec_sync` 命令**不再发 `echo`**、且哨兵回显行出现。
3. 记录回显行时延（C1）。

## 7. 交付要求

- devlog `<YYYYMMDD>_<HHMM>_x0_exec_sync哨兵方案A.md`（Change/Files/Reason/Verification/遗留 C1~C5），索引追加。
- 逐条列出最终哨兵正则与 `exec_sync` 分派逻辑（供 Document Agent 同步 `01_architecture/system_architecture.md` 的 ADR-001/ADR-021 条目）。
- 未取证项显式列 **TODO-CONFIRM**，不静默猜测。

## 8. 完成后 Document Agent 同步范围（不在本任务内）
- `01_architecture/system_architecture.md`（ADR-001 哨兵条目标注「x0 用固件回显行」）+ `module_design.md`（utest/photo/video 交互）。
- `05_handoff/`（current_status/known_issue/next_step）。
- `04_testing/test_case.md` / `test_strategy.md`（哨兵机制变更）。
