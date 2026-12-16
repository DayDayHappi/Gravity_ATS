# Code Agent 任务单：x0 固件引导顺序与就绪语义（serial_init / factory 鸡生蛋）

> 由 Document Agent 出具，交 Code Agent 执行（回应其 Document Agent Request，Level 3）。
> **状态：已就绪**（需求来源：Code Agent 真机暴露 + Document Agent 架构裁定；用户 2026-12-16）。
> 作用分支：`apoll_vx100_utest`。
> 设计依据：[ADR-022](../../02_design/decision_record/ADR-022-x0固件引导顺序与就绪语义.md)（Accepted）。
> 证据：真机 `logs/x0_cam/20261216/20261216_161125/serial.log`（60s/629 行，`msh` 0 次）；归档 `serial_log_20261215_x0_firmware_factory.txt`（NORMAL 段 0 个 `msh`，首个 `msh />` 在第 1192 行、位于 FACTORY READY[1081] 之后）。
> 变更级别：**Level 3**（prepare 生命周期 / 就绪语义）。

## 1. 根因（已真机核实，勿再论证）

x0 固件**只有 FACTORY 态才有 shell（`msh />`）**；**NORMAL 态只刷遥测**（`[X0D] type=` / `[CPU_PROFILE]` / `[USBVX_*]` / `[FACTORY] alive`），**无 shell**。
→ `serial_init` 的 `wait_for_ready`（等 `msh />`）在 NORMAL 态**永等不到** → 60s 超时 → `raise` → `factory_mode_enter`（送板进 FACTORY 者）**永远到不了**。**鸡生蛋死锁在 serial_init**。
→ 同根因：`detect_port`/`--terminal` 探测在 NORMAL 态「发 `\n` 读 2s」无物可命（NORMAL 不打 shell）→ 自动探测失败。

## 2. 改动（按 ADR-022 D1~D6）

### 2.1 就绪信号按 profile 分派（D1）
- `ATS/core/serial_console.py`：`_READY_RE_SETS` 加 x0 项（**正则留本文件，单一来源**，ADR-011/ADR-013 同机制）：
  ```python
  _READY_RE_SETS = {
      "default": _READY_RE,                       # 逐字不变
      "utest":   re.compile(r"FW\s+start\s+ok|msh\s+[^>]*>"),
      # x0：NORMAL 态无 shell，就绪 = 板已 boot 且 UART 在响应（周期性遥测行）。
      # 最终正则真机取证（TODO-CONFIRM D1-signal）；候选：
      "x0":      re.compile(r"\[X0D\] type="),    # 或 GravityXR Build / phase= ... 组合
  }
  ```
- `wait_for_ready` / `wait_for_ready_since` 已按 `ready_set=fingerprint_set` 取 `self._ready_re`（核对：`SerialConsole.__init__` 的 `ready_set` 来自 `serial_fingerprint`）——**x0 场景需把就绪集也指到 x0**。
  - ⚠ **关键**：现 `ready_set` 取自 `serial_fingerprint`（ADR-013），而 x0 场景现在声明的是 `firmware_profile: x0` + `serial_fingerprint: utest`（utest 场景）或未声明（x0_cam）。**需统一**：让 x0 的**就绪集**由 `firmware_profile` 决定（或让 x0_cam 同时声明 `serial_fingerprint: x0`）。**二选一，Code Agent 定，但须一致**（就绪正则必须来自 x0 集，不能落到 default 的 `msh />`）。

### 2.2 serial_init 在 x0 下「只证存活，不证 shell」（D2）
- `scenario_manager._action_serial_init`：
  ```python
  if not console.wait_for_ready():
      if <x0 profile>:
          # x0：NORMAL 态无 shell；就绪=存活信号（D1）。若连存活信号都没有 → 板死，仍 raise。
          raise ScenarioError("x0 板未响应（等存活信号超时）")
      else:
          console.close(); raise ScenarioError("EVB 未就绪（等待 msh 超时）")  # 逐字不变
  ```
  - **核心**：x0 下 **`wait_for_ready` 用的是 x0 存活正则（D1）**，**不是 `msh />`** → 能过；板真死（连 `[X0D] type=` 都没有）**仍 fail-closed**。
- **default**：逐字不变（无 msh 即 raise）。

### 2.3 health_check（D6）
- ADR-021 已把 x0 自检改只读 op（`x0 media vx utest_list` 等 `[X0D] type=MEDIA`）。
- **须确认该 op 在 NORMAL 态可回显**（TODO-CONFIRM C2/D6）。若 NORMAL 态不回 `[X0D] type=MEDIA` → 改用 **D1 的存活信号**作自检判据（或确认 `x0 media vx` 在 NORMAL 态回哪种 `[X0D] type=`）。

### 2.4 factory_mode_enter 跨 reboot 就绪（D4）
- `scenario_manager._action_factory_enter`：
  - 就绪正则**收紧为含 `current=FACTORY`**：`FACTORY_MODE_READY_RE` → `r"current=FACTORY\b.*phase=READY"`（或 `current=FACTORY` 与 `phase=READY` 同现）。
  - **等待窗口覆盖一次 reboot**：`attempt_timeout` 调大到 ≥ reboot 时长（真机重启约数秒~10s；建议 `attempt_timeout` ≥ 15s、`max_attempts` ≥ 5，可 `system.firmware.factory` 覆盖）。
  - **容忍 `[VXOTA] op=BUSY rc=-101`**（重启窗口内重发会回它）：该 `BUSY` **不算失败**，继续重试。
  - 就绪后 **best-effort 确认 `msh />` 出现**（D1 的 shell 已建立 = 后续业务命令可发）。

### 2.5 探测指纹按 profile 分派（D5）
- `serial_console._FINGERPRINT_SETS` / `detect_port`：加 x0 指纹集，含 **NORMAL 态周期性遥测**（候选 `r"\[X0D\] type="`、`r"GravityXR\.cn\s+Build"`）。
- `serial_terminal.run_from_args`：调 `detect_port` **传 `fingerprint_set`**（现未传，用 default）——让其能按场景/端口指到 x0 集，或至少 `--port` 已可绕过（最低限度）。

## 3. 待真机取证（TODO-CONFIRM，实施时同步取证，不静默猜）

| # | 项 | 取证方式 |
|---|---|---|
| D1-signal | x0 存活正则（NORMAL 态稳定出现的信号） | 真机 `--port COM8` 抓 NORMAL 态 RX，确认 `[X0D] type=` 是否稳定周期出现；定 `_READY_RE_SETS["x0"]` |
| D5 | x0 探测指纹 | 同上，确认 NORMAL 态可命中指纹 |
| D6 / C2 | NORMAL 态自检 op 可回显 | 发 `x0 media vx utest_list` 看 NORMAL 态回 `[X0D] type=MEDIA`？不回则用存活信号 |
| D4 | reboot 窗口时长 | 真机测 `x0 mode factory` 首发→READY 的秒数，定 attempt_timeout/max_attempts |

## 4. 禁止做法

- ❌ 改 default 就绪语义 / `wait_for_ready` 默认行为（**逐字不变**）。
- ❌ x0 下因「无 msh」**静默放行**（板真死必须 fail-closed）。
- ❌ 把 `factory_mode_enter` 提前到 `serial_init` 之前（依赖 `ctx.console`，会空挂）。
- ❌ 加长 `msh` 等待超时「硬等」NORMAL 态 shell（**永不出现**，无济于事）。
- ❌ 修改 `docs/`（Document Agent 负责）。

## 5. 验收

### 离线
1. default：`wait_for_ready` 逐字不变（旧场景 dry-run/单测全过）。
2. x0：`x0_cam` prepare `serial_init` 用 x0 存活正则通过（mock NORMAL 遥测 → 不 raise）。
3. x0 板死（mock 无任何 `[X0D]`）→ `serial_init` **仍 raise**（fail-closed）。
4. `x0_cam` dry-run exit 0；补单测（就绪分派 / serial_init 分派 / factory 跨 reboot）。

### 真机
1. `--port COM8`（或修好探测后 auto）跑 `x0_cam`：**serial_init 通过** → `factory_mode_enter` 进 FACTORY（`current=FACTORY ... phase=READY`，`msh />` 出现）→ photo/video/utest 开始执行。
2. 串口日志确认不再卡在「等待 msh 超时」。

## 6. 交付要求
- devlog `<YYYYMMDD>_<HHMM>_x0引导顺序与就绪语义.md`（Change/Files/Reason/Verification/遗留 D1/D5/D6/D4），索引追加。
- 列出最终 x0 就绪正则 / 指纹 / factory 就绪正则取值（供 Document Agent 同步 `system_architecture.md` 的 ADR-001/ADR-013/prepare 生命周期条目）。
- 未取证项显式 **TODO-CONFIRM**。

## 7. 完成后 Document Agent 同步（不在本任务内）
- `01_architecture/system_architecture.md`（prepare 生命周期 / 就绪语义 / ADR-001 / ADR-013 条目加 x0 分派）。
- `05_handoff/`（current_status / known_issue / next_step）。
- `04_testing/`（test_guide 的 `--terminal` 探测步骤更新为「auto 已修 / --port 兜底」）。
