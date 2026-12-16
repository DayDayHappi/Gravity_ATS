# ADR-021：x0 固件 `exec_sync` 哨兵定界失效与替代方案

## Background

`serial_console.exec_sync` 用「发命令 + `\n` + `echo "<哨兵token>"`」定界：靠固件回显 `echo` 输出行，在 RX 流里找到哨兵 token 作为「命令已返回 shell」的界线（ADR-001）。这是**同步命令的通用机制**，被下列调用依赖（`grep` 实测 27 处引用）：

- `cam_set photo` / `cam_set video`（×2）/ `cam_set live bitrate`
- `utest_run <case>`（全部 utest case）
- `emmc`（mkfs/mount/cd）、`wifi`（ifconfig/scan）、`preclean`（cd /）
- `factory_mode_enter`（`x0 mode factory`）
- **`health_check()`**（`serial_console.py`：开串口后自检 `echo "EVBTEST_HELLO"`）

## Problem

**真机实测（x0 固件 `Build-MCU-094`，2026-12-16，5 次复现）**：本固件**顶层 `x0` op 路由器完全不识别 `echo`**：

| 试发 | 固件回显 |
|---|---|
| `echo hello`（裸） | `[X0D] type=OP module=none op=invalid case=0 phase=REJECTED rc=ARG` |
| **`echo "hello"`（带双引号，= 脚本真实形态）** | **同 `op=invalid rc=ARG`（5/5 全拒）** |
| `x0 media vx cmd echo "hello"` | `[VX_CMD] phase=TX rc=NOT_READY`（当 cam 命令） |

→ 哨兵 token **永不出现在 RX** → `_wait_pattern(sentinel)` 必超时 → **所有 `exec_sync` 命令超时/误判**（含 `health_check`，连 `serial_init` 自检都会失败）。

**根因**：x0 固件的命令面是 **`x0 <路由> <op>` 语法**（`x0 mode factory` / `x0 media vx cmd ...` / `x0 media vx utest_run ...`），**不是通用 msh shell**；`echo` 不在合法 op 集内，被路由器拒绝。ADR-001 的「发 echo 哨兵」前提（板子有通用 shell）**在本固件不成立**。

## Decision

（**用户 2026-12-16 拍板：方案 A**）

**方案 A（采纳）——用「固件自带回显行」作哨兵**：
- 固件对每条命令**本身就回一行结构化确认**，作「命令已送达/已处理」哨兵：
  - `[VX_CMD] phase=TX rc=...`（cam 命令）
  - `[VX_UTEST] case=<case> phase=TX rc=...`（utest）
  - `[X0D] type=MEDIA request=status ...` / `[X0D] type=OP ...` / `[X0D] type=MODE ...`（x0 op 结果）
- `exec_sync` 改为：发命令 → 等**该命令对应的固件回显正则**（而非 echo token）。定界语义仍成立，且**是固件真实回显**（非 echo，符合红线「哨兵 ≠ 业务完成」——它只表「命令被固件接受/处理」）。
- **按固件 profile 分派**：旧固件沿用 `echo` 哨兵**逐字不变**；x0 profile 用固件回显行。

**哨兵正则选择规则（按命令族，收敛到通信层/`x0_envelope`，ADR-011 单一来源）**：

| 命令族 | 哨兵（命令已送达回显） |
|---|---|
| cam 命令（`cam_set`/`cam_run`） | `[VX_CMD] phase=TX`（出现即命令已被固件接受） |
| utest（`utest_run`） | `[VX_UTEST] case=... phase=TX` |
| `x0 mode factory` | `[X0D] type=MODE ... phase=`（或 `[VX_CMD]`/`[X0D] type=OP`） |
| 通用 x0 op | `[X0D] type=` 行 |

- **兜底**：若某命令在超时内**既无对应回显行、也无 expect** → 沿用现有「超时即失败（`error_on_no_sentinel=True`）」语义（不静默放行）。
- **`health_check()`**：x0 profile 改用能回显的 op（发 `x0 mode factory` 看回 `[X0D] type=MODE`/`current=`）替代 `echo "EVBTEST_HELLO"`。

**方案 B（备用，本次不主用）**：无回显命令去哨兵、只等 expect/短超时——对 `cam_set` 这类「固件不再回设置成功串」的命令，方案 A 的 `[VX_CMD] phase=TX` 已能定界，故 A 足够。

## Alternative

- **方案 B（去哨兵等 expect）**：对无正向回显的 `cam_set` 会丢失「命令已返回」定界，不如 A 稳；**列为 A 的兜底**，不单独主用。
- **方案 C（依赖固件提供 echo 等价 op）**：需固件改动，否决。
- **把 `echo` 加到 cam 包络**（`x0 media vx cmd echo`）→ 已证被拒（`rc=NOT_READY`），否决。
- **保留 echo 哨兵、仅加长超时**→ 哨兵永不出现，加时无济于事，否决。
- **每模块各自定界**→ 违反 ADR-011 单一来源，否决。

## Impact

- **通信层**：`serial_console.exec_sync` 的哨兵机制按固件 profile **分派**（旧固件沿用 echo 哨兵、逐字不变；x0 固件用**方案 A 的固件回显行**）。哨兵正则收敛单一来源（建议扩 `x0_envelope.py`）。与 ADR-013/ADR-020 同范式。
- **`health_check()`**：按 profile 换自检命令（旧 `echo "EVBTEST_HELLO"`；新固件发 `x0 mode factory` 看回显）。
- **`exec_async` 不受影响**（本就不发哨兵，只等业务 expect）。
- **受影响命令**：cam_set（photo/video）、utest_run、factory_mode_enter、health_check、cd/preclean（`exec_sync` 通用受益）。
- 文档：本 ADR 登记索引；`01_architecture/system_architecture.md` 的 ADR-001 条目需标注「x0 固件改用固件回显行哨兵」。

## Status

**Accepted（用户 2026-12-16 拍板方案 A）**。真机已确认根因（`echo` 被 `op=invalid rc=ARG` 拒，5/5）。
**待实施**（Code Agent）：[code_task_x0_exec_sync哨兵方案A.md](../03_development/archive/code_task_x0_exec_sync哨兵方案A.md)。
**待真机确认**：x0 固件回显行（`[VX_CMD]`/`[VX_UTEST]`/`[X0D]`）的**到达时延与可靠性**（须早于业务完成、且稳定出现）。

## 关联

- [ADR-001](ADR-001-串口哨兵机制.md)：echo 哨兵机制本体——**本 ADR 揭示其前提（通用 shell）在 x0 固件不成立**，x0 改用固件回显行。
- [ADR-002](ADR-002-串口长命令分片写入.md)：分片写仍有效（与哨兵无关）。
- [ADR-020](ADR-020-x0固件命令前缀包络与工厂引导.md)：同属 x0 固件适配；`exec_async` 路径沿用。
- [ADR-011](ADR-011-串口协议集中化.md)：定界机制属通信层协议，收敛到通信层（不在业务内联）。
