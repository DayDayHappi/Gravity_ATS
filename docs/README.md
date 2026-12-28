# 文档导航（Docs README）

> 本文件是文档知识库的**唯一导航入口**。Code Agent 只需读本文件，再按任务类型决定读哪些文件，**不要全量扫描**。

## 项目是什么

为 **VX100 EVB 板**开发的上位机自动化测试脚本（串口控制 + WiFi/FTP/RTMP 验证），详见 [00_project/overview.md](00_project/overview.md)。

## 按任务类型导航

### 接手项目（第一次接触）

1. [00_project/overview.md](00_project/overview.md) — 项目是什么
2. [01_architecture/system_architecture.md](01_architecture/system_architecture.md) — 架构分层
3. [05_handoff/current_status.md](05_handoff/current_status.md) — 当前状态
4. [05_handoff/next_step.md](05_handoff/next_step.md) — 该干什么

### 普通代码修改

1. [00_project/overview.md](00_project/overview.md)
2. [01_architecture/module_design.md](01_architecture/module_design.md)（对应模块）
3. 对应代码

### 架构修改

1. `00_project/` + `01_architecture/` 全部
2. [02_design/decision_record/](02_design/decision_record/) 相关 ADR

### 性能 / 耗时分析

1. [04_testing/test_report_20261105_压测耗时分析.md](04_testing/test_report_20261105_压测耗时分析.md) — stress 19.7h 耗时拆解与优化项
2. 对应模块源码（`modules/photo.py`、`drivers/ftp_client.py`）

### 固件能力实测（x0 / app 重构固件适配）

1. [04_testing/test_report_20261215_x0固件_app重构实测.md](04_testing/test_report_20261215_x0固件_app重构实测.md) — 新固件（`Build-MCU-094`，`X0_FACTORY`）命令前缀（cam `x0 media vx cmd <cmd>` / utest `x0 media vx utest_run <case>`）、工厂引导（`x0 mode factory` 需 ≥5 遍）、photo 完成串疑变、utest case 集增删（§七 TODO-CONFIRM）
2. 相关决策：[ADR-020](02_design/decision_record/ADR-020-x0固件命令前缀包络与工厂引导.md)、[任务单](03_development/archive/code_task_x0命令前缀与工厂引导.md)、[known_issue](05_handoff/known_issue.md)、[next_step](05_handoff/next_step.md)

### 固件能力实测（photo 拍照矩阵）

1. [04_testing/test_report_20261120_photo_mode_size全枚举.md](04_testing/test_report_20261120_photo_mode_size全枚举.md) — `cam_set photo <mode> size <size>` 42 组合实测（15 可拍 / 12 被拒 / 10 open 失败 / 5 fcov 有毒）；`8m/w8m` 危险、`fcov` 须排除
2. 相关决策：[ADR-018](02_design/decision_record/ADR-018-photo参数结构化.md)、[任务单](03_development/archive/code_task_photo_size关键字显式化.md)、[known_issue](05_handoff/known_issue.md)

### 需求整理（待实施）

1. [新增需求_photo拍照时间检测.md](03_development/archive/新增需求_photo拍照时间检测.md) — **已实施（devlog `20261222_1401`）**：拍照成功路径解析固件时间戳（`encDone`=末条`lastPIC1` / `strmOn` / `SnapStream E` / `frame_num`=主图张数），按 `(frame_conv+frame_num)*factor*frame_ms*1000` 判拍照耗时异常（**只写 detail，不改 PASS/FAIL**；开关 `photo_time_check` 默认开；Level 1，无 ADR）。任务单 [code_task_photo拍照时间检测.md](03_development/archive/code_task_photo拍照时间检测.md)
2. **AON 双串口模式（ADR-023/024/025）**：`config/aon.yaml` 绑定 `uart0`/`uart2`（均 2000000），`--scenario aon` 同开两串口、保存 `uart0.log`+`uart2.log`；`power_switch` 能力接线但不启用。**已实施·真机通过**：ADR-023 双串口/双日志；ADR-024 存活判据（`liveness.*` 跨 chunk 匹配，超时 FAIL）；ADR-025 采集期每 30s 向 uart0 发 `memtrace`（`memtrace.*` 配置化、不等回显不作判据、uart2 零 TX）。决策 [ADR-023](02_design/decision_record/ADR-023-AON双串口模式.md)、[ADR-024](02_design/decision_record/ADR-024-AON存活判据.md)、[ADR-025](02_design/decision_record/ADR-025-AON定时发送memtrace.md)、devlog [20261225_1648](03_development/devlog/20261225_1648_aon_memtrace定时发送.md)、验证 [test_report_20261225_AON定时memtrace与长跑验证.md](04_testing/test_report_20261225_AON定时memtrace与长跑验证.md)、任务单 [code_task_aon_memtrace.md](03_development/archive/code_task_aon_memtrace.md)、基线 [test_report_20261225_AON双串口基线观测.md](04_testing/test_report_20261225_AON双串口基线观测.md)
3. 相关：[next_step](05_handoff/next_step.md)（P0 待办）
4. **stress 按轮数定时发送 memtrace（ADR-026）**：新增 `Task.every_n_cycles`（Scenario 声明 + Runner `cycle % N` 跳过，缺省 1 每轮）+ 单动作模块 `memtrace`（`send_raw` 一次、不等回显/不作判据）+ `config/modules/memtrace.yaml`；`stress.yaml` tasks 末尾 `every_n_cycles: 5`（默认口径 TODO-CONFIRM）。决策 [ADR-026](02_design/decision_record/ADR-026-按轮次间隔任务与stress定时memtrace.md)、任务单 [code_task_stress定时memtrace.md](03_development/archive/code_task_stress定时memtrace.md)。**待实施**

### 固件能力实测（video 录像矩阵）

1. [04_testing/test_report_20261123_video关键字式60组合实测.md](04_testing/test_report_20261123_video关键字式60组合实测.md) — `cam_set video` 关键字式语法 60 组合实测（OK 47 / SET_FAIL 12 / STUCK 1）；**固件只认关键字式**（位置式被拒）、1080p+fps60 不支持、`sd1080p fps60 eis2 h265` 固件 stop 挂死
2. 相关：[known_issue](05_handoff/known_issue.md)、[next_step（Level 2 语法修正 + video_only 任务单）](05_handoff/next_step.md)

### Bug 修复

1. [01_architecture/module_design.md](01_architecture/module_design.md)（对应模块）
2. [03_development/bugfix/](03_development/bugfix/) 相关记录
3. 代码

## 目录结构

| 目录 | 内容 | 何时读 |
|------|------|--------|
| `00_project/` | 项目定位 / 术语 / 路线图 | 接手时 |
| `01_architecture/` | 分层 / 模块职责 / 数据流 / 接口 | 改代码前 |
| `02_design/` | ADR 设计决策 | 架构修改时 |
| `03_development/` | devlog 历史 + bugfix + archive | 排查历史时 |
| `04_testing/` | 测试策略 / 用例 / 测试报告 | 验证时 |
| `05_handoff/` | 当前状态 / 环境 / 已知问题 / 下一步 | 接手时 |

## 红线速记

- **改代码必留痕**：在 `03_development/devlog/` 新建 `<YYYYMMDD>_<HHMM>_<描述>.md` 并更新其 README 索引。
- **模块红线**：模块只实现一次测试动作 + 参数接口，循环/重复/时长由 Scenario/Runner 驱动。
- **ftp_server 只发一次**；ftp 每次下载前重建连接。
- **配置三层别放错**：环境→system.yaml，模块参数→modules/*.yaml，流程→scenarios/*.yaml。
- **协议与判据分离（ADR-011）**：串口命令/判据/超时/正则/路径沉淀到 `ATS/drivers/<module>_commands.py` 唯一来源，业务只 import 引用；**新增检测项同样遵守**。
