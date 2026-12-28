# 下一步（Next Step）

> 只保留未完成任务，按优先级。

## 🔴 P0 — stress 模式按轮数定时发送 memtrace（ADR-026，已定稿·待 Code Agent 实施）

**需求（用户 2026-12-25）**：stress 模式下新增一个定时发送 memtrace 的动作，**每隔（可配置）轮数发送一次**。

**默认口径（细节 TODO-CONFIRM，见 ADR-026 D0）**：
- 轮数 = `scenario.loop` 的 cycle（stress 现 `count: 40`）；触发条件 `cycle % every_n_cycles == 0`（1-based）。
- `Task.every_n_cycles`（scenario 层，缺省 1 = 每轮，向后兼容）；`stress.yaml` tasks 末尾（rtmp 之后）追加 `- module: memtrace, repeat: 1, every_n_cycles: 5`。
- 新模块 `memtrace`（单动作）：`console.send_raw(f"{command}\n")` 一次，不等回显/不作判据；失败/无 console 仅 warn（PASS）；命令放 `config/modules/memtrace.yaml`（缺省常量 `drivers/memtrace_commands.py`，沿用 ADR-025 配置化例外）。
- Runner `_run_tasks` 非命中轮跳过该 task（不产生 TestResult、不改 `module_status`）；不改 `aon_capture`/AON/`serial_console`/`logger`。

**决策**：[ADR-026](../02_design/decision_record/ADR-026-按轮次间隔任务与stress定时memtrace.md)（Accepted）。
**任务单**：[code_task_stress定时memtrace.md](../03_development/archive/code_task_stress定时memtrace.md)（含锚点、验收、红线、离线测试要求）。

**待确认（不阻塞先按默认实施）**：轮数定义（cycle vs task repeat）；`every_n_cycles` 默认值 5/位置；命令放 yaml 而非 commands 常量是否认可；发送失败/无 console → PASS 是否认可；命中轮是否产出一条 `memtrace` PASS 结果。

---

## ✅ 已实施·真机通过 — AON uart0 定时发送 memtrace（ADR-025）

**状态**：✅ **已实施**（Code Agent，devlog `20261225_1648`；Document Agent 复核）**+ 真机验证通过**（用户 2026-12-25 确认）。`config/modules/aon.yaml` 增 `memtrace.{enabled:true, interval_s:30, command:"memtrace", first_delay_s:0}`；`aon_capture.py` 增 `_MemtraceScheduler`（模块内定时、不新建线程；`_monitor` 与退化 `_wait` 两循环接入）到期 `uart0_console.send_raw(f"{command}\n")`（仅 uart0，自动记 `TX>` 入 `uart0.log`）；发送异常仅 warn 不 FAIL（不作判据）；非法配置 ERROR；PASS/FAIL detail 追加「memtrace 发送 N 次」；`aon_commands.py` 加缺省常量 `AON_MEMTRACE_*`。离线 41 测 OK。
**真机证据**（[test_report_20261225_AON定时memtrace与长跑验证.md](../04_testing/test_report_20261225_AON定时memtrace与长跑验证.md)）：
- 60s 短跑 `20261225_164951`：`TX> memtrace`×2（间隔 30.06s）、uart2 TX=0、PASS（uart0 命中 19 / uart2 命中 18）。
- 2611s 长跑 `20261225_165153`：memtrace 88 次（29.92~30.05s）、uart2 TX=0；17:35:18 固件 jpegenc 线程 `RV_Backtrace` 崩溃 → 17:35:25 liveness 判超时 FAIL（10.1s 未命中，累计 818 命中）→ 定时发送与存活判据均按设计工作。

**需求（用户 2026-12-25）**：在 AON 采集基础上增加定时任务——**每隔 30s 向 uart0 发送一次 `memtrace`**；命令/间隔/开关**配置化不写死**（`config/modules/aon.yaml`）。

**决策**：[ADR-025](../02_design/decision_record/ADR-025-AON定时发送memtrace.md)（Accepted·已实施·真机通过）。
**任务单**：[code_task_aon_memtrace.md](../03_development/archive/code_task_aon_memtrace.md)。
**devlog**：[20261225_1648_aon_memtrace定时发送.md](../03_development/devlog/20261225_1648_aon_memtrace定时发送.md)。

**遗留（未阻塞，不影响已验证功能）**：命令拼写默认 `memtrace`（旧占位 `mentrace` 保留常量，改只动 yaml）；`first_delay_s: 0` 已真机验证；间隔 30s 已真机验证；不等回显/不作判据。

---

## ✅ 已实施·真机通过 — AON 存活判据（ADR-024）

**状态**：✅ **已实施**（Code Agent，devlog `20261225_1629`；Document Agent 复核）。`config/modules/aon.yaml` 增 `liveness.*`；`aon_capture` 重写（`_ChannelWatch` listener 跨 chunk 字面匹配 + `_monitor` 超时立即 FAIL + finally/teardown 移除）；`liveness` 缺省退化纯保活；数组 31 测 OK、`discover` 227 仅 1 既有基线失败（x0_cam photo 6≠8）；真机 `logs/aon/20261225/20261225_163035` PASS（uart0 命中 20 / uart2 命中 19）。**口径**：ADR-024 原「零 TX」，ADR-025 起修订为「init 零 TX + 采集期定时 uart0 memtrace」。

**需求（用户 2026-12-25）**：AON 采集期间持续检测两个串口的判据串，**超过配置时间未收到 → 判定死机**；两条判据语句**不写死、放配置文件**：
- uart0：`Capture completed successfully.`
- uart2：`AON send cmd: ch2=0xa5c00401 (cmd=4 param=1)`

**决策**：[ADR-024](../02_design/decision_record/ADR-024-AON存活判据.md)（Accepted·已实施）。
**任务单**：[code_task_aon存活判据.md](../03_development/archive/code_task_aon存活判据.md)。
**基线证据**：[test_report_20261225_AON双串口基线观测.md](../04_testing/test_report_20261225_AON双串口基线观测.md)（`logs/aon/20261225/20261225_155825`）。

**注意**：ADR-024 已真机通过 → 当前 P0 已推进为 ADR-025（memtrace 定时）；ADR-024 的 TODO（timeout/grace 终值、立即 FAIL、共用 timeout、pattern 仅字面）仍低优先待确认。

---

## ✅ 已实施·真机通过 — AON 双串口模式（ADR-023）

**状态**：✅ **已实施**（Code Agent，devlog `20261225_1536`；Document Agent 复核）。离线 20 新测 OK；`--scenario aon --dry-run` exit 0。**真机通过**（`logs/aon/20261225/20261225_155825`：两串口打开、零 TX、`uart0.log`+`uart2.log` 落盘、`serial.log` 空 0 字节、power_switch 未探测、PASS）。基线观测见 [test_report_20261225_AON双串口基线观测.md](../04_testing/test_report_20261225_AON双串口基线观测.md)。

**需求（用户 2026-12-25）**：新增 AON 模式，在 `config/aon.yaml` 配置 `uart0`/`uart2` 两个串口；启动时**同时打开两串口**，保存**两份日志（`uart0.log`/`uart2.log`）**；本次**不发任何命令**；`power_switch` 能力接线但**不启用**；不影响现有其它模式、不破坏当前架构。**方案 A + Q1~Q6 已确认**。

**决策**：[ADR-023](../02_design/decision_record/ADR-023-AON双串口模式.md)（Accepted·已实施）。
**任务单**：[code_task_aon双串口模式.md](../03_development/archive/code_task_aon双串口模式.md)（含锚点、验收、红线）。

**实施要点**：
- 配置：`ATS/config/aon.yaml`（`uart0`/`uart2` 显式端口，均 2000000；`power_switch.enabled: false`）+ `ATS/config/scenarios/aon.yaml`（prepare `aon_dual_serial_init`+`power_switch_init`，tasks `aon_capture`，cleanup `power_switch_close`+`aon_dual_serial_close`）+ `ATS/config/modules/aon.yaml`（`capture_duration`）。
- `uart0`=`ctx.console`（后续 uart0 定时发 `mentrace`，**本次不实现**）；`uart2`=`ctx.aon_uart2`；启动只 `open()`、零 TX。
- 日志：AON 写 `uart0.log`+`uart2.log`；非 AON 仍 `serial.log`（不产生 uart0/uart2 日志）。
- `aon_capture` 占位模块按 duration 保活采集（零 TX）；`power_switch.enabled: false` 时即使 `system.yaml enabled: true` 也不探测；启用时候选排除 uart0/uart2。
- 旧原型残留（`tests/aon_demo/`、`logs/aon/`、旧 pyc）已清理。

**⏳ 待确认（低优先）**：
- `capture_duration` 默认 60s（可配，TODO-CONFIRM）。
- `upload.artifacts` 是否追加 `uart0.log`/`uart2.log`（本次不改）。
- AON 场景下 `init_logger` 仍创建空 `serial.log`（是否接受该空文件）。
- AON `power_switch` 显式端口分支未做「不得等于 uart0/uart2」校验（未来启用时需补）。

---

## 🔴 P0 — photo 拍照时间异常检测（**已实施·待真机**）

**状态**：✅ **已实施**（Code Agent，devlog `20261222_1401`；Document Agent 复核通过 → 需求文档 §10）。离线 11 测 OK + 真机日志回放 40 拍全部解析正常（比值 0.78~0.98、无 ⚠）。**真机实跑待确认**（跑一轮 stress 看 report detail 渲染）。
**实施落点**：`drivers/photo_commands.py` 4 正则 + 3 缺省常量；`modules/photo.py` `_check_photo_time` + `_mk(extra)`；`photo.yaml` 3 键；`tests/test_photo_time_check.py`（11 例）。**不改判据链路**（Q4：异常只追 detail）。

**需求（用户 2026-12-22）**：每次拍照的成功路径上，额外做一次「拍照耗时是否异常」检测——从本次拍照串口输出解析固件时间戳/帧计数，按公式 `理论时间=(frame_conv+frame_num)*1.3*33ms`、`(encDone-strmOn)us > 理论时间` 判异常。

**需求文档**：[新增需求_photo拍照时间检测.md](../03_development/archive/新增需求_photo拍照时间检测.md)（含 §3.4 真机取证、§10 复核结论）。
**任务单**：[code_task_photo拍照时间检测.md](../03_development/archive/code_task_photo拍照时间检测.md)（**Q1~Q8 全部定案**，已实施）。
**devlog**：[20261222_1401_photo拍照时间检测.md](../03_development/devlog/20261222_1401_photo拍照时间检测.md)。

**定性**：Level 1 模块内新增辅助判据，无需新 ADR；遵守 ADR-011（正则/常量沉淀 `photo_commands.py`，业务不内联）。

**定案口径（Q1~Q8）**：
- `strmOn`（本窗唯一）/ `SnapStream E`（本窗唯一）/ `frame_num`=**主图张数**（`total frames`）/ `encDone`=**末条 `lastPIC1`**；
- 公式 `actual=(encDone-strmOn)` vs `theory=(frame_conv+frame_num)*factor*frame_ms*1000`（factor 1.3 / frame_ms 33，可配）；
- **只打印不改判据**（Q4：异常仅追 detail，不改 PASS/FAIL）；开关 `photo_time_check` 默认开。

**判定**：定案口径下正常拍照比值 0.78~0.98（<1，不误判）；真机回放 40 拍全正常。

**⏳ 真机待办（仅剩）**：跑一轮 stress，确认 report 的 detail 列显示 `拍照耗时 … / 理论 … (比值 …)`，且异常样本出 `⚠ 耗时异常`（devlog 真机节待回填）。

**既有失败（另案）**：`test_x0_sentinel::test_scenario_loads_and_validates`（`x0_cam` photo 8→6，HEAD 07e53d1 引入，与本次无关）。

---

## 🔴🔴 P0 — x0 引导顺序与就绪语义（**鸡生蛋**，ADR-022，待实施·Code Agent）

**真机暴露（2026-12-16）**：x0 **只有 FACTORY 态有 `msh />`**，NORMAL 态只刷遥测（`msh` 0 次）→ `serial_init` 的 `wait_for_ready`（等 `msh />`）在 NORMAL 态**永等不到** → 60s 超时 → `raise` → **`factory_mode_enter`（送板进 FACTORY 者）永远到不了**。`x0_cam` 因此跑不起来，ADR-021 哨兵真机路径也**受阻未执行**。

**决策**：[ADR-022](../02_design/decision_record/ADR-022-x0固件引导顺序与就绪语义.md)（Accepted）。**任务单**：[code_task_x0引导顺序与就绪语义.md](../03_development/archive/code_task_x0引导顺序与就绪语义.md)。
**要点**：就绪语义/顺序**按 profile 分派**——x0 的 `serial_init` **只证存活（NORMAL 遥测信号 `[X0D] type=`）、不证 shell**（板真死仍 fail-closed）；`factory_mode_enter` **跨 reboot** 等 `current=FACTORY`+`phase=READY` + 容忍 `[VXOTA] BUSY`；`detect_port` 加 x0 指纹集（同根因）。旧固件**逐字不变**。
**待真机取证**：x0 存活正则 / x0 探测指纹 / NORMAL 态自检可回显 / reboot 窗口时长。

---

## 🔴 P0 — x0 固件命令前缀包络 + 工厂模式引导（阶段 1 已实施·待真机续跑 + 待修）

**需求**：适配新固件（`Build-MCU-094`，profile `X0_FACTORY`，`EVB_X0`）。**决策** [ADR-020](../02_design/decision_record/ADR-020-x0固件命令前缀包络与工厂引导.md)。**证据** [test_report_20261215](../04_testing/test_report_20261215_x0固件_app重构实测.md)（含 §十真机取证回填）。**指引** [test_guide_20261215](../04_testing/test_guide_20261215_x0真机验证.md)。

**阶段 1 已实施**（Code Agent，devlog `20261215_2107`）：`drivers/x0_envelope.py`（包络唯一来源）+ `SerialConsole.firmware_profile` + `scenario.firmware_profile` 分派键 + `factory_mode_enter` prepare 动作 + utest case 集 8→10；离线 147 tests OK。**ADR-021 方案 A 也已实施**（devlog `20261216_1602`，164 tests OK；真机受阻于上述鸡生蛋，未执行）。

**✅ 真机已确认（2026-12-16）**：
- **范围收窄**：本固件**无 WiFi / 无 eMMC / 无 FTP / 无推流（RTMP）**，具备 `echo` + 拍照 + 录像 + utest → **不测 WiFi/FTP/eMMC/推流**。
- **photo/video 完成串 = 旧值不变**（`Capture completed successfully.` / `Video recording completed successfully.`），**无存盘路径打印** → `*_EXPECT` 基本无需改。
- **utest `x0 media vx utest_run <case>` 实测跑通**，result 行正则复用旧值。
- **工厂就绪判据 = `current=FACTORY` + `phase=READY`**；**首次进入触发整板 reboot**（`reboot=1`），重启窗口内回 `[VXOTA] op=BUSY rc=-101`（中间态）。
- **`--terminal` 自动探测失效**（脚本侧），`--port COMx` 可绕过。
- **🔴🔴 x0 固件不识别 `echo`（含带引号，5/5）** → `exec_sync` 哨兵机制不可用 → 已拍板方案 A（ADR-021）。

**待修/待确认（按优先级）**：
1. 🔴🔴 **【架构级·鸡生蛋，先做】** **x0 NORMAL 态无 shell → `serial_init` 卡死**。决策 [ADR-022](../02_design/decision_record/ADR-022-x0固件引导顺序与就绪语义.md)（Accepted）；任务单 [code_task_x0引导顺序与就绪语义.md](../03_development/archive/code_task_x0引导顺序与就绪语义.md)。**这是当前总阻塞**（ADR-021 哨兵真机路径也被它挡住）。
2. 🔴🔴 **【架构级，已拍板方案 A·已实施待真机】** **x0 不识别 `echo` → `exec_sync` 哨兵不可用**。决策 [ADR-021](../02_design/decision_record/ADR-021-x0固件exec_sync哨兵定界失效与替代方案.md)（Accepted）；任务单 [code_task_x0_exec_sync哨兵方案A.md](../03_development/archive/code_task_x0_exec_sync哨兵方案A.md)（含 `x0_cam.yaml`）。已实施（devlog `20261216_1602`，164 tests OK），**真机待（需先解鸡生蛋）**。
3. 🔴 `imu_commands.TESTCASE` `imu_test`→`imu_probe`（用户已确认；**确定性缺陷**）。
4. 🔴 `detect_port`/`_probe_port_baud` 适配新固件（**并入 ADR-022 D5**：NORMAL 态无 `msh />` → 加 x0 指纹集）。
5. 🟡 `factory_mode_enter` 就绪正则收紧含 `current=FACTORY` + 等待窗口覆盖 reboot + 容忍 `[VXOTA] BUSY`（**并入 ADR-022 D4**）。
6. 🟡 `serial_init` 把解析出的 profile 回写 `ctx.firmware_profile`（包络与引导同源）。
7. ⏳ **回填 B5 utest `BUSINESS_RES`**（§10.6 业务串已取，`imu_probe`/`key`/`pmic_rw`/`cam`/`led` 落地）。
8. ⏳ **`x0_cam.yaml`**（已在 ADR-021 任务单交付；真机需先解 ADR-022）。

**✅ 真机已取（B5，§10.6）**：9 个 utest case 的**业务串 + 耗时**已全取（`imu_probe`/`pvt_test`/`pmic_rw`/`efuse_test`/`cam_test`/`pvt_auto_test`/`flash_xip_speed`/`led_test`/`flash_read`；全部 PASSED，慢者为 `cam_test`≈7.1s / `led_test`≈6.0s / `pvt_auto_test`≈4.0s，现超时值均够）→ 可回填 `BUSINESS_RES`。
**仍未决**：**utest 总数 16 完整清单**（`utest_list` 不可枚举，§10.5）；**ADR-022 待真机取证项**（x0 存活正则 / 探测指纹 / NORMAL 自检 / reboot 窗口）。

---

## 🔴 P0 — 收尾去交互化：删除问题询问 + 全终止路径自动上传（待实施·Code Agent）

**需求（用户 2026-12-11）**：`main.py` 收尾有阻塞式 `input()`（问「本次测试有什么问题？」，回车跳过），挡在 `upload_run()` 之前，导致上传必须人工按回车。要求**彻底删除**该询问，正常 / 异常 / 停止后**无需人工输入**即自动上传。

**决策**：[ADR-019](../02_design/decision_record/ADR-019-收尾去交互化与自动上传.md)（Document Agent 定稿）。
**任务单**：[code_task_去交互化收尾自动上传.md](../03_development/archive/code_task_去交互化收尾自动上传.md)（含精确锚点、验证、边界）。

**要点**：
- 删 `main.py` 的 `_record_test_problem()` + 调用 + `problem_root` 解析（`_resolve_output_dirs` 返回值回退为二元组）。
- 收尾顺序调整为 `gen_report → close_run_logs → upload_run → close`（`close_run_logs` 仍在 `upload_run` 前，ADR-017 红线）。
- `Ctrl+C` 停止：`runner.py` 置中断标记，`execution_state` 由 `completed` 修正为 `aborted`。
- `logs/<场景>/problem/` 产物不再产生；`grep -rn "problem_root\|_record_test_problem" ATS/` 应 0 命中。
- 保留 WiFi 交互；不动上传协议/清单/退出码语义。

---

## ✅ 已实施·待真机 — `stress` 场景启用板卡健康监测（monitor-only）

**已实施（Code Agent，2026-12-15，devlog `20261215_1548`）**：`stress.yaml` 接线 monitor-only 健康监测（`health_monitor.enabled:true` + prepare `health_monitor_start` + cleanup 首位 `health_monitor_stop`），`power_switch_init`/`application/`/`runner.py`/`board_health.yaml`/契约校验零改动；离线 `--dry-run stress` exit 0 + `--list-scenarios` 正常；**真机（正常路径回归 + 死机路径）待验证**。

**需求（用户 2026-12-15 拍板方案 A）**：`stress.yaml` 接入**仅监测**健康监测——死机识别后 FAIL + 中止，**不自动恢复**。

**背景（真机 `logs/stress/20261211/20261211_225644`）**：板子在 `02:27:15` 静默型挂死（cycle 13 `photo[heif-3m]`），脚本**盲发 953 条命令、约 2h10m**（video FAIL 448 / rtmp 28 / photo SKIP 215），通过率跌至 30.7%。**健康监测从未运行**：`stress.yaml` 未声明 `health_monitor` → `enabled=false` → `ctx.board_health_monitor=None` → Runner `_recovery_checkpoint` 直接跳过。当前唯一启用健康监测的场景是 `recovery_validation.yaml`（配置缺口，非代码缺陷）。

**任务单（已归档·已完成）**：[code_task_stress启用健康监测monitor-only_已完成.md](../03_development/archive/code_task_stress启用健康监测monitor-only_已完成.md)（含精确锚点、验收、边界）。

**要点（纯场景配置，Level 1，无需新 ADR）**：
- `stress.yaml` 增 `health_monitor.enabled: true`；**不增 `recovery` 块**（monitor-only）。
- prepare 末尾加 `health_monitor_start`；cleanup 首位加 `health_monitor_stop`。
- 预期：死机后 SUSPECTED → probe `confirm_failures:3` 次 → UNRESPONSIVE → `board_health FAIL` + `ScenarioAbort`（"最多发 3 次就停"）。
- **前置风险已降**：BUG-007（FTP 盲区假 SUSPECTED）A+B 已离线修复（devlog `20261009_1051`，51 测过），但其真机回归待做；`inactivity_timeout:60s` 未与 photo 下载静默对齐，若真机见无害 SUSPECTED → 阈值校准（不改本任务）。

---

## ✅ 已完成 — photo 缩略图套用主图大小阈值致全模式假 FAIL（BUG-008）

**已修复 + 真机验证通过**（devlog `20261105_1116`，Document Agent 复核）。

- **原现象**：真机 `20261104_182626` 跑完 56 cycle，277 条 photo FAIL 全部为 `文件过小 …_thum.jpg 校验失败`；
  主图 2966 张 0 失败、448 张缩略图全部可解码（480×360，`FF D9` 结尾）。产品功能正常，属判据假 FAIL。
- **根因**：`_list_jpgs()` 把固件缩略图 `*_thum.jpg` 与主图混为一类，`_verify_jpeg()` 统一套用
  `photo_min_size_kb: 10`；缩略图亮场景仅约 9KB。
- **修复**：`_classify_image()`（main/thumbnail/heif）+ `_min_kb_by_kind()` 分档阈值；
  新增 `photo_thumb_min_size_kb: 4`、`photo_heif_min_size_kb: 4`（主图仍 10）。判据红线未变。
- **验证**：71 单测 OK；真实产物回放 fail=0；真机 `20261105_133805` 58 cycle → photo **636 PASS**，
  `_thum.jpg 校验失败` 与 `文件过小` 均为 **0**。

**遗留 TODO-CONFIRM（新开，不在 BUG-008 内）**：`single 480p` 主图实测最小 **10240B，距 10KB 阈值为 0**
（413 张中 34 张 ≤11264B），画面更简单时会假 FAIL。需人工拍板：单独为低分辨率主图设档 / 下调该档阈值 /
改「格式头 + SOF 尺寸」判据。详见 [BUG-008](../03_development/bugfix/BUG-008-photo缩略图套用主图大小阈值致误判FAIL.md)「遗留 TODO-CONFIRM」。

---

## ⚪ 范围外（不处理）— 压测把 eMMC 写满，后半程 photo/video/rtmp 全失败

> **决策（用户 2026-11-06）：eMMC 容量不属脚本职责，暂不处理。** 本节仅作为事实留档，
> 防止后续 Agent 把 cycle 53 后的 60 条 photo FAIL 误当判据 bug 排查。**不要派任务给 Code Agent。**

**现象（真机 `logs/stress/20261105/20261105_133805`，58 cycle）**：eMMC 剩余 29.62GB → 0（约 0.53GB/cycle），
串口 125 条 `eMMC full: not enough free space (0KB free, need 3072KB)`。cycle 53 起 video/photo/rtmp 连锁失败：
photo 60（全「拍照未完成保存」）、video 59、rtmp 5。**photo 阈值类失败为 0**（BUG-008 修复有效，与本现象无关）。

**定性**：固件行为正确（拒绝写入并明确报错），脚本 FAIL 也是正确行为。不是脚本判据缺陷。

**脚本行为不变**：`preclean` 仍只做 `cd /` + stop video，不查容量、不执行 `clean_emmc`、不自动清理。
运行前如需干净环境，由人工决定是否 `--format`（`emmc.format: true`，mkfs+mount）。

**对压测的影响**：单轮约 0.53GB，58.7GB 盘约 53 cycle 饱和。如需长跑，由人工控制 `loop.count`。

---

## 🔴 P0 — 固件命令族改为 `cam_run`（待实施·Code Agent）

**需求（用户 2026-11-10）**：固件已将 photo/video/rtmp 的启动停止命令改为 `cam_run` 命令族，同时 **`cam_set` 之后不再打印设置成功信息**。

| 动作 | 旧 | 新 |
|---|---|---|
| 开始拍照 | `dfs_capture_start` | `cam_run photo` |
| 开始录像 / 停止录像 | `dfs_video_start` / `dfs_video_stop` | `cam_run video start` / `cam_run video stop` |
| 开始推流 / 停止推流 | `rtmp_video_start <url>` / `rtmp_video_stop` | `cam_run live start <url>` / `cam_run live stop` |

**任务单**：[code_task_cam_run命令族迁移.md](../03_development/archive/code_task_cam_run命令族迁移.md)（含精确锚点、验收标准、禁止做法）。

**影响面（已核实）**：改动仅落在 5 个协议常量（`drivers/photo_commands.py`、`video_commands.py`、`rtmp_commands.py`），业务层全走 `commands.*` 引用，架构不变，**无需新 ADR**（ADR-011 既定范式）。

**三项已拍板（用户 2026-11-10）**：
1. **业务完成字符串无变化** → 6 条 `*_EXPECT` 一律不改，只改命令字面量；
2. **`cam_set` 不改名**（`cam_set photo` / `cam_set video <组合>` / `cam_set live bitrate` 保持原样）；
3. **`cam_set` 判据加固本次不做**（静默失败风险记入 known_issue，待后续决策）。

---

## 🔴 P0 — `cam_set video` 全参数排列组合（**语法修正 ✅ 已实施；矩阵待真机**）

**原则（用户 2026-11-10 已定）**：每条参数显式写全，每种取值组合单独一条 task，全排列。

```text
# 关键字式（2026-11-23 真机实测确认固件唯一接受；旧位置式已被拒）
cam_set video <res> fps <N> eis <N> format <h264|h265> bitrate <N> gop <N> vui <N>
```

**✅ 语法修正已实施（2026-11-23，devlog `20261123_1340`）**：`drivers/video_commands.py` 的 `VIDEO_SET_COMMAND` 已由位置式改为**关键字式**（`{res} fps {fps} eis {eis} format {codec} …`）；`VIDEO_FPS_FORCED` 已补 `1080p`（真机：1080p 不支持 fps60）；`video_matrix.yaml` 随之重生成（168→150 条）。证据见 [test_report_20261123](../04_testing/test_report_20261123_video关键字式60组合实测.md)。

**任务单**：[code_task_cam_set视频参数矩阵.md](../03_development/archive/code_task_cam_set视频参数矩阵.md)（**注：其 §2/§4.1 的命令形为旧位置式，实施时以本条关键字式为准**）。

**最终取值域（方案 A，三项已拍板）**：

| 参数 | 取值 | 数量 |
|---|---|---|
| `res` | 4k / 3k / 1080p / sd1080p / 720p / 480p | 6 |
| `fps` | 30 / 60（**4k、3k 也支持 60**） | 2 |
| `eis` | 0 / 1 / 2；3k 仅 2 | 16 |
| `codec` | h264 / h265 | 2 |
| `bitrate` | **8000000（单值）** | 1 |
| `gop` | **30（单值）** | 1 |
| `vui` | 709 / 6010 / 6011 | 3 |

→ **合计 192 条 / 约 1.2 h 纯录像**（`N = 2×2×1×1×3×16`）。

**实施要点**：
- `video_commands.py` 移除 `VIDEO_PROFILES`/`resolve_video_profile()`，改为 `VIDEO_RESOLUTIONS/VIDEO_FPS/...` 常量 + `VideoParams` 数据类 + `resolve_video_params()` 校验；
- `video.py` 参数接口 `video_resolution` → `video_params`（7 键必须写全，`_merge()` 是浅合并）；
- 新增 `scripts/gen_video_matrix.py` 生成 `config/scenarios/video_matrix.yaml`（192 条）；
- **`busy` 止血**：`VIDEO_SET_ERROR` 增加 `\bbusy\b`（原文待用户后续提供，只改这一处常量）；`preclean` 补幂等 `cam_run live stop`；
- 旧尺寸变体（2016×1034 / 1600×900 / 800×600 / 1296×2304 竖屏 / `hd1080p`）按已移除处理，6 个既有场景改 representative 组合（`video_size_traverse.yaml` 归档）。

**遗留**：`busy` 日志原文待真机观察；新 6 档实际 w×h 待 ffprobe 校准（当前一律 0，不做尺寸断言）。

### 同批附带任务单（2026-11-23）

- [code_task_video_only场景.md](../03_development/archive/code_task_video_only场景.md) — 新增 `video_only.yaml`：仅录像不下载、43 条真机实测可用组合、每条 3s（Level 1）。**前置依赖**：本条 Level 2 语法修正先落地。**✅ 已实施并真机 43/43 PASS（devlog `20261123_1340`）**。
- [code_task_stress录像命令替换.md](../03_development/archive/code_task_stress录像命令替换.md) — 把 `stress.yaml` 现有 6 条 video 替换为 43 条实测可用集（Level 1）。**✅ 已实施（devlog `20261123_1358`）**：43 条全 `ftp_download: false`、删 4k、删除 `video_integrity` task；离线校验通过（未真机）。

---

## 🔴 P0 — `cam_set photo` 参数结构化（**已定型，待 Code Agent 实施**）

**需求（用户 2026-11-19，固件串口日志）**：固件 `cam_set photo <mode> [size <SIZE>] [num]`；裸 token 被当 `num`（fps），设尺寸**必须带 `size` 关键字**。现脚本发的 `single 12m`/`single 1080p` 均非法（静默回落到 12m/30）。

**决策**：用户拍板 **方案 B（photo 参数结构化）**。接口由 [ADR-018](../02_design/decision_record/ADR-018-photo参数结构化.md) 定型（Status=Accepted）。
**任务单**：[code_task_photo_size关键字显式化.md](../03_development/archive/code_task_photo_size关键字显式化.md)（Level 2）。

**要点**：
- `photo_modes` 元素由字符串尾巴 → 映射 `{mode, size}`（**硬切**，字符串元素报 `PhotoParamsError`，不双读）。
- **命令形式 `cam_set photo <mode> size <size>`，对 mode × size 全枚举 = 6 × 7 = 42 条；不建模/不发送 `num`。**
- 协议层 `photo_commands.py`：+ `PhotoParams(mode, size)` / `resolve_photo_params()` / `PHOTO_MODE_NAMES` / `PHOTO_SIZES`；− `PHOTO_SET_COMMAND` / `PHOTO_MODES`。
- 模块层 `photo.py`：走 `params.command` 下发；报告名/本地目录用无空格 `params.key`（`auto-12m`/`single-1080p`）；默认回退 `[{"mode":"auto","size":"12m"}]`。
- 新增场景 `photo_matrix.yaml`（**单 photo task 遍历 42 元素**）；既有 5 个场景 photo_modes 改结构体子集（见任务单 §4.4）。
- **`config/modules/photo.yaml` 默认值必须同批结构化**（否则 normal/aging/no_network 未 override 场景命中字符串报错）。
- 判据/超时/下载零改动；`size→fps` 不校验不断言。

**⚠ 工作区漂移**：当前分支工作区有**一版未提交的含 `num` 实现**（`photo_commands.py` 的 `PhotoParams(mode,size=None,num=None)`、配置 `{mode: hdr, num: 0}`、`tests/test_photo_params.py` 的 `test_hdr_with_num`），与修订版「无 num、size 必填」**不符**。Code Agent 须**删 num、补 size、按 42 条重做**，勿沿用。

**🔴 真机实测（2026-11-20）：42 条不可全枚举，收缩到 12 条** —— 逐条实测 42 组合：15 可拍成功、12 条被固件拒（`does not support <mode> (supported: single)`）、10 条 `cam open failed`、5 条 `fcov` 持续取流锁死板子。**`8m/w8m` 小概率整板 panic，`fcov` 必毒 → 排除**；用户另定 `single 3m`/`heif 8m`/`heif 720p` 「暂不支持」（实测 PASS，策略暂缓）→ **最终纳入 12 条**。详见 [test_report_20261120_photo_mode_size全枚举.md](../04_testing/test_report_20261120_photo_mode_size全枚举.md)、[ADR-018](../02_design/decision_record/ADR-018-photo参数结构化.md)。

**🔴 已就绪的两个场景落点任务单（Code Agent，与本条同批）**：
- [code_task_photo_only收缩为可用命令.md](../03_development/archive/code_task_photo_only收缩为可用命令.md)（`photo_only.yaml` → 12 条 + loop 20 轮）
- [code_task_stress_photo替换为可用命令.md](../03_development/archive/code_task_stress_photo替换为可用命令.md)（`stress.yaml` 删原 photo task → 12 条）

**遗留（非阻塞）**：photo `cam_set` 非法 size / busy 拒绝串（`does not support`/`rejected: busy`）未被 `_ERROR_RE` 识别 → 静默当成功（观测性缺口，另案）；`8m/w8m` 是否永久跳过、`fcov` 是否单列场景、"暂不支持"3 条何时恢复 —— 见 test_report §七 TODO-CONFIRM。

---

## 🔴 P0 — recovery 冷启动改「先下电 → 再上电」（待实施）

**需求（用户 2026-09-30）**：recovery 模式下每次脚本第一次运行时，串口控制器当前是「先发上电命令」，调整为「先发下电命令，再发上电命令」，使板子从确定的下电状态启动（而非假设已带电、直接上电可能是空操作）。

**现状**：`ATS/core/scenario_manager.py` `_action_power_switch_init` 中，冷启动帧序列 = `detect_power_switch()`（发上电帧识别控制器）+ `ps.power_on()`（再发上电确认），全程只有上电、无下电。

**方案（已定稿·严格校验）**：
- 识别控制器后，把 `ps.power_on()` 改为复用 `ps.reboot_checked()`：`下电验合法帧 → 延时(reboot_delay 电容放电) → 上电严格验 ON`。
- **探测阶段不动**（`detect_power_switch` 发上电帧回 ON 是识别判据，改先下电就识别不了控制器）。
- 保留 `required` 的 fail-closed 语义：recovery 必需时失败抛 `ScenarioError`；非必需时只 warn 继续。
- 需在 `_action_power_switch_init` 顶部 import `PowerSwitchError`（当前只 import `detect_power_switch, _accessible_ports`）。

**验证**：
1. recovery_validation 首次运行：`power_switch.log` 帧序列应为 `下电 A0 01 02 A3 → 延时 → 上电 A0 01 03 A4`，且下电回合法帧、上电严格回 ON。
2. 冷启动后 `serial_init` 能正常等待 EVB UART 枚举（下电再上电后板子重新 boot）。
3. `power_switch.enabled=true` 但非 recovery 场景（如 stress）回归：失败只 warn 不影响流程。

---

## 🔴 P0 — power_switch_init 误改 EVB 串口波特率致 WiFi 零响应（已修复·待真机）

**现象（真机 stress，2026-09-30 日志 `logs/stress/20260930/20260930_134705`、`20260930_134522`）**：`power_switch.enabled=true` + `serial.port=auto` 时，`power_switch_init` 在 `serial_init` 之后跑，把**已打开的 EVB 串口**（如 `/dev/ttyUSB2`）误当上下电控制器候选，以 115200 发二进制帧 `A0 01 03 A4`。Linux tty 波特率是设备级（termios）持久状态，探测句柄 close 后波特率不回退 → EVB 串口实际变 115200，而 `SerialConsole` 仍自认 2000000 → 后续 `wifi join` 零响应 30s 超时，WiFi/FTP 全挂。

**触发条件**：① `serial.port=auto`；② `power_switch.enabled=true`；③ prepare 顺序 `serial_init → power_switch_init`（stress/normal/aging）；④ 候选串口含 EVB（控制器未接、只剩 EVB 一个串口时必中）。

**临时规避**：关 `power_switch.enabled`（false）或显式写死 `serial.port`，两者皆可。

**根因（脚本侧，非固件）**：`ATS/core/scenario_manager.py` `_action_power_switch_init` 的 `exclude` 只排除显式配置的 `serial.port`，未排除 `serial_init` 已实际探测出的 `ctx.console.port`。

**修复方案（Code Agent）**：在 `exclude` 里补上 `getattr(getattr(ctx, "console", None), "port", None)`，用 `getattr(..., None)` 保证冷启动（`power_switch_init` 先于 `serial_init`，console 为 None）零影响；并保留显式 `serial.port` 排除逻辑（去重）。

**验证**：
1. 离线：mock `ctx.console.port="/dev/ttyUSB2"` + `_accessible_ports()=["/dev/ttyUSB2"]`，断言 `detect_power_switch` 收到空 candidates（不再对该端口探测）。
2. 真机：只接 EVB、不接控制器，`power_switch.enabled=true` + `serial.port=auto` 跑 stress，确认 `wifi_connect` 正常拿到 `Got IP address`。
3. 回归：recovery_validation（冷启动顺序 `power_switch_init → serial_init`）仍能正常探测控制器。

详见 [known_issue.md](known_issue.md)「脚本侧已知问题」表。

---

## 🟡 P1 — 板卡健康监测与可插拔恢复机制（ADR-016，恢复链真机通过·边界用例待补）

设计：[ADR-016](../02_design/decision_record/ADR-016-板卡健康监测与可插拔恢复机制.md)（Document Agent，2026-09-21 定稿）。主体代码已实施（devlog `20260921_1820`），三轮验收闭环修复（devlog `20260922_1330`/`1404`/`1423`）+ 冷启动/串口生命周期修复（devlog `20260922_1603`）+ BUG-006 修复（devlog `20260923_1110`）已完成，37 个 unittest 全过。

### ✅ 真机已验证（2026-09-23）

| 项 | 结果 | 证据 |
|----|------|------|
| 冷启动 | ✅ | `20260923_101525`：`power_switch_init → serial_init` 顺序生效，先上电再等串口 |
| 死机检测 + 主动确认不误判（TC-BH-003） | ✅ | FTP 下载静默 60s → SUSPECTED → probe 成功 → HEALTHY |
| 完整 PowerCycle 恢复链（拔电源复现） | ✅ | `20260923_111113`：UNRESPONSIVE → OFF/ON → serial_reconnect（直接重连）→ board_ready（fresh-ready）→ health_check → WiFi → FTP → retry_current_task，video 重跑 |

### 待续真机（边界用例，不阻塞核心恢复能力）

1. **TC-BH-001/002**：monitor/recovery 全关回归；仅 Monitor（UNRESPONSIVE 留痕不 PowerCycle）。
2. **TC-RCV-002~005**：PowerSwitch 不存在报 BackendUnavailable；RTMP 单模块故障不误升级 PowerCycle；max_attempts 耗尽真正 abort；Context 失效重建。
3. **真重枚举探测路径**：拔 EVB USB-UART 线再插回（端口真消失），验证 `_detect_evb_with_wait` 探测分支仍正确（当前真机只验证了「端口未消失直接重连」分支）。
4. **真机校准**：`inactivity_timeout`（当前 60s 对 FTP 大文件下载静默偏敏感，已观测到无害 SUSPECTED）/ `reboot_delay` / `power_on_detect_timeout`；`power_switch.port` / `serial.port` 稳定 by-id 路径。

### 真机观察命令（设计文档 §30）

`dmesg -w` / `udevadm monitor` / `watch -n 0.2 'ls -l /dev/ttyUSB* /dev/ttyACM* /dev/serial/by-id/*'`；ATS 日志 `serial.log`/`power_switch.log`/`recovery.log`/`run.log`。

### 能力边界（不变，已同步 known_issue）

当前只识别「串口静默型整板无响应」；`reboot_checked` 的 OFF 判据目前只要求合法状态帧；若真机确认 EVB UART 不重枚举，`serial_reconnect` 退化为幂等 reopen（仍正确）。

### 权威依据（历史留档）

[第一轮验收](../03_development/archive/ADR016_实现验收问题清单与修复建议.md) · [第二轮验收](../03_development/archive/ADR016_第二轮验收新增问题与修改建议.md) · [第三轮验收](../03_development/archive/ADR016_第三轮验收问题与修复建议.md) · [冷启动/串口生命周期修复设计](../03_development/archive/ADR016_电源控制冷启动与串口生命周期修复设计.md) · [BUG-006](../03_development/bugfix/BUG-006-serial_reconnect探测与旧句柄冲突致恢复失败.md)。

---

## 🟡 P1 — 健康监测 FTP 盲区致录像启动即被打断（BUG-007，待修复）

**现象（真机 2026-10-08，日志 `logs/recovery_validation/20261008/20261008_164543` cycle 37）**：video[hd1080p_2]（duration 20s）在 `dfs_video_start` 后录像只跑约 54ms（0 帧，`Record Stop Success: total frames = -1`），被补发 `dfs_video_stop` 终止，产物 0KB → `文件过小 0KB < 100KB` FAIL。板子本身健康：任务返回后安全点自检 `串口自检通过 / 健康确认通过`，且上一视频 hd1080p_1 刚录满 22.5s。

**根因（脚本侧，两缺陷叠加）**：
1. **FTP 盲区**：健康监测只订阅串口 RX，而 video 发 `cam_set` 前先 `_list_video_dirs(ftp)`（WiFi/TCP 无串口输出）；cycle 37 `/emmc/VIDEO` 已约 440 目录，FTP LIST 阻塞 ~50s 超 `inactivity_timeout:60` 剩余窗口 → watchdog 误判 SUSPECTED 并 `request_recovery()`。
2. **恢复标志未清**：`clear_recovery()` 只在安全点触发，SUSPECTED 置位后直到模块返回前无清除机会；`cam_set`/`dfs_video_start` 成功回显（事实已健康）但标志仍在 → `runtime_control.wait(20)` 第一轮即返回 → 录像被打断。

**修复方向（Code Agent，详见 BUG-007）**：① 成功回显处（`dfs_video_start` 成功到 `wait()` 前）清一次已事实失效的恢复标志；② 让 Monitor 感知 FTP/网络事务活跃也算有响应（消除盲区）；③ `inactivity_timeout` 与 FTP LIST 时长解耦后再校准阈值。

**红线**：业务模块仍不得直接执行 recovery，只可「提前结束等待 / 清已失效标志」，恢复决策与执行归 Runner/RecoveryCoordinator；listener 内禁 IO。

详见 [BUG-007](../03_development/bugfix/BUG-007-健康监测FTP盲区致录像启动即被打断.md) · [known_issue](known_issue.md)「脚本侧已知问题」表。

---

## 🔴 P0 — serial_console.exec_sync 长时压测误判（已实施·待真机）

**现象（真机 stress 压测，2026-09-18 日志 `logs/stress/20260918/20260918_163736`）**：压测约第 26 轮起（06:48，RTMP 推流 10 分钟结束后回到 photo），photo/video 的所有 `cam_set photo|video <mode>` 全判 `[FAIL] 设置模式/设置录像组合 失败`，此后每轮持续 FAIL；photo 因第一步 cam_set 失败提前 return，**不再发 `dfs_capture_start`**（用户观察到的「06:09:52 后只发 cam_set photo 不再发 capture」即此）。

**根因（脚本侧，非固件）**：`ATS/core/serial_console.py` 的 `exec_sync` 用字符串前缀切片定位「命令后新输出」：

```python
# _wait_pattern
new = full[len(start_snapshot):] if full.startswith(start_snapshot) else full
```

环形缓冲 `deque(maxlen=65536)` 长时间压测后滚满，命令执行期间（snapshot→哨兵）任何新数据都会顶掉头部，`full.startswith(snapshot)` 恒为 False → `new = full`（整个缓冲，混入 RTMP 阶段残留）。`exec_sync` 无 expect 时 `_judge` 用 `_ERROR_RE`（含 `invalid`）扫 `resp_clean`，命中 RTMP 期间固件正常调试日志 `preset capCfg ... invalid, use default`（全 log 780 条）→ 误判 `success=False`。

**证据**：固件回显成功（`I/App Dfs: auto mode`、`product_w(1920)*product_h(1080) is 1080p`）+ 哨兵 1.6s 内完整出现（非超时），与 run.log 判 FAIL 矛盾；cycle 25 photo 全 PASS、cycle 26 起 photo+video 全 FAIL，失败点精确落在「RTMP 10min 结束→photo 首命令」。

**影响范围**：`ATS/modules/photo.py` L77、`ATS/modules/video.py` L102/L185 的 `exec_sync(cam_set...)` 均受影响。

**已实施**（devlog `20260920_1053`，方案 A）：快照定位从「字符串前缀」改「单调递增序号游标」（`deque(str)`→`deque(tuple[int,str])` + `_snapshot_seq`/`_buffer_text_since`），并收窄 `_ERROR_RE` 排除 `invalid[, ]use default` 相机正常 fallback。对外 API 不变，离线模拟滚满场景 PASS。

**待真机**：`python3 -m ATS.main --scenario stress --no-interactive-wifi` 跑至 26 轮以上（越过 RTMP 10min），确认 photo/video 不再「设置模式/设置录像组合 失败」。详见 [排查报告](../03_development/archive/串口环形缓冲满导致cam_set误判_排查报告.md)、[BUG-005](../03_development/bugfix/BUG-005-exec_sync环形缓冲滚满快照失效.md)。

## ✅ 已完成 — 串口上下电控制模块（ADR-015，已实施·真机通过）

设计已定：[ADR-015](../02_design/decision_record/ADR-015-串口上下电控制模块.md)（Document Agent，2026-09-18，Status=Accepted）。**已实施并真机通过**（devlog `20260921_1104` 实施 + `20260921_1330` 发帧读响应 + `20260921_1402` 独立日志 + `20260921_1436` 首轮误判修复；Code Agent，2026-09-21）：

- 新增系统边界 PC→控制模块→电源→EVB，封装 driver 能力 `ATS/drivers/power_switch.py`（`power_on()`/`power_off()`/`reboot()` 被动接口，不感知触发时机；读空响应自动重试一次）。
- 协议唯一来源 `ATS/drivers/power_commands.py`（ADR-011）：上电 `A0 01 03 A4`、下电 `A0 01 02 A3`、返回帧 `A0 01 <state> <sum>`（`01`=ON/`00`=OFF），波特率 115200，4 字节二进制帧；含 `is_valid_state_frame`/`frame_state` 判据。
- 端口区分：启用时对候选串口发上电帧，回 `A0 01 01 A2` 者=控制器，另一=板子；探测独立，`serial_init` 仍走 `detect_port` 找板子；候选端口排除 EVB 端口。
- 配置：`config/system.yaml` 增 `power_switch` 段（`enabled: false` 默认关，未启用零影响）。
- 生命周期：prepare `power_switch_init`（探测 + 长连接存 `ctx.power_switch`）/ cleanup `power_switch_close`（幂等关闭），normal/stress 已挂接。
- 通信独立留痕：`power_switch.log`（懒加载，仅启用时产生），与板子 `serial.log` 分离。
- 触发时机由另一独立模块 import 调用实现（本次不接，禁止耦合）。
- **真机已通过**：TC-PS-001 压测（30 周期 60 次切换）PASS，首轮误判已修复。
- **仍遗留（TODO-CONFIRM）**：`reboot_delay`（断电-上电间隔）默认值待接 EVB 板实测电容放电时间确定。

## 🔴 P0 — 新增录像组合 4k_0（已实施·待真机）

需求已整理：[新增需求_video新增4k_0组合.md](../03_development/archive/新增需求_video新增4k_0组合.md)（Document Agent，2026-09-18）。**已实施**（devlog `20260918_0100`）：

- `ATS/drivers/video_commands.py` 的 `VIDEO_PROFILES` 最前新增 `"4k_0": VideoProfile("4k_0", "cam_set video 4k 0", 0, 0, "待校准")`（TODO-CONFIRM）。
- 未接任何场景、未动 `BLOCKED_VIDEO_PROFILES` / `video.py` / Runner / Scenario。
- **待真机**：`cam_set video 4k 0` 后用 ffprobe 实测回填 `4k_0` 的 width/height/orientation，关闭 TODO-CONFIRM。

## 🔴 P0 — 新增检测串 `imu fmq overflow f=`（已实施·待真机）

用户 2026-09-18 需求：录像（video）与推流（rtmp）过程新增检测关键字符串 `imu fmq overflow f=`。**已实施**（devlog `20260918_0030`）：

1. `ATS/drivers/detect_strings.py` 追加 `"imu_fmq_overflow": DetectString("imu_fmq_overflow", r"imu fmq overflow f=", "imu fmq overflow f=")`。
2. `video.yaml` / `rtmp.yaml` 的 `detect_strings` 改为 `[tt_error, imu_fmq_overflow]`。

- 纯数据改动，业务代码零改动；字面串子串匹配（`=` 后数字不校验）、大小写敏感、跨 chunk 前缀自动推导。
- **待真机**：确认该字符串在固件日志中的实际形态（字符串与不校验数字已拍板，真机样本待补）。

## 🔴 P0 — 检测关键字符串集中化与配置选择（ADR-014，已实施·待真机）

设计已定：[ADR-014](../02_design/decision_record/ADR-014-检测关键字符串集中化与配置选择.md)（Document Agent，2026-09-18，Status=Accepted）。**已实施**（devlog `20260918_0010`）：

1. `ATS/drivers/detect_strings.py`：`DetectString`（key/pattern/label）+ `DETECT_STRINGS`（首条 `tt_error`，pattern 逐字不动）。
2. `ATS/modules/tt_error_monitor.py` → `string_hit_monitor.py`：`TTErrorMonitor` → `StringHitMonitor`（多 `DetectString` + 截断前缀自动推导 + 展示文案收敛进 `attach_to()`）。
3. `video.py` / `rtmp.py`：读 `detect_strings` 配置、挂/摘 listener、命中只追加 detail 不判 FAIL；删除两份 `_attach_tt_hits`。
4. `config/modules/video.yaml` / `rtmp.yaml`：加 `detect_strings: [tt_error]`。

**待真机**：命中文案与 report 展示需真机确认（离线 mock 已 PASS）。缺省（不写 detect_strings）不检测；新增任意 `DetectString` 无需改业务代码（已核实）。

## 🔴 P0 — 全部改动待真机验证

以下改动均已离线验证通过，**尚未真机验证**：

- Scenario 层重构 + 第四次交接 4 项改动（TX/RX 时间戳、exec_async 去哨兵、RTMP heartbeat、~~测试结束询问~~ **（2026-12-11 已由 ADR-019 删除，见顶部 P0）**）
- 20260824 改动：normal 移除重复 ftp task、修复 `--no-interactive-wifi` 断链、WiFi 职责重划（ADR-008）、depends 字段清理（ADR-009）
- 20260825 改动：ADR-010 PreviewManager 单例播放器源码已实施（design 层 devlog 留痕，见 [P1 验收项](#🟡-p1--adr-010-previewmanager-待真机验收)）
- 20260826 改动：
  - video 判据修复：`Save Video Successful` → `Video recording completed successfully.` + 路径从 `r.clean` 累积缓冲扫描（devlog `20260826_2321`；与 photo 判据修复同类的对称 bug，实测路径分块截断致 flaky）
  - 新增场景 `stress_traverse_photo_mode.yaml`：photo task 用 `override.photo_modes` 遍历全部拍照模式（`auto/single/mfnr/hdr_0~3`），其余与 stress 一致；`hdr` 模式名待真机核实（TODO-CONFIRM，见场景文件注释）
- 20260827 改动：
  - video 启动判据加 f_index 兜底：`Record Start` → `Record Start|f_index\s*=` + 失败分支补发 `dfs_video_stop` 清理（devlog `20260827_0721`）
  - ~~video 录像前暂时取消 `cam_set`（`if False:` 跳过，`TODO-TEMP-DISABLE-CAM_SET` 标记，后续恢复）~~ 已于 20260907 恢复（devlog `20260907_1848`）
- 20260831 改动：
  - 日志目录按「场景/日期/运行时间戳」三级分层（devlog `20260831_1032`）：所有场景日志统一 `logs/<场景>/<日期>/<run_ts>/`（去掉中间冗余 logs 层），报告也按天分（normal→`reports/<日期>/`、非 normal→`logs/<场景>/report/<日期>/`），problem 记录归入 `logs/<场景>/problem/<run_ts>.log`
- 20260917 改动：
  - photo 单拍新增 3 个分辨率变体（devlog `20260917_1620`）：`photo_commands.py` 的 `PHOTO_MODES` 枚举 +3 条含空格模式名（`single 1080p/720p/480p`），`stress.yaml` photo task `override.photo_modes` 7→10 项；命令模板 `str.format` 天然支持含空格模式名，`photo.py` 零改动；已核实 report 消费方对含空格 `name`（`photo[single 1080p]`）无解析副作用。**待真机核实**：固件是否接受 `cam_set photo single <res>` 三 token 写法（TODO-CONFIRM，与 `hdr_0~3` 同类疑问）
  - `stress.yaml` photo task 1→10 拆分（devlog `20260917_1634`）：各单模式 + `repeat:1`，搭骨架支持每模式独立 repeat（后续调某模式只改对应 task 的 repeat）；纯配置零源码改动，repeat=1 时与拆分前行为等价。**待真机**
  - video 新增 480p_1 组合（devlog `20260917_1659`）：`video_commands.py` 补 profile（640×480 横屏，TODO-CONFIRM）+ 解除禁用（保留空常量防 NameError），`stress.yaml` 插 480p_1 task，`video_size_traverse.yaml` 仅改注释，`video.py` 零改动。**待真机 ffprobe 校准预期宽高**；另用户手改 stress.yaml 全部 video task 为 `repeat:1` + `duration:20`（原 sd1080p_0/1 repeat=10、duration=10），随本次留痕

```bash
python3 -m ATS.main --scenario normal --no-interactive-wifi            # 先通正常链路
python3 -m ATS.main --scenario stress --no-interactive-wifi            # 再通压测循环
python3 -m ATS.main --scenario stress_traverse_photo_mode --no-interactive-wifi  # 遍历全拍照模式压测（先小 repeat 冒烟）
```

> **20260828 改动（commit `177976c`）**：
> - `stress_traverse_photo_mode.yaml` 参数调为冒烟值：`loop.count 20→200`、`photo.repeat 50→1`、`video.duration 180→20`、`rtmp.duration 600→20`（落地 P0 的「先小 repeat 冒烟」）。**注**：后续 `a9bf449` 已将 video/rtmp duration 调为 66s。
> - `system.yaml` WiFi 默认值改为 `ftp_test_2_4G`/`12345678`（历史候选 SW-test-2.4G/ftp_hw_2_4g/G-Demo 已注释）。
> - 场景注释与参数脱钩**已完成**（commit `199ad95`）：头部与 `repeat` 行注释去掉写死的时长/次数，改为「自行按需配置」，纯注释不动参数。

## 🟡 P1 — H265 视频完整性检测模块（已实施·离线验证通过，待接线 + 真机）

需求已评审：[新增需求_H265视频完整性检测模块.md](../03_development/archive/新增需求_H265视频完整性检测模块.md)（Document Agent，2026-09-02，结论：与现有架构无冲突，按模块扩展机制实现，无需新 ADR）。

- **已实施**（devlog `20260902_1339`）：`ATS/modules/video_integrity.py` + `ATS/drivers/h265_validator.py` + `ATS/config/modules/video_integrity.yaml` + `ATS/config/scenarios/video_integrity.yaml`；`modules/__init__.py` 追加 import 触发 `@register`。核心验收点全部通过：不改 core、不碰 video.py、无新增 ctx 契约、模块内 deep-merge（§7）、argv list + timeout/kill 内存安全、单个 aggregate TestResult、manifest 去重（path+size+mtime_ns）、`.part` 过滤、Stage0 预检查。
- **离线验证已通过**（Document Agent 复核）：`py_compile` OK；`--list-modules`/`--list-scenarios` 识别；`trace_headers`/`showinfo` 正则与真实样本输出实测匹配；good.h265 → PASS，损坏样本 → FAIL（MISSING_REFERENCE）。
- **待决策**：normal/stress **未接线**（Code Agent 只交付 standalone 场景，`normal.yaml`/`stress.yaml` 未插入 `- module: video_integrity`）。~~原因：normal/stress 本身仍在「待真机验证」批次，插入未验证 task 有风险。需拍板：现在接线 vs 基础链路真机通过后再接线。~~ **已拍板**：20260907 先在 `stress_traverse_photo_mode.yaml` 接入（video→video_integrity→rtmp，devlog `20260907_2039`），normal/stress 暂不接。
- **待真机**：Case B/C（normal/stress 录像后检测）未真机验证。
- **次要遗留（NON-BLOCKING）**：`_detect_missing_poc` 未用 `expected_gop_size` 校验实际 GOP 长度（`fixed_gop` confidence 未验证 GOP=30）；`_merge` 对 base 缺失的 deep-merge 段会静默丢弃（现状无害）；`NO_MATCHING_VIDEO` 已定义但从未产出。
- **已新增（devlog `20260908_1847`）**：selection 值 `all_unchecked`（过滤已检 + 取全部，与 latest_unchecked 对称），解决 video task `repeat` 录多个文件时的「全检 + 跨 loop 不重复检」；现有 latest/all/latest_unchecked 行为不变。

## 🟡 P1 — utest 独立模块与场景（已实施·真机发现待修复项）

设计已定：[ADR-012](../02_design/decision_record/ADR-012-utest统一日志框架接入.md) + [ADR-013](../02_design/decision_record/ADR-013-串口探测指纹按场景分派.md)。

- **已实施**（Code Agent）：`drivers/utest_commands.py` + `modules/utest.py` + `config/modules/utest.yaml` + `config/scenarios/utest.yaml` + ADR-013 的 `serial_fingerprint` 透传。真机已跑通（utest 探测指纹 `msh >` 生效，9 项 testcase 均执行）。
- **待修复（Code Agent，本次）**：
  1. `pvt_auto_test` 脚本超时偏紧：`UTEST_TESTCASES` 里 10s，但实际 2 个 unit（`jx_pvt_auto_test` + `jx_pvt_dual_auto_test`）跑 10.2s → 哨兵超时。→ 超时调大（建议 20s，与 i2c 组对齐）。
  2. `utest.py` 误报「状态未知」：`exec_sync` 哨兵超时会直接失败返回（不看 expect），即使 result 行已出现；utest.py 的 `any_m` 分支把已匹配到的**白名单状态 `PASSED`** 误报为「状态未知」。→ 修正判据：`exec_sync` 失败后先用 `UTEST_RESULT_RE`（白名单）对 `r.clean` 重判，命中则按 status 出结果（result 行已出现=业务已完成，哨兵超时只是跑得慢），命中不了才走「真未知状态/无 result 行」分支。
  3. `utest.yaml` 去掉 `qspi_test` task（`UTEST_TESTCASES` 里的 qspi_test 映射可保留，未来想加回方便）。
  4. `utest.py` L46 去掉 `（脚本超时 {timeout:g}s）` 日志打印。
- 待真机补充：FAILED/ERROR/SKIPPED 的 result 行确切格式暂无样本（状态枚举已预留）。
- `utest_list` 本期不做（仅预留常量）。

> **配套（ADR-013）**：utest 固件 msh 提示符为 `msh >`（无斜杠），旧指纹 `msh\s*/>` 不匹配，按场景分派探测/就绪指纹。已实施：`utest.yaml` 的 `serial_fingerprint: utest` + `serial_console.py` 的 `_FINGERPRINT_SETS`/`_READY_RE_SETS` 映射 + `detect_port`/`SerialConsole` 可选参数 + `scenario.py` 的 `serial_fingerprint` 字段 + `scenario_manager.py` 透传。旧固件 default 路径逐字不动。

## ✅ 已完成 — utest 细粒度判据（每 case 一模块 + 叠加判据）

需求：[新增需求_utest细粒度判据.md](../03_development/archive/新增需求_utest细粒度判据.md)（D1~D7 已人工拍板）；ADR-012 已修订；module_design 已更新。

- **已实施并真机跑通**（devlog `20260917_1824`，真机 2026-09-17 验证 8 项全 PASS）：
  - `drivers/utest_commands.py` → `drivers/utest/` 包（`_common.py` + 8 个 `<case>_commands.py`，业务关键串正则 D7 严格/宽松）
  - `modules/utest.py` → `modules/utest/` 包（`base.py` 叠加判据模板 + 8 个 `utest_<case>` 模块）
  - scenario tasks 改 8 个 `utest_<case>`；`config._MODULE_FILE_MAP` 补映射；`utest.yaml` 加 `min_speed_kbs: 0`
- **遗留（NON-BLOCKING）**：FAILED/ERROR/SKIPPED 的 result 行确切格式仅 PASSED 有实测样本，待真机补；`qspi_test` 本期不恢复（D6，超时映射保留）。

## 🟡 P1 — 新增场景 stress_traverse_photo_mode_seq（待实施）

需求已整理：[新增场景需求_stress_traverse_photo_mode_seq.md](../03_development/archive/新增场景需求_stress_traverse_photo_mode_seq.md)。

- 新增 `ATS/config/scenarios/stress_traverse_photo_mode_seq.yaml`，实现「模式优先」顺序：
  auto×N → single×N → … → hdr_3×N（与 `stress_traverse_photo_mode.yaml` 的 round-robin 相对）。
- **纯配置，不改源码**：每模式一个 photo task + 单元素 `override.photo_modes` + `repeat`。
- `hdr_0~3` 模式名仍带 TODO-CONFIRM（与上个场景同源），真机一并核实。

## 🟡 P1 — 新增场景 3k 录像压测（已实施·待真机）

需求已整理：[req_stress_traverse_photo_mode_3k.md](../03_development/archive/req_stress_traverse_photo_mode_3k.md)。**已实施**（devlog `20260909_1457`）：复制 `stress_traverse_photo_mode.yaml` 为 `stress_traverse_photo_mode_3k.yaml`，video task 加 override 强制 3k 录像。**待真机验证**。

> 注：commit `d7cee21` 引入新命令体系后，该场景 video override 已从裸 `"3k"` 迁移为
> `"3k_2"`（`cam_set video 3k 2`，见 `drivers/video_commands.py`）；裸 `"3k"` 会被新
> `video.py` 拒绝（ERROR）。

## 🟡 P1 — video_size_traverse 场景接入 H265 检测（已实施·待真机）

需求已整理：[req_video_size_traverse_add_integrity.md](../03_development/archive/req_video_size_traverse_add_integrity.md)。**已实施**（devlog `20260909_1940`）：在 11 个 video task 之后（photo 之前）插入一个 `video_integrity` task，override `input.selection: "all_unchecked"` + `empty_input_policy: "skip"`；头注释矛盾已修正；cleanup 补 `stop_stream` 兜底。**待真机验证**。

## 🟡 P1 — 串口协议集中化（ADR-011，已实施·待真机）

设计已定：[ADR-011](../02_design/decision_record/ADR-011-串口协议集中化.md)，Status=Accepted。

- 每模块串口命令/判据/超时/正则/路径统一沉淀到 `drivers/<module>_commands.py`（唯一来源），业务代码只 import 引用。
- **video 已完成**（`video_commands.py`，参照物）；photo/rtmp/ftp/wifi/emmc 五模块已迁移（5 个新文件）。
- **纯搬移不改值**：命令/判据逐字一致，发现可疑只加 `TODO-CONFIRM`，不在本次改协议语义。
- 边界：`*_commands.py` 只存协议常量，不写 IO/编排、不 import console/ftp/ctx；判据逻辑（ffprobe codec 判据、H265 三阶段诊断）不迁。
- **收尾已完成**（devlog `20260914_1321`）：`emmc_commands.py` 补 `EMMC_CD_ROOT_TIMEOUT = 5.0`，`scenario_manager.py` preclean 的 `cd /` 裸超时提升为命名常量（值不变），无残留裸超时。

## 🟡 P1 — 下载行为可配置 + 无网络场景（已实施·待真机）

需求已整理：[新增需求_下载行为可配置与无网络场景.md](../03_development/archive/新增需求_下载行为可配置与无网络场景.md)（Document Agent，2026-09-16）。**已实施**（devlog `20260916_0000`）。

- 已实施：photo/video 新增 `ftp_download` 开关（默认 true）；false 走纯拍摄/纯录像分支（不碰 FTP）；
  新增 `no_network.yaml`（prepare 去 wifi/ftp/preview，photo/video override `ftp_download: false`，
  去 rtmp/video_integrity）。
- **待真机**：无网络场景需真机确认 photo 存盘打印正则；有网络分支（默认 true）未跑真机回归。
- ~~`no_network.yaml` cleanup 冗余 `stop_stream`~~ 已修复（devlog `20260916_0001`，cleanup 只留 `close_serial`）。

## 🟡 P2 — ADR-010 PreviewManager 待真机验收

设计已定（[ADR-010](../02_design/decision_record/ADR-010-PreviewManager单例播放器.md)），源码已实施（devlog `20260825_0111_PreviewManager单例播放器实施.md`），**待真机验收**：

- 已实施：`ATS/drivers/preview_manager.py`（单例，含断流重连 wrapper）+ `config/modules/preview.yaml`；`rtmp.py` 移除全部 ffplay 逻辑；`scenario_manager.py` 新增 `preview_start`/`preview_stop`；`normal.yaml`/`stress.yaml` 补配置（`aging.yaml` 不启用）。
- 验收项：normal 全程 1 个 ffplay 窗口；stress repeat=3/loop 多轮不重复开窗、无残留进程；cleanup 正常关闭窗口。
- 已知遗留（见 devlog）：终端窗口模式 `killpg` 属 best-effort；`preview_required: true` 尚未闭环「影响整体结果」。

## 🟡 P2 — stress 压测耗时优化（分析已完成，待实施）

**分析报告**：[04_testing/test_report_20261105_压测耗时分析.md](../04_testing/test_report_20261105_压测耗时分析.md)
（基于 `logs/stress/20261105/20261105_133805`，58 cycle / 19.7h）

耗时分布：rtmp 45.6%（其中 600s/轮为业务保持时长）、video 36.5%、photo 16.4%、video_integrity 1.5%。

| 优先级 | 项 | 位置 | 预计收益 | 风险 | 状态 |
|---|---|---|---|---|---|
| **P1** | 每文件下载重复 LIST 整个目录 → 复用 `_list_jpgs` 的 LIST 结果（`list_files_detail()` 已存在但无人调用） | `drivers/ftp_client.py` L209 `size()` / L255；`modules/photo.py` L183 | 实测 **~1.2h**（photo 60min + video 9min） | 低 | ✅ **已实施**（devlog `20261106_1129`，LIST 11→1、单文件间隔 1.83→0.74s） |
| **P2** | 缩略图 `*_thum.jpg` 只下载留证、不纳入校验集合（仅占产物 0.1%，却各付一次连接） | `modules/photo.py` L216 `_list_jpgs` | ~19 分钟 | 中，**需产品侧拍板** | 待决策 |
| **P3** | 清理 photo 死参数/死方法：`_test_one` 的 `ftp` 形参、`cap_timeout`、`_list_pic_dirs`/`_wait_new_dir`、docstring 与 `photo_capture_timeout` 配置项 | `modules/photo.py` | 0 | 极低 | 待实施 |
| **P4** | rtmp 推流后固定 `sleep(3.0)` 与 ffprobe `attempts/interval` 重试重复 | `modules/rtmp.py` L132 | ~3 分钟 | 低 | 待实施 |

**不建议动**：每文件 `connect()`（板端 FTP 3s 空闲断会话，BUG-003 必需）、video 下载（2.73MB/s 为板端上限）、rtmp 600s 保持、等 `Capture completed`。
**注意**：video 每轮实测 22.36s（配置 20s），差额为固件编码收尾，不可压缩；**时间预算按 22.4s/轮算**。

> 长跑时约 53 cycle 后 eMMC 写满会连锁 FAIL —— 属**范围外**（脚本不处理），非本优化项的阻塞，但会让后续轮次的耗时数据失去参考价值。

**P1 已完成**，任务单已归档至 `03_development/archive/`（实施记录见 devlog `20261106_1129`，
完整复核结论见分析报告 §八）。**下一步建议 P2（需拍板）或 P3（零成本清理）。**

---

## 🟡 P3 — loop 语义局限

当前 loop 只能循环「整轮 tasks」，不支持「A 任务循环 N 次 + B 只跑 1 次」混合编排（目前靠 task.repeat + scenario.loop 两层凑合）。

## 🟡 P4 — 破坏性 CLI 变更

`--modules`/`--skip` 已移除，`--scenario` 成为主入口。旧文档命令全部失效，需同步。

## 🟢 P5 — RTMP 类型2 网络异常未覆盖

heartbeat 只能证明「板端编码线程活着」，证明不了「网络断但板端仍在编码」（f_index 持续但 ffprobe 收不到）。如需覆盖需补周期 ffprobe 复探。
