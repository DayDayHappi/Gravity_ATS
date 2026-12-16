"""x0 固件命令包络离线单测（ADR-020）。

覆盖任务单 §9 离线验收：
- default profile（旧固件）：发送命令**不含** `x0` 前缀（逐字不变，回归旧链路）；
- x0 profile：cam 命令发 `x0 media vx cmd ...`、utest 发 `x0 media vx utest_run ...`、
  其它非 cam/utest 命令原样透传（TODO-CONFIRM B1）；
- 包络在**通信层**施加（业务层命令常量保持内层原文）。
"""
import unittest

from ATS.core.serial_console import SerialConsole
from ATS.drivers import x0_envelope as xe


class EnvelopeRuleTest(unittest.TestCase):

    def test_default_profile_no_prefix(self):
        """默认（旧固件）= 不加任何前缀，逐字不变。"""
        for cmd in ("cam_run photo", "cam_run video start", "cam_set video 4k fps 30",
                    "utest_run flash_read", "ifconfig", "ftp_server", "cd /emmc"):
            self.assertEqual(xe.apply_envelope(cmd, "default"), cmd)
            self.assertEqual(xe.apply_envelope(cmd, None), cmd)
            self.assertEqual(xe.apply_envelope(cmd, ""), cmd)

    def test_x0_cam_family_gets_cmd_subprefix(self):
        self.assertEqual(xe.apply_envelope("cam_run photo", "x0"),
                         "x0 media vx cmd cam_run photo")
        self.assertEqual(xe.apply_envelope("cam_run video stop", "x0"),
                         "x0 media vx cmd cam_run video stop")
        self.assertEqual(xe.apply_envelope("cam_set video 3k fps 30 eis 2 format h265", "x0"),
                         "x0 media vx cmd cam_set video 3k fps 30 eis 2 format h265")
        self.assertEqual(xe.apply_envelope("cam_run live start rtmp://x/live/cam", "x0"),
                         "x0 media vx cmd cam_run live start rtmp://x/live/cam")

    def test_x0_utest_no_cmd_subprefix(self):
        self.assertEqual(xe.apply_envelope("utest_run flash_read", "x0"),
                         "x0 media vx utest_run flash_read")
        self.assertEqual(xe.apply_envelope("utest_run cam_test", "x0"),
                         "x0 media vx utest_run cam_test")

    def test_x0_unknown_family_passthrough(self):
        """WiFi/eMMC/FTP/echo 哨兵前缀形态未定（B1）→ 原样透传，不猜。"""
        for cmd in ("ifconfig", "wifi scan", "cd /emmc", "mkfs -t elm sd",
                    "mount sd /emmc elm", "ftp_server", 'echo "__EVBTEST_END_xx__"'):
            self.assertEqual(xe.apply_envelope(cmd, "x0"), cmd)

    def test_factory_command_not_double_enveloped(self):
        """工厂入口本就是外层形态，且不以 cam_/utest_run 开头 → 天然透传。"""
        self.assertEqual(xe.apply_envelope(xe.FACTORY_MODE_COMMAND, "x0"),
                         xe.FACTORY_MODE_COMMAND)


class SerialConsoleProfileTest(unittest.TestCase):
    """验证包络在通信层施加：firmware_profile 决定 TX 原文，无需真实串口。"""

    def _console(self, profile):
        c = SerialConsole.__new__(SerialConsole)
        c.port = "/dev/null"
        c.baudrate = 2000000
        c.timeout = 2.0
        c.ready_timeout = 60
        c.sentinel_timeout = 5.0
        c.firmware_profile = profile
        return c

    def test_default_console_sends_inner(self):
        c = self._console("default")
        self.assertEqual(xe.apply_envelope("cam_run photo", c.firmware_profile),
                         "cam_run photo")

    def test_x0_console_sends_enveloped(self):
        c = self._console("x0")
        self.assertEqual(xe.apply_envelope("cam_run photo", c.firmware_profile),
                         "x0 media vx cmd cam_run photo")
        self.assertEqual(xe.apply_envelope("utest_run flash_read", c.firmware_profile),
                         "x0 media vx utest_run flash_read")

    def test_x0_profile_case_and_whitespace_insensitive(self):
        self.assertTrue(xe.is_x0_profile("X0"))
        self.assertTrue(xe.is_x0_profile("  x0 "))
        self.assertFalse(xe.is_x0_profile("default"))
        self.assertFalse(xe.is_x0_profile(None))


class UtestCaseSetTest(unittest.TestCase):
    """utest case 集按固件 profile 变更（ADR-020 §5）。"""

    def test_new_cases_in_timeout_table(self):
        from ATS.drivers.utest import _common
        for case in ("imu_probe", "key_test", "pmic_rw", "cam_test", "led_test"):
            self.assertIn(case, _common.UTEST_TESTCASES)

    def test_new_modules_registered(self):
        import importlib
        importlib.import_module("ATS.modules")
        from ATS.modules.base import get_module_cls
        for name in ("utest_imu_probe", "utest_key", "utest_pmic_rw",
                     "utest_cam", "utest_led"):
            self.assertIsNotNone(get_module_cls(name), f"{name} 未注册")

    def test_utest_imu_probe_wires_testcase_from_commands(self):
        """imu_probe 模块的 testcase 取自 imu_commands.TESTCASE（唯一来源），且为新固件名。"""
        import importlib
        importlib.import_module("ATS.modules")
        from ATS.modules.base import get_module_cls
        from ATS.drivers.utest import imu_commands
        cls = get_module_cls("utest_imu_probe")
        self.assertEqual(cls.testcase, imu_commands.TESTCASE)

    def test_utest_imu_probe_uses_new_case_name(self):
        """回归锁定（真机 20261216_164631 FAIL 根因）：x0 用例名必须是 imu_probe，非 imu_test。

        旧名 imu_test 会被固件拒（`[VX_UTEST] case=imu_probe phase=TX rc=ARG`）→ 无 result 行 → FAIL。
        """
        from ATS.drivers.utest import imu_commands
        self.assertEqual(imu_commands.TESTCASE, "imu_probe")
        self.assertNotEqual(imu_commands.TESTCASE, "imu_test")

    def test_utest_scenario_declares_ten_cases(self):
        from ATS.core.config import load_scenario, CONFIG_DIR
        raw = load_scenario("utest", CONFIG_DIR)
        sc = raw["scenario"]
        self.assertEqual(sc.get("firmware_profile"), "x0")
        self.assertIn("factory_mode_enter", sc["prepare"])
        mods = [t["module"] for t in sc["tasks"]]
        self.assertEqual(len(mods), 10)
        # 旧 case（移除项）不得再出现在场景
        self.assertNotIn("utest_filesystem", mods)
        self.assertNotIn("utest_i2c", mods)
        self.assertNotIn("utest_imu", mods)


class SerialConsoleApplyOnceTest(unittest.TestCase):
    """包络只在通信层施加一次：``_write_safe`` 写出的字节 = 包络后命令，无二次前缀。"""

    class _FakeSer:
        def __init__(self):
            self.chunks = []

        def write(self, b):
            self.chunks.append(bytes(b))

        def flush(self):
            pass

    def _console(self, profile):
        import threading
        c = SerialConsole.__new__(SerialConsole)
        c.port = "/dev/null"
        c.baudrate = 2000000
        c.firmware_profile = profile
        c._ser = self._FakeSer()
        c._lock = threading.Lock()
        return c

    def _write(self, console, text):
        import ATS.core.serial_console as sc
        orig = sc.logger.log_serial
        sc.logger.log_serial = lambda *a, **k: None   # 不落盘 serial.log
        try:
            console._write_safe(text)
        finally:
            sc.logger.log_serial = orig
        return b"".join(console._ser.chunks).decode()

    def test_write_safe_envelopes_once_for_x0(self):
        c = self._console("x0")
        written = self._write(c, "cam_run photo\n")
        self.assertEqual(written, "x0 media vx cmd cam_run photo\n")
        # 不得双前缀（包络不可重复施加）
        self.assertNotIn("x0 media vx cmd x0 media vx", written)

    def test_write_safe_default_keeps_inner(self):
        c = self._console("default")
        written = self._write(c, "cam_run photo\n")
        self.assertEqual(written, "cam_run photo\n")
        self.assertNotIn("x0", written)


class FactoryModeEnterTest(unittest.TestCase):
    """factory_mode_enter prepare 动作：仅 x0 执行、连发直至就绪、达上限不抛错。

    实现为「快速连发 + 自循环起点累积输出判就绪」（ADR-022 D4 真机校正），故 fake console
    提供 ``snapshot_rx_cursor``/``_buffer_text_since``（累积输出接口）。
    """

    class _FakeConsole:
        def __init__(self, ready_after=0):
            self.calls = []
            self._ready_after = ready_after
            self._rx = ""

        def exec_sync(self, cmd, expect=None, timeout=10.0,
                      error_on_no_sentinel=True, sentinel_re=None):
            from ATS.core.result import Response
            self.calls.append(cmd)
            # 前 ready_after 次调用后累积输出仍无就绪行，之后出现。
            if len(self.calls) > self._ready_after:
                self._rx = "[X0D] type=MODE current=FACTORY target=FACTORY phase=READY"
            return Response(raw="", clean="", success=False, elapsed_ms=1)

        def snapshot_rx_cursor(self):
            return 0

        def _buffer_text_since(self, start_seq):
            return self._rx

    def _ctx(self, profile, console):
        from ATS.core.context import Context
        ctx = Context()
        ctx.console = console
        ctx.firmware_profile = profile
        return ctx

    def test_default_profile_skips(self):
        from ATS.core.scenario_manager import PREPARE_ACTIONS
        console = self._FakeConsole()
        ctx = self._ctx("default", console)
        PREPARE_ACTIONS["factory_mode_enter"](ctx, {})
        self.assertEqual(console.calls, [])   # 旧固件零影响

    def test_x0_loops_until_ready(self):
        from ATS.core.scenario_manager import PREPARE_ACTIONS
        from ATS.drivers import x0_envelope as xe
        console = self._FakeConsole(ready_after=3)   # 第 4 次才就绪
        ctx = self._ctx("x0", console)
        # 缩短重试间隔避免测试变慢
        PREPARE_ACTIONS["factory_mode_enter"](
            ctx, {"firmware": {"factory": {"interval": 0, "max_attempts": 10}}})
        self.assertEqual(len(console.calls), 4)
        self.assertTrue(all(c == xe.FACTORY_MODE_COMMAND for c in console.calls))
        self.assertTrue(all(not c.startswith("x0 media vx") for c in console.calls))

    def test_x0_exhausted_warns_not_raises(self):
        from ATS.core.scenario_manager import PREPARE_ACTIONS
        console = self._FakeConsole(ready_after=99)   # 永不就绪
        ctx = self._ctx("x0", console)
        # 不抛错 → 返回；调用次数 == max_attempts
        PREPARE_ACTIONS["factory_mode_enter"](
            ctx, {"firmware": {"factory": {"interval": 0, "max_attempts": 10}}})
        self.assertEqual(len(console.calls), 10)


if __name__ == "__main__":
    unittest.main()
