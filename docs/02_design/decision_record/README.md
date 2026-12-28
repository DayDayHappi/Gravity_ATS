# 设计决策记录索引（ADR）

| 编号 | 决策 | 说明 |
|------|------|------|
| ADR-001 | 串口哨兵机制 | 同步命令换行哨兵定界，异步命令去哨兵等业务正则 |
| ADR-002 | 串口分片写入 | 长命令 32B/片 + 0.1s 延时防溢出丢字节 |
| ADR-003 | FTP 会话策略 | 只发一次 / 冷启动两阶段 / 重建连接 / 主动模式 |
| ADR-004 | RTMP 验证判据 | ffprobe 实时探测（主）+ heartbeat 持续检测 |
| ADR-005 | 配置三层 + Scenario 层 | Scenario/Runner/Module/Config 职责边界 |
| ADR-006 | 内置 ffmpeg + nginx-rtmp | 离线依赖 + 服务端就绪检查 |
| ADR-007 | 模块红线 | 模块只做一次动作，循环由 Scenario/Runner 驱动 |
| ADR-008 | WiFi 职责重划 | wifi_check=状态检测器，prepare.wifi_connect=状态收敛器，scan/join 退出 normal |
| ADR-009 | depends 字段语义定位 | depends 只做 task 间 fail-fast，逻辑依赖移到 module_design 文档，清空死依赖 |
| ADR-010 | PreviewManager 单例播放器 | ffplay 生命周期从 rtmp 模块剥离，归 Scenario 级 drivers/preview_manager.py，prepare/cleanup 挂载 |
| ADR-011 | 串口协议集中化 | 每模块串口命令/判据/超时/正则/路径统一沉淀到 drivers/<module>_commands.py，业务代码只引用；已固化为架构稳定约定（新增检测项同样遵守），待真机 |
| ADR-012 | utest 统一日志框架接入 | 独立 utest 场景；每 case 一模块（8 个 `utest_<case>`）；判据=result 行（主）+ 业务关键串（补充）叠加（不扫 fail/error，避 qspi `1 lane fail!` 误判）；每 testcase 独立超时映射；FAILED 格式预留接口；2026-09-17 细粒度演进真机跑通 |
| ADR-013 | 串口探测指纹按场景分派 | 探测/就绪指纹按场景选择键分派（default 旧指纹逐字不动；utest 追加认 `msh >` 无斜杠）；正则留 serial_console.py，yaml 只存选择键；旧固件零影响（已实施） |
| ADR-014 | 检测关键字符串集中化与配置选择 | 检测串定义集中到 `drivers/detect_strings.py`（DetectString + DETECT_STRINGS 唯一来源），yaml 用 `detect_strings: [key]` 选择，未配置则不检测；TTErrorMonitor 泛化为 StringHitMonitor，命中只收集不判 FAIL（已实施） |
| ADR-015 | 串口上下电控制模块 | 新增系统边界 PC→控制模块→电源→EVB；driver 能力 `power_switch.py`（power_on/power_off/reboot 被动接口）+ 协议唯一来源 `power_commands.py`；上电帧探测区分控制器(115200)与板子(2000000)（防接反）；长连接独立供电；配置 system.yaml `power_switch.enabled`（默认关零影响）；触发时机由独立模块 import 调用，禁止耦合（已实施·真机通过） |
| ADR-016 | 板卡健康监测与可插拔恢复机制 | Scenario 生命周期级 Detection/Decision/Execution 三层分离：BoardHealthMonitor 只监测（HEALTHY/SUSPECTED/UNRESPONSIVE，不调 PowerSwitch）；RecoveryCoordinator 只协调（恢复策略/次数限制/Context 失效/环境收敛）；RecoveryBackend 适配恢复能力（首实现 PowerCycleBackend 复用 ADR-015 PowerSwitch）；配置三分离（system 硬件能力/modules 参数/scenarios 策略）；全部能力默认关闭、向后兼容（已实施·恢复链真机验证通过） |
| ADR-017 | 测试结果上传 ATS Portal | 新增系统边界 PC─HTTP(Bearer)→ATS Portal；运行结束后三步归档（登记清单→PUT 文件→finalize，size+SHA256 校验）；配置 system.yaml `upload` 段（enabled/server/token_file/timeout/artifacts 清单，默认关）；上传失败不改写测试结论；result.json 标 kind=report 复用现有字段（定稿·待实施） |
| ADR-018 | photo 参数结构化 | `cam_set photo <mode> size <size>`：`photo_modes` 元素由字符串尾巴改为 `{mode, size}` 映射（硬切，不双读）；对 **mode × size 全枚举（6×7=42 条）**；不建模、不发送 `num`；协议层新增 `PhotoParams`+`resolve_photo_params()`（替代 `PHOTO_SET_COMMAND`/`PHOTO_MODES`）；报告名/目录用无空格 `key`（`auto-12m`）；判据/超时不改；与 video `VideoParams` 范式对称（已定型·待实施） |
| ADR-019 | 收尾去交互化与全终止路径自动上传 | 彻底删除「测试结束问题询问」`_record_test_problem()`（含 `input()` 与 `logs/<场景>/problem/` 产物）；收尾顺序 `gen_report → close_run_logs → upload_run → close`，去掉交互段；正常/异常/`Ctrl+C` 停止均**无需人工输入**即自动 `upload_run`；`Ctrl+C` 中断 `execution_state` 由 `completed` 修正为 `aborted`；保留 WiFi 交互，上传失败仍不改退出码（定稿·待实施） |
| ADR-020 | x0 固件命令前缀包络与工厂模式引导 | 新固件（`Build-MCU-094`）业务命令需加前缀（cam 命令 `x0 media vx cmd <cmd>`、utest `x0 media vx utest_run <case>`）；前缀作**通信层包络**（模块命令常量保持内层原文，包络单一来源）；按固件 profile 分派（**默认旧固件不加前缀，逐字不变**，与 ADR-013 同范式）；`x0 mode factory` 引导作 prepare 动作（重复发送 ≥5 次直至工厂态就绪，就绪判据非回显）；判据串按真机证据逐文件更新（定稿·待实施） |
| ADR-021 | x0 固件 `exec_sync` 哨兵定界失效与替代方案 | 真机确认 x0 固件**不识别 `echo`**（含带引号，`op=invalid rc=ARG`）→ ADR-001 的「发 echo 哨兵」前提不成立 → `exec_sync`（=27 处调用，含 `health_check`）哨兵永不出 → 必超时。**方案 A（用户 2026-12-16 拍板）**：改用**固件自带回显行**（`[VX_CMD] phase=TX` / `[VX_UTEST] ... phase=TX` / `[X0D] type=...`）作哨兵，按 profile 分派（旧固件逐字不变）；`health_check` 改发可回显 op (Accepted·待实施) |
| ADR-022 | x0 固件引导顺序与就绪语义 | 真机确认 **x0 只有 FACTORY 态有 `msh />` shell**（NORMAL 态只刷遥测、无 shell）→ `serial_init` 的 `wait_for_ready`（等 `msh />`）在 NORMAL 态**永等不到** → `raise` → `factory_mode_enter`（送板进 FACTORY）**永远到不了**（鸡生蛋）。**就绪语义/顺序按 profile 分派**：x0 的 `serial_init` **只证存活（NORMAL 遥测信号）、不证 shell**（板真死仍 fail-closed）；`factory_mode_enter` 跨 reboot 等 `current=FACTORY`+`phase=READY`(Accepted·待实施) |
| ADR-023 | AON 双串口模式 | 新场景 `aon`：`config/aon.yaml` 绑定 `uart0`/`uart2`（均 2000000），`config/scenarios/aon.yaml` 声明流程；新增 `aon_dual_serial_init`/`aon_dual_serial_close` prepare/cleanup 动作（**只 open，不发任何命令/零 TX**）；`uart0`=`ctx.console`、`uart2`=`ctx.aon_uart2`，日志为 **`uart0.log`+`uart2.log`**（非 AON 仍 `serial.log` 不变）；`aon_capture` 占位模块（时长驱动、零 TX）；`power_switch_init`/`power_switch_close` 已接线但 AON `power_switch.enabled: false` 本次不启用；Q1~Q6 用户 2026-12-25 确认（已实施·待真机，devlog `20261225_1536`） |
| ADR-024 | AON 存活判据（可配置模式串 + 超时） | `aon_capture` 采集期间按 `config/modules/aon.yaml` 的 `liveness.*`（`uart0_pattern` / `uart2_pattern` / `timeout_s` / `startup_grace_s`）经 listener 跨 chunk 匹配检测存活；**超过配置时间未命中 → 判该串口死机（FAIL）**；判据串**放 yaml 不写死**（**ADR-011 显式例外**，用户 2026-12-25 要求可更换）；仍零 TX；`liveness` 未配置则退化为 ADR-023 原保活行为；基线见 `04_testing/test_report_20261225_AON双串口基线观测.md`（命中周期≈3s、首命中≈23.6s、两串均出现跨 chunk 切行）（已实施·真机通过 devlog `20261225_1629`，`20261225_163035` PASS） |
| ADR-025 | AON uart0 定时发送 memtrace | 采集期每 **30s** 向 uart0（`ctx.console`）发送一次 `memtrace`；配置 `config/modules/aon.yaml` 的 `memtrace.{enabled,interval_s,command,first_delay_s}`（**配置化不写死**，沿用 ADR-024 例外）；在 `aon_capture` 等待循环内到期用 `send_raw` 裸发（不等回显/不作判据）；uart2 仍零 TX；缺省/`enabled:false` → 不发（旧零 TX 行为）；**修订 ADR-023/024「零 TX」口径**为「init 零 TX + 采集期唯一允许的 uart0 memtrace」（已实施·真机通过，devlog `20261225_1648`，见 test_report_20261225_AON定时memtrace与长跑验证） |
| ADR-026 | 按轮次间隔任务与 stress 定时 memtrace | `Task.every_n_cycles`（Scenario 声明 + Runner 按 `cycle % N` 跳过，缺省 1 周期=每轮，向后兼容；ADR-007 不写模块内循环）；新增单动作模块 `memtrace`（`send_raw(f"{command}\\n")` 一次，不等回显/不作判据，失败仅 warn；命令放 `config/modules/memtrace.yaml`、缺省常量 `drivers/memtrace_commands.py`，沿用 ADR-025 配置化例外 TODO-CONFIRM）；`stress.yaml` tasks 末尾追加 `- module: memtrace, every_n_cycles: 5`（默认口径 TODO-CONFIRM：轮=scenario cycle、命中轮 cycle%N==0、发送位置在 rtmp 之后）；不改 `aon_capture`/AON/serial_console/logger（Accepted·待实施，任务单 `code_task_stress定时memtrace.md`） |
