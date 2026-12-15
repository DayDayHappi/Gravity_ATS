# Code Agent 任务单：收尾去交互化 —— 删除问题询问 + 全终止路径自动上传

> 由 Document Agent 出具。**状态：已定稿，可交 Code Agent 实施**。
> 依据：[ADR-019](../02_design/decision_record/ADR-019-收尾去交互化与自动上传.md)（用户 2026-12-11 拍板「彻底删除」）。
> 作用分支：`feat/windows_rebuild_app_arch`（合回 `new_arch`）。
> 变更级别：**Level 1**（收尾流程收敛 + `Ctrl+C` 中断态修正；不新增系统边界、不动 Scenario/Runner tasks 主链/Module/Driver）。
> **禁止**：在本任务中顺带重构、优化、改动测试判据或其他流程。

## 0. 背景

`ATS/main.py` 收尾阶段存在阻塞式 `input()`（`_record_test_problem()`，问「本次测试有什么问题？」），
挡在 `upload_run()` 之前，导致上传必须人工按回车才触发，破坏无人值守自动上报（ADR-017 目标）。

**用户决策（2026-12-11）：彻底删除该问题记录功能**（非保留为可配置）。

## 1. 目标

1. 彻底删除「测试结束问题询问」功能及其产物。
2. 正常 / 异常 / `Ctrl+C` 停止后，**无需人工输入**即执行 `upload_run`。
3. `Ctrl+C` 停止时 `execution_state` 标为 `aborted`（现误标 `completed`）。

## 2. 改动清单（源码）

### 2.1 `ATS/main.py`

| 动作 | 位置 | 说明 |
|---|---|---|
| **删除** `_record_test_problem()` 函数 | L140–166 | 整个函数删除 |
| **删除** 其调用 | L303–304（`# 7.5 询问本次测试问题` + `_record_test_problem(run_ts, problem_root)`） | 含注释行 |
| **改** `_resolve_output_dirs()` | L104–137 | 不再解析/返回 `problem_root`：返回值由 `(log_root, report_root, problem_root)` 改回 **`(log_root, report_root)`**；删除 `problem_root = os.path.join(log_base, scenario_name, "problem")` 及其 docstring 描述 |
| **改** 调用点 | L236–237 | `log_root, report_root, problem_root = _resolve_output_dirs(...)` → `log_root, report_root = _resolve_output_dirs(...)` |
| **确认** 无残留 | 全文件 | 无 `problem_root` / `_record_test_problem` / `input(` 残留引用（`--power-stress` 分支的 `input` 无关，另见 §4） |

> 收尾顺序保持：`gen_report() → close_run_logs() → upload_run() → close()`。删除的仅是原 `_record_test_problem()` 这一段，`close_run_logs()` 仍在 `upload_run()` 之前（ADR-017 §6 红线：先落盘再算摘要）。

### 2.2 `ATS/core/runner.py`（`Ctrl+C` 中断态修正）

- 现状：`run()` 的 `except KeyboardInterrupt:`（L83）只 `logger.warn("用户中断循环")` 后返回，**未置中断标记**；`main.py` 依据 `manager.scenario_aborted` 判 `execution_state`，导致 `Ctrl+C` 被标 `completed`。
- 改法（择一，Code Agent 按最小改动选定）：
  - **A（推荐）**：`except KeyboardInterrupt` 分支同时置 `self.scenario_aborted = True`，与 `ScenarioAbort` 分支一致。`main.py` 无需改判据（`execution_state = "aborted" if (env_error or manager.scenario_aborted) else "completed"` 即可覆盖）。
  - **B**：新增独立 `self.interrupted = True`，`main.py` 判据并入 `manager.interrupted`。
- 验证点：`Ctrl+C` 停止后 `upload_run` 收到 `execution_state="aborted"`。

> `SIGINT` 落在收尾阶段（`gen_report`/`upload_run` 之间）导致跳过上传的窗口，属进程级中断固有风险；如需加固，可在收尾段外包 `except KeyboardInterrupt` 保护并继续上传——**列为可选增强**，非本任务必做（ADR-019 §3 末行已声明该窗口不可避免）。

## 3. 验证

1. **离线**：`python3 -m ATS.main --scenario normal --no-interactive-wifi`（或 `--dry-run` 后的最小真机）——跑完**无任何 `input()` 停顿**，直接进入上传阶段。
2. **`Ctrl+C`**：循环中按 `Ctrl+C`，确认不卡输入、直接上传，`upload.log` 中 `execution_state=aborted`。
3. **产物**：运行目录下**不再生成** `problem/` 目录与 `problem/<run_ts>.log`。
4. **回归**：`upload.enabled=false` 时零网络请求、退出码不变；上传失败仍只告警不改退出码。
5. **残留扫描**：`grep -rn "problem_root\|_record_test_problem" ATS/` 应为 **0 命中**。

## 4. 边界（不要动）

- **保留** WiFi 交互选择（`wifi.interactive` / prepare 阶段），与收尾无关。
- `--power-stress` 分支（`main.py` L205–228）不在本任务范围。
- 不改 ADR-017 的上传协议、清单、`portal_upload.py`。
- 不新增 ADR（ADR-019 已定稿）。

## 5. 文档影响（Document Agent 已同步，Code Agent 无需改文档）

- [ADR-019](../02_design/decision_record/ADR-019-收尾去交互化与自动上传.md)（新增，已定稿）。
- `01_architecture/interface_spec.md`：已删「问题记录」输出目录条目（§4）。
- `02_design/windows_cli_exe打包发布方案.md`：红线中「结束 problem 询问」已注明删除（L54）。
- `05_handoff/known_issue.md`：已登记「`Ctrl+C` 中断误标 completed」（待修复项）。
- `05_handoff/next_step.md` / `current_status.md`：已登记本任务（P0·待实施）。

## 6. 完成后

Code Agent 按工程红线在 `docs/03_development/devlog/` 新建 `<YYYYMMDD>_<HHMM>_收尾去交互化自动上传.md` 并更新其 README 索引。
