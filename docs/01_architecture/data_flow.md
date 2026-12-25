# 数据流（Data Flow）

> 三条主数据流的走向，帮助理解「数据从哪来、到哪去、怎么验证」。

## 1. 串口控制流（命令 ↔ 响应）

```
PC 脚本 ──发送命令──> EVB (msh shell)
   ▲                      │
   │                      ▼
   └────接收响应──── 执行并输出结果
```

- 同步命令：发 `cmd` + 哨兵，等哨兵定界。
- 异步命令：只发 `cmd`，等业务正则。
- 常驻读线程持续采集串口字节 → 写 `serial.log` + 喂环形缓冲（每 chunk 打单调递增序号，
  命令响应按「序号游标」定位增量，见 BUG-005）。

## 1.5 AON 双串口数据流（ADR-023，已实施）

```
启动（--scenario aon）
  → 读 config/aon.yaml（uart0/uart2 端口，均 2000000；power_switch.enabled=false）
  → prepare: aon_dual_serial_init（只 open 两串口，零 TX） + power_switch_init（AON 开关关 → 不探测）
        uart0 → SerialConsole(log_channel="uart0") → ctx.console（ADR-025：采集期定时 TX memtrace）
        uart2 → SerialConsole(log_channel="uart2") → ctx.aon_uart2（仅采集，零 TX）
  → tasks: aon_capture（按 duration 保活采集；ADR-024：listener 跨 chunk 匹配 liveness 判据串，超时未命中 → FAIL；ADR-025：到期向 uart0 send_raw memtrace）
  → cleanup: power_switch_close → aon_dual_serial_close（幂等关两串口）
  → 日志：uart0.log（uart0，含 TX memtrace）+ uart2.log（uart2，纯 RX）
```

- 复用 `SerialConsole`（新增可选 `log_channel`）；不新增第二套串口协议栈。
- 非 AON 场景仍只写 `serial.log`、不产生 `uart0.log`/`uart2.log`；不触碰现有 `serial_init`/模块/其它场景。
- `power_switch` 能力已接线，`aon.yaml` 的 `enabled: false` 时不探测；启用时复用 ADR-015 且候选排除 uart0/uart2。
- 存活判据流（ADR-024）：`SerialConsole` 读线程 → listener 回调（跨 chunk 拼接 + 字面匹配）→ 更新各通道 `last_hit` → `aon_capture` 等待循环超时检查 → FAIL/PASS。
- uart0 定时上行流（ADR-025）：`aon_capture` 等待循环到期（`interval_s`，默认 30s）→ `ctx.console.send_raw("<memtrace>\n")` → 记 `TX> ` 入 `uart0.log`（不等回显、不作判据；uart2 不参与；缺省/`enabled:false` 不发）。
- 口径修订：ADR-023/024 的「零 TX」修订为「init 零 TX + 采集期唯一允许的 uart0 定时 `memtrace`」。

## 2. 文件产物流（拍照 / 录像）

```
EVB 摄像头 ──拍照/录像──> /emmc/PIC/ 或 /emmc/VIDEO/
                              │
                              │ FTP 下载（主动模式）
                              ▼
                        PC 本地目录 ──校验──> 判据（JPEG 头 / 大小）
```

- 主判据：串口正向标志（`Capture completed successfully.`；录像为 `Video recording completed successfully.`）。
- 辅助判据：FTP 下载 + JPEG 头（FFD8FF）+ 大小阈值，失败降级不判 FAIL。

## 3. RTMP 推流流（推流 → 探测）

```
EVB 编码 ──RTMP──> PC nginx-rtmp (1935)
                     │
                     │ ffprobe 实时探测
                     ▼
                判据：h264 + 分辨率 + heartbeat 无超时
```

- 时序关键：先 `check_ready(1935)` → 推流 start → 等上线 → ffprobe 探测 → **探测必须在 stop 之前** → stop。
- heartbeat：订阅板端 `[RTMP] f_index` 日志，超时判推流异常。

## 4. 上下文流转（跨模块共享）

```
prepare.wifi_connect ──> ctx.evb_ip（收敛器：先 wifi_check 检测，未连才 join）
ftp_ready            ──> ctx.ftp_client（供 photo/video 复用）
photo/video          ──> 消费 ctx.ftp_client
rtmp                 ──> 消费 ctx.evb_ip + pc_ip
```

模块间通过共享上下文传递数据，不互相 import。

## 5. 电源控制流（上下电控制模块，ADR-015）

```
PC ──串口(115200)──> 上下电控制模块 ──电源线──> EVB 板（断电/上电）
```

- 4 字节 hex 帧，末字节 = 前三字节求和 `& 0xFF`；上电 `A0 01 03 A4`、下电 `A0 01 02 A3`、
  状态返回 `A0 01 <state> <sum>`（`01`=ON/`00`=OFF）。协议字节唯一来源 `drivers/power_commands.py`。
- 端口区分：启用时对候选串口按 115200 发上电帧，回 `A0 01 01 A2` 者 = 控制器，另一 = EVB（防接反）。
- `reboot()` = 下电 → 延时（`reboot_delay`）→ 上电；延时默认值待真机确定（TODO-CONFIRM）。
- 冷启动（`power_switch_init`）：识别控制器后「先下电 → 延时 → 上电」（`reboot_checked`，下电验合法帧、上电严格验 ON），使板子从确定下电状态启动（2026-09-30 变更，devlog `20260930_1447`）。
- 触发时机（何时重启）由独立模块 import 调用，本能力只被动执行，禁止耦合。
- 已实施（devlog `20260921_1104`），真机通过（TC-PS-001 压测 PASS）。

## 6. 健康监测与恢复流（板卡健康监测，ADR-016，已实施）

```
EVB 串口活动 ──> BoardHealthMonitor（观察 + 状态判定，不调 PowerSwitch）
                      │ HealthEvent
                      ▼
             RecoveryCoordinator（恢复决策 + 次数限制 + Context 失效）
                      │ 统一 recover() 请求
                      ▼
             RecoveryBackend（PowerCycleBackend → PowerSwitch.reboot()）
                      │ 上下电（复用 ADR-015 电源控制流）
                      ▼
             环境重新收敛（board_ready → WiFi → preclean → FTP ready）
                      │
                      ▼
             Runner 恢复流程（retry_current_task / abort_scenario）
```

- **状态机（Monitor）**：`HEALTHY →（超 inactivity_timeout）→ SUSPECTED →（主动 health_check 连续失败 confirm_failures 次）→ UNRESPONSIVE`。UNRESPONSIVE 只表示 ATS 无法通过 EVB 控制链路取得有效响应，不推断根因。
- **状态机（Coordinator）**：`IDLE → REQUESTED → RECOVERING → RECONCILING → HEALTHY`（失败进 FAILED）；`recovery_in_progress` 互斥，同一时间只允许一个恢复流程。
- **健康确认**：`last_rx` 超时只进 SUSPECTED；主动 probe 复用 `console.health_check()`（`echo EVBTEST_HELLO`），必须在 Runner 安全点执行（Monitor listener 只观察，禁止下发命令）。
- **Context 失效**：PowerCycle 后 `evb_ip`/`wifi_ready`/`skip_wifi`/`ftp_client`/`ftp_server_started` 失效（`invalidate_board_runtime_state()`，不调 `ctx.cleanup()`）；`system_config`/`power_switch`/`recovery_coordinator`/`board_health_monitor`/`pc_ip` 保持。
- **事件留痕**：`ctx.recovery_history` + 报告 `recovery_events` 区；恢复事件不被后续 PASS 覆盖；日志 `recovery.log` 独立于 `serial.log`。
- **红线**：Monitor 不认识 PowerSwitch；Module 不认识 Recovery；Runner 不认识具体硬件；RTMP heartbeat timeout 但 shell health_check PASS 只判 RTMP FAIL，禁止 PowerCycle。

## 7. 结果上报流（ATS Portal，ADR-017）

```
测试运行结束（logger.close 之后）
     │
     ▼
读取系统配置 upload.enabled（默认 false，零请求）
     │ enabled=true
     ▼
登记清单  POST /api/v1/runs
     │  schema_version=1 + run_id(ats-uuid) + mode + 起止时间 + execution_state
     │  + artifacts（每个文件 size + sha256）
     ▼
逐文件上传  PUT /api/v1/runs/{run_id}/artifacts/{quote(name)}
     │  Content-Type: application/octet-stream，请求体=文件原始字节
     ▼
确认归档  POST /api/v1/runs/{run_id}/finalize
     │  检查 upload_state == "complete" 才算成功
     ▼
上传失败 → 仅告警留痕，不改写测试结论、不影响退出码（协议 §9.2）
```

- 三步顺序固定：登记 → 上传全部文件 → finalize；仅 PUT 成功不算归档成功。
- 文件双重校验：size + SHA-256，两者均符合清单才落盘。
- 清单文件不存在时跳过（`power_switch.log`/`recovery.log` 为懒加载，未触发则不存在）。
- `result.json` 标 `kind: report` 复用现有 `_result_to_dict` 字段，使网站展示用例 PASS/FAIL。
- token 读取：`ATS_PORTAL_TOKEN` → `ATS_PORTAL_TOKEN_FILE` → `token_file` → `~/.config/ats-portal/token`；不写日志、不进仓库。
- 默认 `upload.enabled=false`，向后兼容所有现有场景（零网络请求）。
