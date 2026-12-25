# 系统架构（System Architecture）

> 本文档描述系统分层与流转关系，是修改代码前必读。抽象描述，不含实现细节。

## 1. 分层模型

系统采用 **scenario 驱动的分层执行模型**，自上而下：

```
配置层    system.yaml + modules/*.yaml + scenarios/*.yaml
             │ 参数注入
编排层    ScenarioManager（prepare → tasks(loop) → cleanup）
             │ Task 列表
调度层    Runner（repeat / loop / 重试 / fail-fast）
             │ 逐个模块调用
模块层    wifi / emmc / ftp / photo / video / rtmp / utest（一次测试动作）
             │ 调用通信接口
通信层    SerialConsole（串口） / FtpClient / RtmpReceiver / PreviewManager / PowerSwitch
             │
应用服务层  BoardHealthMonitor / RecoveryCoordinator / RecoveryBackend（跨模块系统级协调，ADR-016）
             │
硬件层    EVB 板（msh shell / FTP 服务 / RTMP 推流）+ 上下电控制模块（独立串口 115200）
             │
结果上报    ATS Portal（本机 HTTP 127.0.0.1:8080，运行结束后三步归档，ADR-017）
```

- **上下电控制模块（ADR-015）**：新增一条与 EVB 主链路平行的系统边界 `PC →（串口 115200）→ 上下电控制模块 →（电源线）→ EVB`，提供「断电重启」能力。PowerSwitch 为 driver 能力（非测试模块），暴露 `power_on()/power_off()/reboot()` 被动接口，**不感知触发时机**（由独立模块 import 调用，单向依赖）。与 EVB 串口（2000000）靠「上电帧探测」区分防接反。已实施（devlog `20260921_1104`），真机压测 PASS（TC-PS-001，30 周期 60 次切换）；**遗留** `reboot_delay` 电容放电值待接 EVB 板实测（TODO-CONFIRM）。

- **PreviewManager**（ADR-010）是驱动层的观察能力，生命周期挂在 `prepare.preview_start`/`cleanup.preview_stop`（跨整个 Scenario，含 loop 多轮），不属任一 Task，不影响判据。

- **AON 双串口模式（ADR-023 / ADR-024 / ADR-025）**：新增 AON 场景专属环境绑定 `config/aon.yaml`（`uart0`/`uart2` 端口与波特率均 2000000，`power_switch.enabled: false`）+ 流程 `config/scenarios/aon.yaml` + 模块参数 `config/modules/aon.yaml`。prepare 动作 `aon_dual_serial_init` 只 `open()` 两串口（不做探测/就绪/自检，**零 TX**）；`uart0` 为主控台存 `ctx.console`、`uart2` 存 `ctx.aon_uart2`，日志为 **`uart0.log` + `uart2.log`**（非 AON 场景仍 `serial.log` 不变）。`aon_capture`：ADR-024 存活判据（listener 跨 chunk 匹配 `liveness.*`，超时未命中 → FAIL）+ **ADR-025 采集期每 `memtrace.interval_s`（默认 30s）向 uart0 发送 `memtrace`**（配置化、不等回显、不作判据；`enabled:false`/缺省不发；uart2 仍零 TX）。cleanup 动作 `aon_dual_serial_close` 幂等关闭。`power_switch_init`/`power_switch_close` 已在 AON 场景接线（能力具备），但本次 `power_switch.enabled: false` 不启用（AON 侧开关覆盖 `system.yaml` 的 `enabled: true`，不探测）。复用 `SerialConsole`（新增可选 `log_channel`，默认行为不变），不改现有模块/场景/`serial_init`。**已实施·真机通过**（[ADR-023](../02_design/decision_record/ADR-023-AON双串口模式.md)、[ADR-024](../02_design/decision_record/ADR-024-AON存活判据.md)、[ADR-025](../02_design/decision_record/ADR-025-AON定时发送memtrace.md)，devlog `20261225_1536` / `20261225_1629`）。

- **板卡健康监测与恢复（ADR-016）**：新增「应用服务层」（Application Service，`ATS/application/`），只承担跨模块系统级协调，不改变 Scenario/Runner/Module/Driver 既有职责。三层分离：`BoardHealthMonitor`（只监测 EVB 健康，输出 `HEALTHY/SUSPECTED/UNRESPONSIVE` 状态，**不调用 PowerSwitch**）→ `RecoveryCoordinator`（只协调恢复策略/次数限制/Context 失效/环境收敛）→ `RecoveryBackend`（适配恢复能力，首实现 `PowerCycleBackend` 复用 ADR-015 的 PowerSwitch）。属 Scenario 生命周期能力（非 Task），挂 `prepare.health_monitor_start`/`cleanup.health_monitor_stop`。已实施（详见 ADR-016 当前状态）。

- **测试结果上报（ADR-017）**：新增系统边界 `PC 脚本 →（HTTP/Bearer，本机明文）→ ATS Portal`。运行结束后三步归档：`登记清单（POST /api/v1/runs）→ 逐文件 PUT（/artifacts/{name}）→ finalize`，文件以 size+SHA-256 双重校验；配置在 `system.yaml` 的 `upload` 段（`enabled`/`server`/`token_file`/`timeout`/`artifacts` 清单，默认关）。上传失败不影响测试结论与退出码。定稿待实施（详见 ADR-017）。

## 1.5 协议与判据分离（ADR-011，稳定约定）

> 与固件交互的「协议」（命令、判据、超时、正则、路径、枚举）与「业务逻辑」（怎么发、何时发、如何编排）**必须分离**。这是架构级稳定约定，**新增任何检测项/模块都必须遵守**。

- **协议唯一来源**：每模块新增 `ATS/drivers/<module>_commands.py`，只存协议常量（命令/判据/超时/正则/路径/枚举），**不写 IO、不写编排、不 import console/ftp/ctx**。
- **业务代码只 import 引用**：`modules/*.py` / `scenario_manager.py` 用 `commands.<CONST>` 引用，**不得内联协议字符串**。
- **命名规范**：
  - 命令 → `<ACTION>_COMMAND`（含 `{param}` 占位的用 `.format(...)` 拼，如 `RTMP_BITRATE_COMMAND = "cam_set live bitrate {bitrate}"`）
  - 判据 → `<ACTION>_EXPECT`；错误正则 → `<ACTION>_ERROR`
  - 超时 → `<ACTION>_TIMEOUT`（超时值也统一进 commands，**不得在业务侧写裸值**）
  - 路径 → `_XXX_DIR`；枚举/映射 → 不可变 `MappingProxyType`
- **可选能力**：可选项用「默认 0/空 → 不发送」的增量语义，业务侧 `if config.get(...)` 判断，不配置时行为与未加该能力前一致。
- **判据逻辑不迁**：计算型判据（如 ffprobe 的 codec/分辨率解析、H265 三阶段诊断）属驱动逻辑，保留在 `drivers/<validator>.py`，**不迁**入 `*_commands.py`。

详见 [ADR-011](../02_design/decision_record/ADR-011-串口协议集中化.md)。

## 2. 职责边界（架构约定，勿破坏）

| 层 | 职责 | 不负责 |
|----|------|--------|
| Scenario | 怎么组合测试（流程 / 循环 / 持续时间）+ 异常恢复策略（ADR-016 recovery policy） | 不实现测试动作 |
| Runner | 什么时候执行（调度 / 重试 / fail-fast / 什么时候进入恢复，ADR-016） | 不关心怎么测、不关心具体硬件 |
| Module | 怎么测（一次测试动作 + 参数接口） | 不感知循环 / 场景 / 恢复 |
| Config | 参数是什么 | 不包含逻辑 |
| Application Service（ADR-016） | 跨模块系统级协调（死机检测、恢复策略、硬件控制、测试调度不耦合到既有模块） | 不实现业务测试动作 |

## 3. 控制流

```
启动
 → 加载 scenario（system + modules + scenario 三层配置合并）
 → 执行 prepare 动作（串口初始化、WiFi 连接收敛、清理、FTP 就绪、preview 启动）
 → 按 loop 循环执行 tasks（每个 task 交给 Runner 调度到对应 Module）
 → 执行 cleanup 动作（停推流、关串口、preview 停止）
 → 生成报告，返回退出码
 → （可选）运行结束后上传结果到 ATS Portal（ADR-017）
```

- **依赖关系（ADR-009）**：`depends` 字段只表达「运行时 task 间 fail-fast」（某 task FAIL/ERROR 时依赖它的 task SKIP）；**SKIP 不阻断依赖**（主动跳过不算失败）。当前三个场景均无 task 间依赖，模块代码 `depends` 已清空为 `[]`，逻辑依赖（如 photo 需 FTP、rtmp 需 WiFi）由 prepare 编排 + `module_design.md` 文档表达。
- 模块按 `scenario.tasks` **声明顺序**执行（不再拓扑排序）。
- **WiFi 属环境准备（prepare）而非测试项（task）**：`wifi_connect` 收敛器先检测、未连才 join（见 ADR-008）。
- **上下电控制生命周期（ADR-015）**：探测与串口长连接挂 `prepare`/`cleanup`（探测成功保持打开、存 ctx，cleanup 关闭），**不随单次 task 开关**；`enabled: false`（默认关）时零影响。冷启动（`power_switch_init`）识别控制器后执行「先下电 → 延时 → 上电」使板子从确定下电状态启动（2026-09-30 变更）。
- **板卡健康监测生命周期（ADR-016）**：`health_monitor_start` 挂 prepare（推荐顺序 `serial_init → power_switch_init → wifi_connect → preclean → ftp_ready → preview_start → health_monitor_start`）；cleanup 首先执行 `health_monitor_stop` 再 `stop_stream → preview_stop → power_switch_close → close_serial`，防止正常清理被误判为死机。已实施（详见 ADR-016 当前状态）。

## 4. 数据流概览

- **串口流**：命令下行 → EVB 执行 → 响应上行 → 哨兵 / 正则解析
- **产物流**：拍照/录像 → EVB 落盘 `/emmc` → FTP 下载到 PC → 校验
- **推流流**：EVB 编码 → RTMP → PC nginx-rtmp → ffprobe 探测
- **电源控制流（ADR-015）**：PC →（串口 115200）→ 上下电控制模块 →（电源线）→ EVB（上电/下电/重启，协议字节在 `power_commands.py`，见 `data_flow.md`）
- **健康监测与恢复流（ADR-016）**：EVB 串口活动 → `BoardHealthMonitor` 输出 `HealthEvent` → `RecoveryCoordinator` 决策 → `RecoveryBackend`（`PowerCycleBackend` → `PowerSwitch`）→ 环境重新收敛 → Runner 恢复流程（retry/abort）。已实施（详见 ADR-016 当前状态），见 `data_flow.md`。

详见 [data_flow.md](data_flow.md)。
