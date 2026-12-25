"""AON 双串口模式离线单测（ADR-023）。

覆盖任务单 §3.6：
1. ``load_aon_config``：字段缺失/端口为空/端口相同/baudrate 非法 → ConfigError。
2. ``aon_dual_serial_init``（fake serial）：两端口被打开、ctx.console/ctx.aon_uart2 身份正确、
   零 TX 断言；第二条打开失败时第一条被关闭且抛 ScenarioError。
3. 两日志通道分离：AON 下 uart0→uart0.log、uart2→uart2.log，不产生 serial.log；
   非 AON 写 serial.log 且不产生 uart0/uart2 日志；close_run_logs() 关闭全部通道。
4. 场景契约：aon_dual_serial_init 无 aon_dual_serial_close → ScenarioError；
   aon 场景静态校验通过（等价 --dry-run 核心）。
5. power_switch：AON enabled=false 时即使 system.yaml enabled=true 也不探测；
   enabled=true 时候选排除 uart0/uart2。
6. aon_capture：duration 到点返回 PASS；期间不调用 console 任何发送方法。
"""
import os
import shutil
import tempfile
import threading
import time
import unittest

import ATS.core.logger as logger


def _read(path):
    with open(path, encoding="utf-8") as f:
        return f.read()
import ATS.core.scenario_manager as sm
import ATS.core.serial_console as sc_mod
import ATS.drivers.power_switch as ps_mod
from ATS.core.config import ConfigError, load_aon_config, load_scenario, CONFIG_DIR
from ATS.core.context import Context
from ATS.core.scenario import LoopConfig, Scenario, Task
from ATS.core.scenario_manager import ScenarioError, ScenarioManager
from ATS.core.serial_console import SerialConsole


class _FakeSerialFactory:
    """替换 serial.Serial：记录打开端口、写入字节，可指定失败端口。"""

    def __init__(self, fail_ports=()):
        self.fail_ports = set(fail_ports)
        self.instances = []
        factory = self

        class _FakeSer:
            def __init__(self, port, baud, **kw):
                if port in factory.fail_ports:
                    raise OSError(f"cannot open {port}")
                self.port = port
                self.baud = baud
                self.is_open = True
                self.written = bytearray()
                self.closed = False
                factory.instances.append(self)

            def reset_input_buffer(self):
                pass

            def reset_output_buffer(self):
                pass

            def read(self, n):
                time.sleep(0.02)
                return b""

            def write(self, b):
                self.written.extend(b)
                return len(b)

            def flush(self):
                pass

            def close(self):
                self.is_open = False
                self.closed = True

        self._fake = _FakeSer
        # serial.Serial 调用点：sc_mod.serial.Serial(...)
        self._fake_module = type("_FakeSerialModule", (), {"Serial": _FakeSer})


class _PatchSerialMixin:
    def _patch_serial(self, fail_ports=()):
        self._orig_serial = sc_mod.serial
        self._factory = _FakeSerialFactory(fail_ports=fail_ports)
        sc_mod.serial = self._factory._fake_module

    def _restore_serial(self):
        sc_mod.serial = self._orig_serial

    def _make_aon_dir(self, uart0_port="COM23", uart2_port="COM22",
                      ps_enabled=False, baud0=2000000, baud2=2000000):
        d = tempfile.mkdtemp()
        self._tmp_dirs.append(d)
        with open(os.path.join(d, "aon.yaml"), "w", encoding="utf-8") as f:
            f.write(
                f"uart0:\n  port: \"{uart0_port}\"\n  baudrate: {baud0}\n"
                f"uart2:\n  port: \"{uart2_port}\"\n  baudrate: {baud2}\n"
                f"power_switch:\n  enabled: {str(ps_enabled).lower()}\n"
            )
        return d


class AonConfigTest(_PatchSerialMixin, unittest.TestCase):
    """1. load_aon_config 校验。"""

    def setUp(self):
        self._tmp_dirs = []
        self._orig_cwd = os.getcwd()

    def tearDown(self):
        for d in self._tmp_dirs:
            shutil.rmtree(d, ignore_errors=True)

    def _write(self, text):
        d = tempfile.mkdtemp()
        self._tmp_dirs.append(d)
        with open(os.path.join(d, "aon.yaml"), "w", encoding="utf-8") as f:
            f.write(text)
        return d

    def test_valid_config_passes(self):
        cfg = load_aon_config(CONFIG_DIR)
        self.assertEqual(cfg["uart0"]["baudrate"], 2000000)
        self.assertEqual(cfg["uart2"]["baudrate"], 2000000)
        self.assertFalse(cfg["power_switch"]["enabled"])

    def test_missing_section_raises(self):
        d = self._write("uart0:\n  port: \"COM23\"\n  baudrate: 2000000\n")
        with self.assertRaises(ConfigError):
            load_aon_config(d)

    def test_empty_port_raises(self):
        d = self._write(
            "uart0:\n  port: \"\"\n  baudrate: 2000000\n"
            "uart2:\n  port: \"COM22\"\n  baudrate: 2000000\n"
        )
        with self.assertRaises(ConfigError):
            load_aon_config(d)

    def test_auto_port_rejected(self):
        d = self._write(
            "uart0:\n  port: \"auto\"\n  baudrate: 2000000\n"
            "uart2:\n  port: \"COM22\"\n  baudrate: 2000000\n"
        )
        with self.assertRaises(ConfigError):
            load_aon_config(d)

    def test_same_port_raises(self):
        d = self._write(
            "uart0:\n  port: \"COM23\"\n  baudrate: 2000000\n"
            "uart2:\n  port: \"COM23\"\n  baudrate: 2000000\n"
        )
        with self.assertRaises(ConfigError):
            load_aon_config(d)

    def test_bad_baudrate_raises(self):
        d = self._write(
            "uart0:\n  port: \"COM23\"\n  baudrate: \"fast\"\n"
            "uart2:\n  port: \"COM22\"\n  baudrate: 2000000\n"
        )
        with self.assertRaises(ConfigError):
            load_aon_config(d)

    def test_missing_file_raises(self):
        d = tempfile.mkdtemp()
        self._tmp_dirs.append(d)
        with self.assertRaises(ConfigError):
            load_aon_config(d)


class AonDualSerialInitTest(_PatchSerialMixin, unittest.TestCase):
    """2. aon_dual_serial_init 双串口初始化 + 零 TX。"""

    def setUp(self):
        self._tmp_dirs = []
        self._orig_serial = sc_mod.serial

    def tearDown(self):
        logger.close()
        logger._LOG_DIR = None   # 避免污染后续用例（portal_upload 用此变量）
        self._restore_serial()
        for d in self._tmp_dirs:
            shutil.rmtree(d, ignore_errors=True)

    def test_open_both_and_zero_tx(self):
        d = self._make_aon_dir("COM23", "COM22")
        ctx = Context()
        ctx.config_dir = d
        self._patch_serial()
        sm.PREPARE_ACTIONS["aon_dual_serial_init"](ctx, {"serial": {"timeout": 0.1}})
        try:
            self.assertIsNotNone(ctx.console)
            self.assertIsNotNone(ctx.aon_uart2)
            self.assertIsNot(ctx.console, ctx.aon_uart2)
            self.assertEqual(ctx.console.port, "COM23")
            self.assertEqual(ctx.aon_uart2.port, "COM22")
            self.assertEqual(ctx.console.baudrate, 2000000)
            self.assertEqual(ctx.aon_uart2.baudrate, 2000000)
            self.assertFalse(ctx.aon_power_switch_enabled)
            time.sleep(0.15)   # 让读线程跑几轮
            total_written = sum(len(s.written) for s in self._factory.instances)
            self.assertEqual(total_written, 0, "AON init 不得向串口写任何字节（零 TX）")
        finally:
            sm.CLEANUP_ACTIONS["aon_dual_serial_close"](ctx, {})

    def test_second_open_failure_closes_first(self):
        d = self._make_aon_dir("COM23", "COM22")
        ctx = Context()
        ctx.config_dir = d
        self._patch_serial(fail_ports=("COM22",))
        try:
            with self.assertRaises(ScenarioError):
                sm.PREPARE_ACTIONS["aon_dual_serial_init"](ctx, {"serial": {"timeout": 0.1}})
            self.assertEqual(len(self._factory.instances), 1)
            self.assertTrue(self._factory.instances[0].closed, "第一条串口应被关闭")
            self.assertIsNone(ctx.console)
        finally:
            self._restore_serial()


class AonLogChannelTest(unittest.TestCase):
    """3. 日志通道分离。"""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        logger.init_logger(self.tmp)

    def tearDown(self):
        logger.close()
        logger._LOG_DIR = None   # 避免污染后续用例（portal_upload 用此变量）
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_aon_channels_separate_files(self):
        logger.log_serial("RX<", "uart0 line", channel="uart0")
        logger.log_serial("RX<", "uart2 line", channel="uart2")
        d = logger.log_dir()
        p0 = os.path.join(d, "uart0.log")
        p2 = os.path.join(d, "uart2.log")
        self.assertTrue(os.path.isfile(p0))
        self.assertTrue(os.path.isfile(p2))
        self.assertIn("uart0 line", _read(p0))
        self.assertIn("uart2 line", _read(p2))
        self.assertNotIn("uart2 line", _read(p0))
        # serial.log 由 init_logger 创建但内容为空（AON 不写 serial）
        self.assertEqual(_read(os.path.join(d, "serial.log")), "")

    def test_non_aon_writes_serial_only_and_no_aon_logs(self):
        logger.log_serial("RX<", "normal line")
        logger.log_serial_raw("TX>", b"hello")
        d = logger.log_dir()
        self.assertIn("normal line", _read(os.path.join(d, "serial.log")))
        self.assertFalse(os.path.isfile(os.path.join(d, "uart0.log")))
        self.assertFalse(os.path.isfile(os.path.join(d, "uart2.log")))

    def test_close_run_logs_closes_all_channels(self):
        logger.log_serial("RX<", "x", channel="uart0")
        logger.log_serial("RX<", "y", channel="uart2")
        self.assertEqual(len(logger._CHANNEL_FPS), 3)   # serial + uart0 + uart2
        logger.close_run_logs()
        self.assertEqual(len(logger._CHANNEL_FPS), 0)
        # close 之后写通道静默忽略（不重建文件）
        logger.log_serial("RX<", "after close", channel="uart0")
        self.assertEqual(len(logger._CHANNEL_FPS), 0)


class AonContractTest(unittest.TestCase):
    """4. 场景契约 + 场景静态校验。"""

    def _mgr(self):
        return ScenarioManager(CONFIG_DIR)

    def test_aon_scenario_validates(self):
        mgr = self._mgr()
        scenario = mgr.load("aon")
        mgr.validate_scenario(scenario, None)
        mods = [t.module for t in scenario.tasks]
        self.assertEqual(mods, ["aon_capture"])
        self.assertIn("aon_dual_serial_init", scenario.prepare)
        self.assertIn("aon_dual_serial_close", scenario.cleanup)
        self.assertIn("power_switch_init", scenario.prepare)
        self.assertIn("power_switch_close", scenario.cleanup)

    def test_missing_dual_close_raises(self):
        mgr = self._mgr()
        sc = Scenario(
            name="aon", prepare=["aon_dual_serial_init"],
            tasks=[Task(module="aon_capture")],
            cleanup=[], loop=LoopConfig(),
        )
        with self.assertRaises(ScenarioError):
            mgr.validate_scenario(sc, None)

    def test_aon_capture_module_registered(self):
        import importlib
        importlib.import_module("ATS.modules")
        from ATS.modules.base import get_module_cls
        cls = get_module_cls("aon_capture")
        self.assertIsNotNone(cls)
        self.assertEqual(cls.duration_key, "capture_duration")


class AonPowerSwitchTest(unittest.TestCase):
    """5. power_switch：AON 开关覆盖。"""

    def setUp(self):
        self._orig_accessible = ps_mod._accessible_ports
        self._orig_detect = ps_mod.detect_power_switch
        self._calls = []

    def tearDown(self):
        ps_mod._accessible_ports = self._orig_accessible
        ps_mod.detect_power_switch = self._orig_detect

    def test_aon_disabled_skips_detect_even_system_true(self):
        ps_mod._accessible_ports = lambda: ["COM1", "COM2"]
        ps_mod.detect_power_switch = lambda **kw: self._calls.append(kw) or None
        ctx = Context()
        ctx.recovery = {}
        ctx.aon_power_switch_enabled = False
        ctx.console = type("C", (), {"port": "COM23"})()
        ctx.aon_uart2_port = "COM22"
        sm._action_power_switch_init(
            ctx, {"power_switch": {"enabled": True, "port": "auto"},
                  "serial": {"port": "auto"}})
        self.assertEqual(self._calls, [], "AON enabled=false 时不得探测")
        self.assertIsNone(ctx.power_switch)

    def test_aon_enabled_excludes_both_uart_ports(self):
        ps_mod._accessible_ports = lambda: ["COM23", "COM22", "COM1"]
        def fake_detect(candidate_ports=None, **kw):
            self._calls.append(list(candidate_ports))
            return None
        ps_mod.detect_power_switch = fake_detect
        ctx = Context()
        ctx.recovery = {}
        ctx.aon_power_switch_enabled = True
        ctx.console = type("C", (), {"port": "COM23"})()
        ctx.aon_uart2_port = "COM22"
        sm._action_power_switch_init(
            ctx, {"power_switch": {"enabled": True, "port": "auto"},
                  "serial": {"port": "auto"}})
        self.assertEqual(self._calls, [["COM1"]])


class _RecordingConsole:
    """记录所有发送/执行调用（验证 aon_capture 期间零调用）。"""

    def __init__(self):
        self.calls = []

    def __getattr__(self, name):
        def rec(*a, **kw):
            self.calls.append(name)
            return None
        return rec


class AonCaptureModuleTest(unittest.TestCase):
    """6. aon_capture：到点 PASS，期间不调用 console 发送。"""

    def test_returns_pass_after_duration_no_console_calls(self):
        import ATS.modules.aon_capture as mod
        cls = mod.AonCaptureModule
        m = cls({"capture_duration": 60})
        console = _RecordingConsole()
        t0 = time.monotonic()
        r = m.run(Context(), console, params={"capture_duration": 0.2})
        elapsed = time.monotonic() - t0
        self.assertEqual(r.status, "PASS")
        self.assertIn("0.2", r.message)
        self.assertGreaterEqual(elapsed, 0.18)
        self.assertLess(elapsed, 2.0)
        self.assertEqual(console.calls, [], "aon_capture 不得调用 console 任何方法")

    def test_default_config_used_when_no_override(self):
        import ATS.modules.aon_capture as mod
        m = mod.AonCaptureModule({"capture_duration": 0.05})
        r = m.run(Context(), _RecordingConsole(), params=None)
        self.assertEqual(r.status, "PASS")
        self.assertIn("0.05", r.message)

    def test_liveness_absent_falls_back_to_keepalive(self):
        """liveness 缺省 → 退化为 ADR-023 纯保活到点 PASS。"""
        import ATS.modules.aon_capture as mod
        m = mod.AonCaptureModule({"capture_duration": 0.1})
        r = m.run(Context(), _RecordingConsole(), params={"capture_duration": 0.1})
        self.assertEqual(r.status, "PASS")
        self.assertEqual(m._subs, [])


class _LivenessConsole:
    """最小 console：支持 add_listener/remove_listener + feed，并记录发送调用。"""

    def __init__(self):
        self.listeners = []
        self.send_calls = []

    def add_listener(self, cb):
        self.listeners.append(cb)

    def remove_listener(self, cb):
        if cb in self.listeners:
            self.listeners.remove(cb)

    def feed(self, text):
        for cb in list(self.listeners):
            cb(text)

    def __getattr__(self, name):
        # 任何发送/执行方法调用都记录（验证零 TX）
        def rec(*a, **kw):
            self.send_calls.append(name)
            return None
        return rec


P0 = "Capture completed successfully."
P2 = "AON send cmd: ch2=0xa5c00401 (cmd=4 param=1)"


class AonLivenessTest(unittest.TestCase):
    """ADR-024 存活判据：命中 / 超时 / 起始静默 / 跨 chunk / 配置化 / 字面括号 / 零 TX / 移除 listener。"""

    def _run(self, console, uart2, liveness, capture_duration, feed=None):
        import ATS.modules.aon_capture as mod
        ctx = Context()
        ctx.console = console
        ctx.aon_uart2 = uart2
        cfg = {"capture_duration": capture_duration, "liveness": liveness}
        m = mod.AonCaptureModule(cfg)
        if feed is not None:
            t = threading.Thread(target=feed, daemon=True)
            t.start()
        r = m.run(ctx, console, params={"capture_duration": capture_duration})
        return m, r

    def test_hit_both_channels_pass_with_counts(self):
        c0, c2 = _LivenessConsole(), _LivenessConsole()
        def feed():
            for _ in range(5):
                time.sleep(0.08)
                c0.feed("... Capture completed successfully. ...")
                c2.feed("... AON send cmd: ch2=0xa5c00401 (cmd=4 param=1) ...")
        m, r = self._run(c0, c2, {
            "startup_grace_s": 0, "timeout_s": 0.5,
            "uart0_pattern": P0, "uart2_pattern": P2,
        }, 0.7, feed=feed)
        self.assertEqual(r.status, "PASS")
        self.assertIn("uart0 命中", r.detail or "")
        self.assertIn("uart2 命中", r.detail or "")
        self.assertEqual(m._subs, [])
        self.assertEqual(c0.listeners, [])
        self.assertEqual(c2.listeners, [])

    def test_timeout_on_missing_channel_fails_fast(self):
        c0, c2 = _LivenessConsole(), _LivenessConsole()
        def feed():
            for _ in range(10):
                time.sleep(0.08)
                c0.feed(P0 + "\n")   # 只喂 uart0，uart2 不喂
        t0 = time.monotonic()
        m, r = self._run(c0, c2, {
            "startup_grace_s": 0, "timeout_s": 0.3,
            "uart0_pattern": P0, "uart2_pattern": P2,
        }, 5.0, feed=feed)
        elapsed = time.monotonic() - t0
        self.assertEqual(r.status, "FAIL")
        self.assertIn("uart2", r.message)
        self.assertIn(P2[:20], r.message)
        self.assertLess(elapsed, 1.5, "首次超时应提前结束模块，不等 capture_duration")
        self.assertEqual(m._subs, [])

    def test_startup_grace_prevents_early_failure(self):
        c0, c2 = _LivenessConsole(), _LivenessConsole()
        def feed():
            time.sleep(0.5)
            c0.feed(P0 + "\n")
            c2.feed(P2 + "\n")
        m, r = self._run(c0, c2, {
            "startup_grace_s": 0.8, "timeout_s": 0.3,
            "uart0_pattern": P0, "uart2_pattern": P2,
        }, 0.7, feed=feed)
        # 0.5s 已开始命中、grace 0.8s 内不判超时，到 0.7s 结束 → PASS
        self.assertEqual(r.status, "PASS")

    def test_cross_chunk_split_pattern_still_matches(self):
        c0, c2 = _LivenessConsole(), _LivenessConsole()
        def feed():
            for _ in range(3):
                time.sleep(0.1)
                # uart0 拆两半：succ + essfully.
                c0.feed("Capture completed succ")
                c0.feed("essfully. tail")
                # uart2 拆三段
                c2.feed("AON send cmd: ch2=0xa5c00401 ")
                c2.feed("(cmd=4 ")
                c2.feed("param=1) end")
        m, r = self._run(c0, c2, {
            "startup_grace_s": 0, "timeout_s": 0.5,
            "uart0_pattern": P0, "uart2_pattern": P2,
        }, 0.6, feed=feed)
        self.assertEqual(r.status, "PASS")
        self.assertIn("uart0 命中 3 次", r.detail)

    def test_patterns_configurable_not_hardcoded(self):
        c0, c2 = _LivenessConsole(), _LivenessConsole()
        def feed():
            for _ in range(3):
                time.sleep(0.1)
                c0.feed("NEW_U0_MARK\n")
                c2.feed("NEW_U2_MARK\n")
        m, r = self._run(c0, c2, {
            "startup_grace_s": 0, "timeout_s": 0.5,
            "uart0_pattern": "NEW_U0_MARK", "uart2_pattern": "NEW_U2_MARK",
        }, 0.6, feed=feed)
        self.assertEqual(r.status, "PASS")

    def test_old_default_patterns_not_used_when_overridden(self):
        c0, c2 = _LivenessConsole(), _LivenessConsole()
        def feed():
            for _ in range(3):
                time.sleep(0.08)
                c0.feed("NEW_U0_MARK\n")
                c2.feed(P2 + "\n")   # 仅旧 uart2 判据
        m, r = self._run(c0, c2, {
            "startup_grace_s": 0, "timeout_s": 0.3,
            "uart0_pattern": "NEW_U0_MARK", "uart2_pattern": "NEW_U2_MARK",
        }, 1.0, feed=feed)
        self.assertEqual(r.status, "FAIL")
        self.assertIn("uart2", r.message)

    def test_uart2_braces_match_literally(self):
        c0, c2 = _LivenessConsole(), _LivenessConsole()
        def feed():
            for _ in range(3):
                time.sleep(0.1)
                c0.feed(P0 + "\n")
                c2.feed("AON send cmd: ch2=0xa5c00401 cmd=4 param=1\n")   # 无括号 → 不命中
        m, r = self._run(c0, c2, {
            "startup_grace_s": 0, "timeout_s": 0.3,
            "uart0_pattern": P0, "uart2_pattern": P2,
        }, 1.0, feed=feed)
        self.assertEqual(r.status, "FAIL")
        self.assertIn("uart2", r.message)

    def test_zero_tx_and_listeners_removed(self):
        c0, c2 = _LivenessConsole(), _LivenessConsole()
        def feed():
            for _ in range(3):
                time.sleep(0.08)
                c0.feed(P0 + "\n")
                c2.feed(P2 + "\n")
        m, r = self._run(c0, c2, {
            "startup_grace_s": 0, "timeout_s": 0.5,
            "uart0_pattern": P0, "uart2_pattern": P2,
        }, 0.4, feed=feed)
        self.assertEqual(r.status, "PASS")
        self.assertEqual(c0.send_calls, [], "aon_capture 不得调用 console 发送方法")
        self.assertEqual(c2.send_calls, [])
        self.assertEqual(c0.listeners, [], "teardown 后 listener 应移除")
        self.assertEqual(c2.listeners, [])

    def test_missing_uart2_degrades_warn_not_crash(self):
        c0 = _LivenessConsole()
        def feed():
            for _ in range(3):
                time.sleep(0.08)
                c0.feed(P0 + "\n")
        ctx = Context()
        ctx.console = c0
        ctx.aon_uart2 = None
        import ATS.modules.aon_capture as mod
        m = mod.AonCaptureModule({"capture_duration": 0.3, "liveness": {
            "startup_grace_s": 0, "timeout_s": 0.5,
            "uart0_pattern": P0, "uart2_pattern": P2,
        }})
        t = threading.Thread(target=feed, daemon=True)
        t.start()
        r = m.run(ctx, c0, params={"capture_duration": 0.3})
        self.assertEqual(r.status, "PASS")
        self.assertIn("uart2(无console)", r.detail or "")

    def test_invalid_liveness_numbers_return_error(self):
        c0, c2 = _LivenessConsole(), _LivenessConsole()
        m, r = self._run(c0, c2, {
            "startup_grace_s": 0, "timeout_s": -1,
            "uart0_pattern": P0, "uart2_pattern": P2,
        }, 0.2)
        self.assertEqual(r.status, "ERROR")


class _MemtraceConsole(_LivenessConsole):
    """记录 send_raw 的时间戳与内容；可模拟抛异常 / 落盘 uart0.log。"""

    def __init__(self, raise_on_send=False, log_to_channel=None):
        super().__init__()
        self.sends = []           # [(monotonic, data)]
        self._raise = raise_on_send
        self._log_channel = log_to_channel

    def send_raw(self, data):
        self.sends.append((time.monotonic(), data))
        if self._log_channel:
            logger.log_serial_raw("TX>", data if isinstance(data, bytes) else data.encode(),
                                  channel=self._log_channel)
        if self._raise:
            raise RuntimeError("serial write failed")


class AonMemtraceTest(unittest.TestCase):
    """ADR-025 uart0 定时上行 memtrace 配置化测试。"""

    def _run(self, uart0, uart2, cfg, feed=None):
        import ATS.modules.aon_capture as mod
        ctx = Context()
        ctx.console = uart0
        ctx.aon_uart2 = uart2
        m = mod.AonCaptureModule(cfg)
        if feed is not None:
            threading.Thread(target=feed, daemon=True).start()
        r = m.run(ctx, uart0, params={"capture_duration": cfg.get("capture_duration", 0.6)})
        return m, r

    def test_1_timed_send_count_and_content(self):
        c0, c2 = _MemtraceConsole(), _MemtraceConsole()
        cfg = {"capture_duration": 0.7, "memtrace": {
            "enabled": True, "interval_s": 0.2, "command": "memtrace", "first_delay_s": 0}}
        m, r = self._run(c0, c2, cfg)
        self.assertEqual(r.status, "PASS")
        self.assertGreaterEqual(len(c0.sends), 2)
        for _t, data in c0.sends:
            self.assertEqual(data, "memtrace\n")
        self.assertIn(f"memtrace 发送 {len(c0.sends)} 次", r.detail or "")

    def test_2_first_delay_defers_first_send(self):
        c0, c2 = _MemtraceConsole(), _MemtraceConsole()
        t0 = time.monotonic()
        cfg = {"capture_duration": 0.7, "memtrace": {
            "enabled": True, "interval_s": 0.2, "command": "memtrace", "first_delay_s": 0.3}}
        m, r = self._run(c0, c2, cfg)
        self.assertGreaterEqual(len(c0.sends), 1)
        self.assertGreaterEqual(c0.sends[0][0] - t0, 0.25, "首次发送应延时 ~0.3s")

    def test_3_disabled_or_absent_sends_nothing(self):
        for mt in ({"enabled": False, "interval_s": 0.2, "command": "memtrace"},
                   None):
            c0, c2 = _MemtraceConsole(), _MemtraceConsole()
            cfg = {"capture_duration": 0.3}
            if mt is not None:
                cfg["memtrace"] = mt
            m, r = self._run(c0, c2, cfg)
            self.assertEqual(r.status, "PASS")
            self.assertEqual(c0.sends, [], f"memtrace={mt} 不应发送")
            self.assertEqual(c2.sends, [])

    def test_4_only_uart0_sends_uart2_zero_tx(self):
        c0, c2 = _MemtraceConsole(), _MemtraceConsole()
        cfg = {"capture_duration": 0.5, "memtrace": {
            "enabled": True, "interval_s": 0.2, "command": "memtrace", "first_delay_s": 0}}
        m, r = self._run(c0, c2, cfg)
        self.assertGreaterEqual(len(c0.sends), 1)
        self.assertEqual(c2.sends, [], "uart2 必须零 TX")
        self.assertNotIn("send_raw", c2.send_calls)

    def test_5_command_configurable(self):
        c0, c2 = _MemtraceConsole(), _MemtraceConsole()
        cfg = {"capture_duration": 0.4, "memtrace": {
            "enabled": True, "interval_s": 0.2, "command": "memtrace_v2", "first_delay_s": 0}}
        m, r = self._run(c0, c2, cfg)
        self.assertGreaterEqual(len(c0.sends), 1)
        for _t, data in c0.sends:
            self.assertEqual(data, "memtrace_v2\n")

    def test_6_invalid_config_returns_error(self):
        for bad in ({"enabled": True, "interval_s": 0, "command": "memtrace"},
                    {"enabled": True, "interval_s": 0.2, "command": ""},
                    {"enabled": True, "interval_s": -1, "command": "memtrace"},
                    {"enabled": True, "interval_s": "fast", "command": "memtrace"}):
            c0, c2 = _MemtraceConsole(), _MemtraceConsole()
            m, r = self._run(c0, c2, {"capture_duration": 0.2, "memtrace": bad})
            self.assertEqual(r.status, "ERROR", f"非法配置应 ERROR: {bad}")

    def test_7_send_exception_only_warns_not_fail(self):
        c0, c2 = _MemtraceConsole(raise_on_send=True), _MemtraceConsole()
        def feed():
            for _ in range(6):
                time.sleep(0.08)
                c0.feed(P0 + "\n")
                c2.feed(P2 + "\n")
        cfg = {"capture_duration": 0.6,
               "liveness": {"startup_grace_s": 0, "timeout_s": 0.5,
                            "uart0_pattern": P0, "uart2_pattern": P2},
               "memtrace": {"enabled": True, "interval_s": 0.2,
                            "command": "memtrace", "first_delay_s": 0}}
        m, r = self._run(c0, c2, cfg, feed=feed)
        self.assertEqual(r.status, "PASS", "发送异常不得直接 FAIL（判据仍是 liveness）")
        self.assertGreaterEqual(len(c0.sends), 1)

    def test_8_coexist_with_liveness_detail_and_uart0_log(self):
        tmp = tempfile.mkdtemp()
        logger.init_logger(tmp)
        try:
            c0, c2 = _MemtraceConsole(log_to_channel="uart0"), _MemtraceConsole(
                log_to_channel="uart2")
            def feed():
                for _ in range(6):
                    time.sleep(0.08)
                    c0.feed(P0 + "\n")
                    c2.feed(P2 + "\n")
            cfg = {"capture_duration": 0.6,
                   "liveness": {"startup_grace_s": 0, "timeout_s": 0.5,
                                "uart0_pattern": P0, "uart2_pattern": P2},
                   "memtrace": {"enabled": True, "interval_s": 0.2,
                                "command": "memtrace", "first_delay_s": 0}}
            m, r = self._run(c0, c2, cfg, feed=feed)
            self.assertEqual(r.status, "PASS")
            detail = r.detail or ""
            self.assertIn("uart0 命中", detail)
            self.assertIn("memtrace 发送", detail)
            log_dir = logger.log_dir()
            logger.log_serial_raw("RX<", b"uart2 rx line\n", channel="uart2")
            u0 = _read(os.path.join(log_dir, "uart0.log"))
            u2 = _read(os.path.join(log_dir, "uart2.log"))
            self.assertIn("TX> memtrace", u0)
            self.assertNotIn("TX> memtrace", u2)
        finally:
            logger.close()
            logger._LOG_DIR = None
            shutil.rmtree(tmp, ignore_errors=True)

    def test_9_no_memtrace_no_liveness_zero_tx_path(self):
        c0, c2 = _MemtraceConsole(), _MemtraceConsole()
        m, r = self._run(c0, c2, {"capture_duration": 0.2})
        self.assertEqual(r.status, "PASS")
        self.assertEqual(c0.sends, [])
        self.assertEqual(c2.sends, [])

    def test_10_uart2_log_has_no_tx(self):
        tmp = tempfile.mkdtemp()
        logger.init_logger(tmp)
        try:
            c0, c2 = _MemtraceConsole(log_to_channel="uart0"), _MemtraceConsole(
                log_to_channel="uart2")
            def feed():
                for _ in range(4):
                    time.sleep(0.08)
                    c0.feed(P0 + "\n")
                    c2.feed(P2 + "\n")
            cfg = {"capture_duration": 0.5,
                   "liveness": {"startup_grace_s": 0, "timeout_s": 0.4,
                                "uart0_pattern": P0, "uart2_pattern": P2},
                   "memtrace": {"enabled": True, "interval_s": 0.2,
                                "command": "memtrace", "first_delay_s": 0}}
            m, r = self._run(c0, c2, cfg, feed=feed)
            self.assertIn("memtrace 发送", r.detail or "")
            logger.log_serial_raw("RX<", b"uart2 rx line\n", channel="uart2")
            u2 = _read(os.path.join(logger.log_dir(), "uart2.log"))
            self.assertNotIn("TX>", u2)
            self.assertIn("uart2 rx line", u2)
        finally:
            logger.close()
            logger._LOG_DIR = None
            shutil.rmtree(tmp, ignore_errors=True)


class AonEndToEndNamingTest(_PatchSerialMixin, unittest.TestCase):
    """集成小检：AON prepare+tasks+cleanup 走通且日志为 uart0.log/uart2.log。"""

    def setUp(self):
        self._tmp_dirs = []
        self._log_root = tempfile.mkdtemp()
        self._tmp_dirs.append(self._log_root)
        logger.init_logger(self._log_root)

    def tearDown(self):
        logger.close()
        logger._LOG_DIR = None   # 避免污染后续用例（portal_upload 用此变量）
        self._restore_serial()
        for d in self._tmp_dirs:
            shutil.rmtree(d, ignore_errors=True)

    def test_sequential_actions_and_logs(self):
        d = self._make_aon_dir("COM23", "COM22")
        self._patch_serial()
        ctx = Context()
        ctx.config_dir = d
        sm.PREPARE_ACTIONS["aon_dual_serial_init"](ctx, {"serial": {"timeout": 0.1}})
        # 手动喂 RX 到两个串口（模拟读线程收数据）
        logger.log_serial_raw("RX<", b"evb uart0 hello\n", channel=ctx.console._log_channel)
        logger.log_serial_raw("RX<", b"evb uart2 hello\n", channel=ctx.aon_uart2._log_channel)
        sm.CLEANUP_ACTIONS["aon_dual_serial_close"](ctx, {})

        log_dir = logger.log_dir()
        self.assertIn("uart0 hello", _read(os.path.join(log_dir, "uart0.log")))
        self.assertIn("uart2 hello", _read(os.path.join(log_dir, "uart2.log")))
        self.assertEqual(_read(os.path.join(log_dir, "serial.log")), "")


if __name__ == "__main__":
    unittest.main()
