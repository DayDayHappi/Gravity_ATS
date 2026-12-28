"""memtrace 定时发送模块（ADR-026）：一次动作 —— 向主串口裸发一次 ``memtrace``。

一次测试动作 = 向 ``console`` 执行一次 ``send_raw(f"{command}\\n")``：
- **不等回显、不设 expect、不作判据**（沿用 ADR-025 语义）；发送失败 / 无 console
  仅 ``logger.warn`` 留痕，返回 PASS（detail 记告警），**不得 FAIL/抛异常**。
- 命令取 ``config/modules/memtrace.yaml`` 的 ``command``（缺键用
  ``drivers/memtrace_commands.py::MEMTRACE_COMMAND_DEFAULT``）；非法（空/非字符串）
  → ``ERROR``（不静默）。
- 禁止：for 循环、场景感知、``exec_sync``/``exec_async``、等待/判断回显
  （每次执行/隔几轮由 Scenario/Runner 驱动，ADR-007）。
"""
from .base import TestModule, register
from ..core import logger
from ..drivers.memtrace_commands import MEMTRACE_COMMAND_DEFAULT


@register("memtrace")
class MemtraceModule(TestModule):
    """按 Runner 调度向主串口发送一次 memtrace 的轻量动作模块。"""

    depends = []

    def run(self, ctx, console, params=None):
        self.config = self._merge(params)

        # 命令解析：缺键 → 缺省常量；非法（空/非字符串）→ ERROR（不静默）
        raw = self.config.get("command", MEMTRACE_COMMAND_DEFAULT)
        if not isinstance(raw, str) or not raw.strip():
            return self._error(
                f"memtrace 配置非法：command 须为非空字符串，实际 {raw!r}")
        command = raw.strip()

        # 无 console：仅告警，不作判据（返回 PASS）
        if console is None:
            logger.warn(f"memtrace: 无 console，未发送 {command!r}（仅告警，不作判据）")
            return self._pass(f"无 console，未发送 {command!r}")

        # 一次裸发（不等回显、不作判据）
        try:
            console.send_raw(f"{command}\n")
        except Exception as e:
            logger.warn(f"memtrace: 发送 {command!r} 失败（仅告警，不作判据）: {e}")
            return self._pass(f"发送 {command!r} 失败（仅告警，不作判据）: {e}")

        logger.info(f"memtrace: TX {command!r}（单次裸发，不等回显）")
        return self._pass(f"已发送 {command!r}")
