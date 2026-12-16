"""x0 固件引导顺序与就绪语义离线单测（ADR-022）。

覆盖任务单 §5 离线验收：
1. default：``wait_for_ready`` 就绪正则逐字不变（仍认 `msh />`/`FW start ok`）。
2. x0：就绪正则 = x0 存活信号（`[X0D] type=`/`[CPU_PROFILE]`），**不要求 `msh />`**。
3. x0 存活信号命中 → ``wait_for_ready`` 通过（mock NORMAL 遥测）；板死（无任何信号）→ 仍失败。
4. ``_action_serial_init`` 按 profile 分派：x0 无存活信号 → raise（fail-closed）；default 不变。
5. factory 就绪正则收紧含 `current=FACTORY`；`phase=READY` 单独出现不误命中。
6. 探测指纹按 profile 分派（D5）：x0 指纹集含 NORMAL 遥测。
"""
import re
import threading
import unittest
from collections import deque

from ATS.core.serial_console import (
    SerialConsole, _READY_RE_SETS, _FINGERPRINT_SETS, _FINGERPRINT_SET_RE,
)
from ATS.drivers import x0_envelope as xe


class ReadyRegexDispatchTest(unittest.TestCase):
    """D1：就绪信号按 profile 分派。"""

    def test_default_ready_regex_unchanged(self):
        """default 仍认 msh />（逐字不变）。"""
        pat = _READY_RE_SETS["default"]
        self.assertIsNotNone(pat.search("msh /emmc>"))
        self.assertIsNotNone(pat.search("FW start ok"))

    def test_x0_ready_regex_has_liveness_not_msh(self):
        pat = _READY_RE_SETS["x0"]
        # x0 存活信号命中
        self.assertIsNotNone(pat.search("[X0D] type=MODE current=NORMAL"))
        self.assertIsNotNone(pat.search("[CPU_PROFILE] end_ms=3001"))

    def test_x0_ready_regex_matches_normal_telemetry(self):
        """实机 NORMAL 稳态行（取自 serial.log）须命中 x0 就绪正则。"""
        lines = [
            "[16:11:31.785] RX< [X0D] type=MODE mode_v=1 current=NORMAL target=NORMAL phase=DEGRADED",
            "[16:12:22.493] RX< [CPU_PROFILE] end_ms=61003 interval_ms=1000 stimer_ticks=32000",
        ]
        pat = _READY_RE_SETS["x0"]
        for ln in lines:
            self.assertIsNotNone(pat.search(ln), ln)


class WaitForReadyX0Test(unittest.TestCase):
    """wait_for_ready 在 x0 就绪集下的实际行为（存活信号有/无）。"""

    def _console(self, ready_set, rx_history):
        c = SerialConsole.__new__(SerialConsole)
        c.port = "/dev/null"
        c.baudrate = 2000000
        c.timeout = 2.0
        c.ready_timeout = 60
        c.sentinel_timeout = 5.0
        c.firmware_profile = "x0"
        c._ready_re = _READY_RE_SETS.get(ready_set, _READY_RE_SETS["default"])
        c._buffer = deque(maxlen=65536)
        c._buffer_seq = 0
        c._buffer_lock = threading.Lock()
        c._cond = threading.Condition(c._buffer_lock)
        for text in rx_history:
            c._buffer_seq += 1
            c._buffer.append((c._buffer_seq, text))
        # 抑制主动发回车（无真实串口）
        c.send_raw = lambda data: None
        return c

    def test_x0_liveness_present_passes(self):
        c = self._console("x0", ["[CPU_PROFILE] end_ms=1000\r\n"])
        self.assertTrue(c.wait_for_ready(timeout=2.0))

    def test_x0_no_signal_fails(self):
        """板死（无任何存活信号）→ wait_for_ready 失败（不静默放行）。"""
        c = self._console("x0", ["garbage no signal\r\n"])
        self.assertFalse(c.wait_for_ready(timeout=0.3))

    def test_default_msh_still_required(self):
        c = self._console("default", ["[CPU_PROFILE] end_ms=1000\r\n"])
        # default 就绪集不认 CPU_PROFILE → 失败
        self.assertFalse(c.wait_for_ready(timeout=0.3))


class SerialInitDispatchTest(unittest.TestCase):
    """D2：_action_serial_init 就绪失败处理按 profile 分派。"""

    def _run_serial_init(self, profile, wait_ok, health_ok=True):
        """注入假 SerialConsole，跑 _action_serial_init，返回 (异常 or None)。"""
        import ATS.core.scenario_manager as sm

        class _FakeConsole:
            def __init__(self, *a, **k):
                self.port = "/dev/null"
                self.ready = wait_ok

            def open(self):
                pass

            def close(self):
                pass

            def wait_for_ready(self):
                return wait_ok

            def health_check(self):
                return health_ok

        orig = sm.SerialConsole
        sm.SerialConsole = _FakeConsole
        try:
            from ATS.core.context import Context
            ctx = Context()
            ctx.serial_fingerprint = "default"
            ctx.firmware_profile = profile
            sys_cfg = {"serial": {"port": "/dev/null"}, "firmware": {"profile": profile}}
            try:
                sm.PREPARE_ACTIONS["serial_init"](ctx, sys_cfg)
                return None
            except sm.ScenarioError as e:
                return str(e)
        finally:
            sm.SerialConsole = orig

    def test_default_raises_on_not_ready(self):
        err = self._run_serial_init("default", wait_ok=False)
        self.assertIsNotNone(err)
        self.assertIn("msh", err)

    def test_x0_raises_liveness_timeout(self):
        err = self._run_serial_init("x0", wait_ok=False)
        self.assertIsNotNone(err)
        self.assertIn("x0 板未响应", err)   # 板真死仍 fail-closed，但文案不同

    def test_x0_passes_when_liveness_ok(self):
        err = self._run_serial_init("x0", wait_ok=True)
        self.assertIsNone(err)

    def test_default_passes_when_ready(self):
        err = self._run_serial_init("default", wait_ok=True)
        self.assertIsNone(err)


class FactoryReadyRegexTest(unittest.TestCase):
    """D4：就绪正则收紧含 current=FACTORY。"""

    def test_matches_factory_ready(self):
        pat = re.compile(xe.FACTORY_MODE_READY_RE)
        self.assertIsNotNone(pat.search(
            "[X0D] type=MODE current=FACTORY target=FACTORY phase=READY rc=OK"))

    def test_phase_ready_alone_does_not_match(self):
        """phase=READY 单独（非 FACTORY）不得误命中。"""
        pat = re.compile(xe.FACTORY_MODE_READY_RE)
        self.assertIsNone(pat.search("[X0D] type=OP current=NORMAL phase=READY"))

    def test_send_cadence_fast_for_select_window(self):
        """发送节拍须「快」以抢重启后 ~3s SELECT_WINDOW（ADR-022 D4 真机校正）。

        阻塞长等会拉大发送间隔 → 错过 SELECT_WINDOW（真机 5/5 失败）；节拍须 ≤ 1s。
        """
        self.assertLessEqual(xe.FACTORY_MODE_INTERVAL, 1.0)
        self.assertLessEqual(xe.FACTORY_MODE_ATTEMPT_TIMEOUT, 1.0)
        self.assertGreaterEqual(xe.FACTORY_MODE_MAX_ATTEMPTS, 10)


class FactoryEnterCrossRebootTest(unittest.TestCase):
    """factory_mode_enter：快速连发 + 自循环起点累积输出判就绪（ADR-022 D4 校正）。"""

    class _FakeConsole:
        """最小 console：每次 exec_sync 发命令后把「累积输出」换成当前模拟 RX 段。

        ready_after=N → 前 N 次发送的累积输出不含就绪行，第 N+1 次起含（模拟跨 reboot 后命中）。
        """

        def __init__(self, ready_after=0):
            self.calls = []
            self._ready_after = ready_after
            self._ready_re = None
            self._rx = ""            # 当前累积 RX（_buffer_text_since 返回它）

        def exec_sync(self, cmd, expect=None, timeout=10.0,
                      error_on_no_sentinel=True, sentinel_re=None):
            from ATS.core.result import Response
            self.calls.append((cmd, expect))
            if len(self.calls) > self._ready_after:
                self._rx = "[X0D] type=MODE current=FACTORY target=FACTORY phase=READY"
            return Response(raw="", clean="", success=False, elapsed_ms=1)

        def snapshot_rx_cursor(self):
            return 0

        def _buffer_text_since(self, start_seq):
            return self._rx

        def wait_for_ready_since(self, cursor, timeout=None):
            return True   # 模拟 shell 建立

    def _ctx(self, profile, console):
        from ATS.core.context import Context
        ctx = Context()
        ctx.console = console
        ctx.firmware_profile = profile
        return ctx

    def test_x0_cadence_and_ready_re(self):
        from ATS.core.scenario_manager import PREPARE_ACTIONS
        console = self._FakeConsole(ready_after=3)   # 第 4 次起就绪
        ctx = self._ctx("x0", console)
        PREPARE_ACTIONS["factory_mode_enter"](
            ctx, {"firmware": {"factory": {"interval": 0, "max_attempts": 10}}})
        self.assertEqual(len(console.calls), 4)
        # 连发的都是工厂命令（不重复包络）
        for cmd, _ in console.calls:
            self.assertEqual(cmd, xe.FACTORY_MODE_COMMAND)

    def test_default_skips(self):
        from ATS.core.scenario_manager import PREPARE_ACTIONS
        console = self._FakeConsole()
        ctx = self._ctx("default", console)
        PREPARE_ACTIONS["factory_mode_enter"](ctx, {})
        self.assertEqual(console.calls, [])

    def test_x0_exhausted_warns_not_raises(self):
        from ATS.core.scenario_manager import PREPARE_ACTIONS
        console = self._FakeConsole(ready_after=99)   # 永不就绪
        ctx = self._ctx("x0", console)
        PREPARE_ACTIONS["factory_mode_enter"](
            ctx, {"firmware": {"factory": {"interval": 0, "max_attempts": 10}}})
        self.assertEqual(len(console.calls), 10)   # 达上限发满 10 次


class FingerprintX0Test(unittest.TestCase):
    """D5：探测指纹按 profile 分派，x0 含 NORMAL 遥测。"""

    def test_x0_fingerprint_set_exists(self):
        self.assertIn("x0", _FINGERPRINT_SETS)
        self.assertIn("x0", _FINGERPRINT_SET_RE)

    def test_x0_fingerprint_matches_normal_telemetry(self):
        pat = _FINGERPRINT_SET_RE["x0"]
        self.assertIsNotNone(pat.search("[X0D] type=MODE current=NORMAL"))
        self.assertIsNotNone(pat.search("[CPU_PROFILE] end_ms=3001"))

    def test_x0_fingerprint_does_not_match_garbage(self):
        pat = _FINGERPRINT_SET_RE["x0"]
        self.assertIsNone(pat.search("random noise no signal here"))

    def test_default_fingerprint_unchanged(self):
        """default 指纹仍含 msh />（逐字不变）。"""
        pat = _FINGERPRINT_SET_RE["default"]
        self.assertIsNotNone(pat.search("msh />"))


if __name__ == "__main__":
    unittest.main()
