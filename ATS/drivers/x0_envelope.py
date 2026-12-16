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

# 工厂态就绪判据正则（TODO-CONFIRM B2）——**必须是真实工厂态状态串**，严禁用命令
# 回显 / ``[VX_CMD] rc=`` 当就绪判据（红线「哨兵 ≠ 业务完成」）。
# 真机日志候选：``current=FACTORY ... phase=ACCEPTED`` → 板重启 → ``... phase=READY``。
FACTORY_MODE_READY_RE = r"phase=READY"
# 工厂引导重试参数（用户实测：有时 1 遍起不来，典型 ≥5 次）。可由 system.firmware 覆盖。
FACTORY_MODE_MAX_ATTEMPTS = 5
FACTORY_MODE_INTERVAL = 3.0          # 相邻两次尝试之间的间隔（秒）
FACTORY_MODE_ATTEMPT_TIMEOUT = 8.0   # 单次等待就绪窗口（秒）

# 内层命令 -> 包络类型：按前缀判别（其余原样透传）。不可变映射，避免散落。
# 注意：cam 命令族含 cam_run / cam_set / 其它 cam_*；utest 用独立子前缀。
_CAM_FAMILY_PREFIX = "cam_"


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
