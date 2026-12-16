"""x0 固件命令前缀包络（ADR-020，协议唯一来源）。

新固件（``BUILD-MCU-094``，profile ``X0_FACTORY``，board ``EVB_X0``）要求业务命令
经 ``x0`` 路由器**包络**后才能被固件分发；本模块是**包络规则**与**工厂引导协议**的
唯一维护位置，通信层/业务层只 import 引用，不内联协议字符串（ADR-011）。

设计要点（沿用 ADR-020 决策）：
- 内层命令常量（``drivers/<module>_commands.py``）保持**原文**（如 ``cam_run photo``）；
  包络由通信层在**发送前**统一拼接，故旧固件（不加包络）与新固件共用同一份命令表。
- **按固件 profile 分派**（与 ADR-013 同范式）：默认（未声明）= 旧固件 = 不加任何前缀，
  旧链路逐字不变。

包络规则（来自真机日志 test_report_20261215 §2）：

- ``cam_run photo``                → ``x0 media vx cmd cam_run photo``
- ``cam_run video start`` / ``stop`` → ``x0 media vx cmd cam_run video start|stop``
- ``cam_set video ...``            → ``x0 media vx cmd cam_set video ...``
- ``cam_run live start <url>``     → ``x0 media vx cmd cam_run live start <url>``
- ``cam_set live bitrate <N>``     → ``x0 media vx cmd cam_set live bitrate <N>``
- ``utest_run <case>``             → ``x0 media vx utest_run <case>``（**无 ``cmd``**）
- ``x0 mode factory``              （工厂入口，无 ``media vx``）
- WiFi / eMMC / FTP / ``echo`` 哨兵 → **形态未定（TODO-CONFIRM B1）**，当前原样透传

即：cam 命令族统一 ``x0 media vx cmd <内层命令>``；utest 用独立子前缀
``x0 media vx utest_run <case>``（外层同 ``x0 media vx``，但不带 ``cmd``）。
"""
from types import MappingProxyType
from typing import Mapping

# 固件 profile 选择键（scenario.firmware_profile）取值域：
#   "default"（缺省）/ 其它未声明值 → 旧固件，不加包络（向后兼容，逐字不变）
#   "x0" → 新固件 X0_FACTORY，启用 x0 包络
PROFILE_DEFAULT = "default"
PROFILE_X0 = "x0"
_X0_PROFILES = frozenset({PROFILE_X0})

# 包络片段（协议原文，唯一来源）。
_MEDIA_PREFIX = "x0 media vx "
_CMD_SUBPREFIX = "cmd "
_UTEST_INNER = "utest_run "                 # 内层 utest 命令前缀（cam 家族之外的判别）
_UTEST_WIRE = _MEDIA_PREFIX + "utest_run "  # "x0 media vx utest_run "


# 工厂模式入口命令（无 ``media vx``；ADR-020 §1.2）。该命令本身已是外层形态，
# 不再经 apply_envelope（不以 cam_/utest_run 开头，天然透传）。
FACTORY_MODE_COMMAND = "x0 mode factory"

# 工厂态就绪判据正则（ADR-020 §3 / ADR-022 D4）——**必须是真实工厂态状态串**，严禁用
# 命令回显 / ``[VX_CMD] rc=`` 当就绪判据（红线「哨兵 ≠ 业务完成」）。
# 真机（同一行）：``[X0D] type=MODE mode_v=1 current=FACTORY target=FACTORY phase=READY ...``。
# **收紧为联带 `current=FACTORY`**（`phase=READY` 亦现于它种 reason，单用会误命中，ADR-022 D4）。
FACTORY_MODE_READY_RE = r"current=FACTORY\b[^\n]*phase=READY"
# 工厂引导重试参数（ADR-020 §3 / ADR-022 D4，2026-12-16 真机校正）：
# **进 FACTORY 需「抢重启后的 SELECT_WINDOW（~3s）」**——首次 `x0 mode factory` 触发整板
# reboot，重启后开一个 `window_ms=3000` 的 SELECT_WINDOW；**必须在该窗口内再发一次**
# `x0 mode factory` 才进入 FACTORY（错过窗口 → 回 NORMAL，下次发送又触发一次 reboot）。
# 故策略是**快速连发**（每 ~1s 一发、每次快速返回），**不能**用「阻塞长窗口」——
# 阻塞 15s 会让两次发送间隔 ~18s，永远错过 3s 窗口（真机实测 5/5 全失败）。
# 单次等待窗口 = 发送节拍（默认 1s）；重启窗口内重发回 `[VXOTA] op=BUSY rc=-101`（中间态，
# 不命中就绪 → 自然重试）。可由 system.firmware.factory 覆盖。
FACTORY_MODE_MAX_ATTEMPTS = 10
FACTORY_MODE_INTERVAL = 1.0          # 相邻两次发送的节拍（秒，= 单次等待窗口）
FACTORY_MODE_ATTEMPT_TIMEOUT = 1.0   # 单次「发送后等就绪」窗口（秒）；= 发送节拍
FACTORY_MODE_SHELL_CONFIRM_TIMEOUT = 5.0   # 就绪后 best-effort 确认 `msh />` 出现（秒）

# 内层命令 -> 包络类型：按前缀判别（其余原样透传）。不可变映射，避免散落。
# 注意：cam 命令族含 cam_run / cam_set / 其它 cam_*；utest 用独立子前缀。
_CAM_FAMILY_PREFIX = "cam_"


# ---------------------------------------------------------------------------
# 固件自带回显行哨兵（ADR-021 方案 A，通信层协议唯一来源）
# ---------------------------------------------------------------------------
# 真机证据（test_report_20261215 §2 / §10.3）：x0 固件顶层 `x0` op 路由器**不识别 `echo`**
# （裸 / 带引号 5/5 被拒：`[X0D] type=OP module=none op=invalid ... rc=ARG`）→ 旧「发命令 +
# `echo "<token>"`」哨兵 token 永不出现，`exec_sync` 全线超时。改用固件对每条命令**自带的
# 结构化回显行**作「命令已送达」哨兵。
#
# 语义红线：固件回显行**只表「命令被固件接受/处理」，不是业务完成**（「哨兵 ≠ 业务完成」）。
# 到达时序（真机 §10）：回显行紧跟命令（utest `[VX_UTEST] ... phase=TX` ≈16ms、cam
# `[VX_CMD] phase=TX` ≈10ms），**早于业务完成**（utest result 行 / photo `Capture completed`）。
#
# 按命令族取值（不可变，避免两处漂移）；业务层零感知（ADR-011）。
X0_SENTINEL_BY_FAMILY: Mapping[str, str] = MappingProxyType({
    "cam":   r"\[VX_CMD\] phase=TX",              # cam_set / cam_run
    "utest": r"\[VX_UTEST\] case=\S+ phase=TX",   # utest_run
    "mode":  r"\[X0D\] type=MODE\b",              # x0 mode factory
    "op":    r"\[X0D\] type=(?:OP|MEDIA)\b",      # 通用 x0 op 兜底
})

# 哨兵自动选择键：命令内层前缀 -> 命令族。
_SENTINEL_PREFIXES = (
    (_CAM_FAMILY_PREFIX, "cam"),                    # cam_set / cam_run / cam_*
    (_UTEST_INNER, "utest"),                        # utest_run
    (_MEDIA_PREFIX + _CMD_SUBPREFIX, "cam"),        # 已包络形态 x0 media vx cmd ...（防御性）
    (_UTEST_WIRE, "utest"),                         # 已包络形态 x0 media vx utest_run ...（防御性）
    ("x0 mode", "mode"),                            # x0 mode factory
)

# ---------------------------------------------------------------------------
# x0 存活/就绪信号（ADR-022 D1，就绪语义协议唯一来源）
# ---------------------------------------------------------------------------
# x0 固件 **NORMAL 态无 shell**（`msh />` 仅 FACTORY 态出现，真机归档日志佐证），
# 故 `wait_for_ready` 不能用 `msh />`。x0 的就绪语义 = **「板已 boot 且 UART 在响应」**
# （不含「shell 可用」，shell 由 `factory_mode_enter` 建立）。
#
# 真机取证（logs/x0_cam/20261216/20261216_161125/serial.log，60s NORMAL 稳态）：
#   - `[X0D] type=`：boot 期密集（121 行），**稳态 0 次**（非周期）→ 单用不可靠；
#   - `[CPU_PROFILE]`：**~1s 周期稳定出现（60 次/60s）** → 稳态心跳；
#   → 取**并集**：boot 期命中 `[X0D] type=`、稳态命中 `[CPU_PROFILE]`，持续有其一即「存活」。
#   （TODO-CONFIRM D1-signal：最终正则以真机为准；已用现有真机日志取证。）
X0_READY_RE = r"\[X0D\] type=|\[CPU_PROFILE\]"
# x0 探测指纹集（ADR-022 D5）：NORMAL 态「发 `\n` 读窗口」内可命中的存活信号
# （`msh />` 在 NORMAL 态无；冷启动 banner 已过）。与 `X0_READY_RE` 同源。
X0_FINGERPRINT_PATTERNS = [
    r"\[X0D\] type=",
    r"\[CPU_PROFILE\]",
    r"GravityXR\.cn\s+Build",
]

# x0 固件自检（health_check）用只读 op：固件不认 echo，改发一条**不触发 reboot**的
# 只读查询，等固件回显行 `[X0D] type=MEDIA` 证明收发链路正常（波特率对、不乱码）。
# D6 / TODO-CONFIRM C2：NORMAL 态该 op 是否回 `[X0D] type=MEDIA` 未真机验证；若 NORMAL 态
# 不回，则回退用 x0 存活信号（`X0_READY_RE`）作自检判据——二者任一命中即视为链路正常。
X0_HEALTHCHECK_COMMAND = "x0 media vx utest_list"
X0_HEALTHCHECK_EXPECT = r"\[X0D\] type=MEDIA"


def sentinel_for_command(command: str) -> str:
    """按内层命令前缀自动选「固件回显行哨兵」正则（ADR-021 方案 A）。

    业务层零改动：通信层在 ``exec_sync``（x0 profile）按命令前缀自动判定；
    仅当自动判定不可靠时才由调用方显式传 ``sentinel_re`` 覆盖。

    规则（命令族 -> 回显行）：
      - ``cam_*``                  -> ``[VX_CMD] phase=TX``（cam_set / cam_run）
      - ``utest_run ...``          -> ``[VX_UTEST] case=... phase=TX``
      - ``x0 mode ...``            -> ``[X0D] type=MODE``
      - 其它（通用 x0 op）          -> ``[X0D] type=(OP|MEDIA)``
    """
    c = command.strip()
    for prefix, family in _SENTINEL_PREFIXES:
        if c.startswith(prefix):
            return X0_SENTINEL_BY_FAMILY[family]
    return X0_SENTINEL_BY_FAMILY["op"]


def is_x0_profile(profile) -> bool:
    """判断给定固件 profile 是否启用 x0 包络（大小写/空白不敏感）。"""
    return isinstance(profile, str) and profile.strip().lower() in _X0_PROFILES


def apply_envelope(command: str, profile=None) -> str:
    """按固件 profile 给**内层命令**加 x0 包络；默认（旧固件）原样返回。

    Args:
        command: 内层命令原文（如 ``cam_run photo`` / ``utest_run flash_read``）。
        profile: 固件 profile 选择键（``ctx.firmware_profile``）；None/未知 → 旧固件。

    Returns:
        发送到串口的最终命令：x0 profile 时按族拼接前缀；否则原样返回（逐字不变）。
    """
    if not is_x0_profile(profile):
        return command
    if command.startswith(_UTEST_INNER):
        # utest：拆出内层，套独立子前缀（无 cmd）。
        return _UTEST_WIRE + command[len(_UTEST_INNER):]
    if command.startswith(_CAM_FAMILY_PREFIX):
        # cam 命令族：统一 cmd 子前缀。
        return _MEDIA_PREFIX + _CMD_SUBPREFIX + command
    # 其它（WiFi/eMMC/FTP/echo 哨兵）→ 形态未定（TODO-CONFIRM B1），原样透传。
    return command


# 供文档/审阅引用的「最终生效包络规则表」（不可变，避免两处漂移）。
ENVELOPE_RULES = MappingProxyType({
    "cam_family": _MEDIA_PREFIX + _CMD_SUBPREFIX + "<内层命令>",
    "utest": _UTEST_WIRE + "<case>",
    "factory": FACTORY_MODE_COMMAND,
})
