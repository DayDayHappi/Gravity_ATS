# 测试报告：AON 双串口基线观测（20261225_155825）

> 数据源：`logs/aon/20261225/20261225_155825/`（`uart0.log` 6245 行 / `uart2.log` 2183 行 / `run.log` / `serial.log` 0 字节）。
> 场景：`--scenario aon`（ADR-023，零 TX），uart0=COM14、uart2=COM13 @2000000，`aon_capture` 60s，PASS。
> 用途：为 ADR-024 存活判据提供基线（周期、最大间隔、首次命中、跨 chunk 情况）。

## 1. 目标判据实测

| 通道 | 判据串 | 命中次数 | 间隔(min/max/mean) | 首次命中（相对模块开始） | 跨 chunk 切行 |
|---|---|---|---|---|---|
| uart0 | `Capture completed successfully.` | 12~13（截断1处） | 2.78 / 3.41 / 2.92s | ≈23.6s | 1 次（`succ`+`essfully.`） |
| uart2 | `AON send cmd: ch2=0xa5c00401 (cmd=4 param=1)` | 13 | 1.56 / 4.21 / 2.81s | ≈23.6s | 2 次（`cmd=`+`4 param=1` 等） |

- 说明：按**跨 chunk 拼接**（重建连续流）统计为 13 次；按**单行 grep** 会少计（切行行不计）。
- 模块开始时刻 = 15:58:26.152，首次命中 15:58:49.755/49.766（≈23.6s），此前约 15.9s 为静默 + 板端启动窗口（`[AONGATE] boot window closed` 在 uart2 15:58:30.610 仅 1 次，非周期项）。

## 2. 其它周期标记（参考，非本判据）

- uart0：`Capture Stop Success: total frames = 1`、`cam open/start/close/exit success`、`razor core resume boot ok`、`JX009 A45 idle, receive req 0x20001`——周期 ≈3s。
- uart2：`[AON] frame id:N, trigger npu`、`AON receive ack 0x20002`、`AON power on/off Razor`、`PD_HIO power on/off`、`[yolo26] 1 class(es) present`——周期 ≈3s。
- `[AONGATE]` 仅开机 1 次，不适合做周期判据。

## 3. 对判据的推论

1. 首命中前有约 23.6s 静默 → 需 `startup_grace_s`（建议 ≥30s），否则启动即误判。
2. 两串正常最大间隔 4.21s → `timeout_s` 建议 10s（留余量，待真机验证）。
3. 两串均出现跨 chunk 切行 → 匹配必须跨 chunk 拼接，不能单行匹配。
