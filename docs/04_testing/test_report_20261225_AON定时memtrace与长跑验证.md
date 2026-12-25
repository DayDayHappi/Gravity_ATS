# 测试报告：AON 定时 memtrace 与存活判据真机验证（20261225）

> 结论：**通过**（用户确认）。覆盖 ADR-023 双串口/双日志、ADR-024 存活判据、ADR-025 uart0 定时 memtrace。
> 真机：COM14（uart0）/ COM13（uart2）@2000000；`--scenario aon`（`aon_capture`）。

## 1. 短跑（60s）— memtrace 定时发送

数据源：`logs/aon/20261225/20261225_164951/`

- `run.log`：`启用 uart0 定时上行 memtrace command='memtrace' interval=30s first_delay=0s`；发送第 1 次 16:49:51.867、第 2 次 16:50:21.925（间隔 30.06s）；PASS：
  `AON 双串口采集完成（保活 60s；memtrace 发送 2 次；存活判据通过：uart0 命中 19 次 / uart2 命中 18 次）`
- `uart0.log`：`TX> memtrace` ×2（16:49:51.867 / 16:50:21.925）；`uart2.log` 中 `TX>` 行 = **0**。
- 验证点：命令/间隔配置生效；仅在 uart0 发送；不判据化；detail 含发送次数；uart2 零 TX。✅

## 2. 长跑（2611s，约 43.5min）— 定时发送持续 + 存活判据真实捕获固件崩溃

数据源：`logs/aon/20261225/20261225_165153/`（`scenario/aon.yaml` 的 `duration` 被临时改为 `60000`）

- memtrace：共发送 **88 次**，间隔 29.92~30.05s（均值 ≈30s）；`uart0.log` `TX> memtrace` 88 条；`uart2.log` TX = 0。✅
- 存活判据：`uart0` 累计命中 `Capture completed successfully.` 735 次、`uart2` 累计命中 `AON send cmd: ch2=0xa5c00401 (cmd=4 param=1)` 816 次，持续正常至 17:35:15。
- **17:35:18.223 uart0 出现固件崩溃日志**：`---- RV_Backtrace Call Frame Start: ----` / `Thread: jpegenc backtrace`（`Current Thread Name: jpegenc`，含寄存器 `mtval=0xdedbef2c`、栈回溯），17:35:20.228 结束；
- 17:35:25.205 **liveness 判超时并 FAIL**：`AON uart0 存活判据超时：10.1s 未命中 'Capture completed successfully.'（阈值 10s，累计命中 818 次）`，模块提前结束（PASS 前未满 `capture_duration`）。
- 判定：**脚本按设计工作**——memtrace 定时持续 43.5min 无异常；在线检测在板端 jpegenc 线程崩溃静默后 ~10s 内准确判死机 FAIL（ADR-024 判据生效）。crash 本身属**固件问题**（jpegenc 线程 RV_Backtrace），已记 known_issue。

## 3. 验证结论

| 项 | 结果 |
|---|---|
| 定时 memtrace（30s / 仅 uart0 / 配置化 / 不等回显） | ✅ 通过（60s：2 次；2611s：88 次，间隔稳定 ≈30s） |
| uart2 零 TX | ✅ 通过（两份日志 `TX>` 0 条） |
| 存活判据（uart0/uart2 配置判据串 + 超时 FAIL） | ✅ 通过（长跑正常命中 818/816 次后，固件崩溃静默 10s 内判 FAIL） |
| `detail` 输出（命中次数 + memtrace 次数） | ✅ 通过 |
| 固件问题 | jpegenc 线程 RV_Backtrace（长跑 43.5min 后）→ 转固件工程师；脚本侧已能及时判 FAIL |
