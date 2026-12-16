"""x0 固件 exec_sync 哨兵方案 A（ADR-021）离线单测。

覆盖任务单 §6 离线验收：
1. **default profile 回归**：``exec_sync`` 仍发 ``cmd\\necho "<token>"``（逐字不变）。
2. **x0 profile**：``exec_sync`` **不发** echo；等固件回显行哨兵（``[VX_CMD]`` /
   ``[VX_UTEST]`` / ``[X0D]``），按命令前缀自动选族。
3. 哨兵选择（按命令前缀）：cam / utest / mode / op 兜底。
4. ``health_check`` 双 profile：default 发 echo；x0 发只读 op（不发 reboot/echo）。
5. ``x0_cam.yaml`` 可加载 + 静态校验 + 任务模块可解析（等价 dry-run 核心）。
6. 业务层零内联固件回显正则（哨兵收敛通信层，ADR-011）。

不依赖真实串口：用 ``SerialConsole.__new__`` 构造 + 注入假 ``_ser`` 喂模拟 RX。
"""
import os
import re
import threading
import unittest
from collections import deque

from ATS.core.serial_console import SerialConsole
from ATS.core.result import Response
from ATS.drivers import x0_envelope as xe
from ATS.drivers.utest import _common as utest_commands


class _SimSer:
    """假串口：记录 TX 字节；每次 flush 时把预先准备的 RX 喂回 buffer（仅一次）。

    这样 ``_write_safe`` 发命令后，``_wait_regex``/``_wait_pattern`` 立即能在增量缓冲里
    看到模拟的固件回显行/业务串（无需启动真实读线程）。
    """

    def __init__(self, rx=None):
        self.chunks = []
        self.rx = rx
        self._fed = False
        self.feed = None   # 回调：把 RX 追加进 console 缓冲并 notify

    def write(self, b):
        self.chunks.append(bytes(b))

    def flush(self):
        if self.rx is not None and not self._fed:
            self._fed = True
            self.feed(self.rx)

    @property
    def tx(self):
        return b"".join(self.chunks).decode("utf-8", "replace")


def _make_console(profile, rx=None):
    import ATS.core.serial_console as sc

    c = SerialConsole.__new__(SerialConsole)
    c.port = "/dev/null"
    c.baudrate = 2000000
    c.timeout = 2.0
    c.ready_timeout = 60
    c.sentinel_timeout = 5.0
    c.firmware_profile = profile
    c._lock = threading.Lock()
    c._buffer = deque(maxlen=65536)
    c._buffer_seq = 0
    c._buffer_lock = threading.Lock()
    c._cond = threading.Condition(c._buffer_lock)
    ser = _SimSer(rx)
    c._ser = ser

    def _feed(text):
        with c._cond:
            c._buffer_seq += 1
            c._buffer.append((c._buffer_seq, text))
            c._cond.notify_all()

    ser.feed = _feed

    # 抑制落盘 serial.log（单测不应产生日志文件）
    c._orig_log_serial = sc.logger.log_serial
    sc.logger.log_serial = lambda *a, **k: None
    return c


def _restore():
    import ATS.core.serial_console as sc
    # 恢复原始 logger.log_serial（各用例 finally 调用）
    return sc.logger


class SentinelSelectionTest(unittest.TestCase):
    """按命令前缀自动选固件回显行哨兵（x0_envelope.sentinel_for_command）。"""

    def test_cam_family(self):
        for cmd in ("cam_run photo", "cam_set video 3k", "cam_set photo single 12m"):
            self.assertEqual(xe.sentinel_for_command(cmd),
                             xe.X0_SENTINEL_BY_FAMILY["cam"])

    def test_utest_family(self):
        self.assertEqual(xe.sentinel_for_command("utest_run flash_read"),
                         xe.X0_SENTINEL_BY_FAMILY["utest"])

    def test_mode_family(self):
        self.assertEqual(xe.sentinel_for_command("x0 mode factory"),
                         xe.X0_SENTINEL_BY_FAMILY["mode"])

    def test_op_fallback(self):
        for cmd in ("x0 media vx utest_list", "ifconfig", "cd /"):
            self.assertEqual(xe.sentinel_for_command(cmd),
                             xe.X0_SENTINEL_BY_FAMILY["op"])

    def test_sentinel_regexes_match_real_firmware_lines(self):
        """哨兵正则必须能命中真机回显行原文（test_report §2/§10 摘录）。"""
        self.assertRegex("[VX_CMD] phase=TX rc=OK",
                         xe.X0_SENTINEL_BY_FAMILY["cam"])
        self.assertRegex("[VX_CMD] phase=TX rc=NOT_READY",
                         xe.X0_SENTINEL_BY_FAMILY["cam"])
        self.assertRegex("[VX_UTEST] case=flash_read phase=TX rc=OK",
                         xe.X0_SENTINEL_BY_FAMILY["utest"])
        self.assertRegex("[X0D] type=MODE mode_v=1 current=FACTORY phase=READY",
                         xe.X0_SENTINEL_BY_FAMILY["mode"])
        self.assertRegex("[X0D] type=MEDIA schema=1 request=status",
                         xe.X0_SENTINEL_BY_FAMILY["op"])


class ExecSyncDefaultProfileTest(unittest.TestCase):
    """default（旧固件）：仍发 ``cmd + echo "<token>"``，逐字不变。"""

    def test_default_sends_echo_sentinel(self):
        c = _make_console("default")
        try:
            # timeout=0 → 不等待（不喂 RX），立即返回，只为核对 TX 原文
            c.exec_sync("cam_set video 3k", timeout=0)
        finally:
            _restore().log_serial = c._orig_log_serial
        tx = c._ser.tx
        self.assertIn('\necho "__EVBTEST_END_', tx)
        self.assertTrue(tx.startswith("cam_set video 3k\n"))
        # 旧固件不得加 x0 包络
        self.assertNotIn("x0 media vx", tx)


class ExecSyncX0ProfileTest(unittest.TestCase):
    """x0（新固件）：不发 echo，等固件回显行哨兵。"""

    def test_x0_cam_no_echo_waits_echo_line(self):
        c = _make_console("x0", rx="[VX_CMD] phase=TX rc=OK\nphoto start\n")
        try:
            r = c.exec_sync("cam_run photo", timeout=5.0)
        finally:
            _restore().log_serial = c._orig_log_serial
        tx = c._ser.tx
        self.assertNotIn("echo", tx)                 # 不再发 echo
        self.assertEqual(tx, "x0 media vx cmd cam_run photo\n")   # 已包络
        self.assertTrue(r.success)
        self.assertEqual(r.matched, xe.X0_SENTINEL_BY_FAMILY["cam"])

    def test_x0_utest_with_expect_waits_business(self):
        """有 expect（utest result 行）时等业务完成；固件回显行只作诊断不截断。"""
        rx = ("[VX_UTEST] case=flash_read phase=TX rc=OK\n"
              "[121328] I/utest: [  PASSED  ] [ result   ] testcase (flash_read)\n")
        c = _make_console("x0", rx=rx)
        try:
            r = c.exec_sync("utest_run flash_read",
                            expect=utest_commands.UTEST_RESULT_RE, timeout=5.0)
        finally:
            _restore().log_serial = c._orig_log_serial
        self.assertTrue(r.success)
        # r.clean 保留完整输出（含固件回显行 + result 行），业务侧据此提取 status
        self.assertIn("testcase (flash_read)", r.clean)
        self.assertIn("[VX_UTEST] case=flash_read", r.clean)
        self.assertNotIn("echo", c._ser.tx)

    def test_x0_timeout_fails_when_no_sentinel(self):
        """既无固件回显行也无 expect → 超时判失败（保留 error_on_no_sentinel 语义）。"""
        c = _make_console("x0", rx="[CPU_PROFILE] end_ms=1 idle_ticks=1\n")
        try:
            r = c.exec_sync("cam_set video 3k", timeout=0.2)
        finally:
            _restore().log_serial = c._orig_log_serial
        self.assertFalse(r.success)
        self.assertIsNotNone(r.error)

    def test_x0_explicit_sentinel_override(self):
        c = _make_console("x0", rx="[X0D] type=MODE current=FACTORY phase=READY\n")
        try:
            r = c.exec_sync("x0 mode factory", timeout=5.0,
                            sentinel_re=r"\[X0D\] type=MODE\b")
        finally:
            _restore().log_serial = c._orig_log_serial
        self.assertTrue(r.success)


class HealthCheckProfileTest(unittest.TestCase):
    """health_check 双 profile：default 发 echo；x0 发只读 op（不发 reboot/echo）。"""

    def _capture_cmd(self, profile):
        c = _make_console(profile)
        seen = {}

        def fake_exec_sync(cmd, expect=None, timeout=10.0,
                           error_on_no_sentinel=True, sentinel_re=None):
            seen["cmd"] = cmd
            seen["expect"] = expect
            return Response(success=True, clean="")

        c.exec_sync = fake_exec_sync
        try:
            ok = c.health_check()
        finally:
            _restore().log_serial = c._orig_log_serial
        return ok, seen

    def test_default_healthcheck_uses_echo(self):
        ok, seen = self._capture_cmd("default")
        self.assertTrue(ok)
        self.assertIn("echo", seen["cmd"])
        self.assertIn("EVBTEST_HELLO", seen["cmd"])

    def test_x0_healthcheck_uses_readonly_op(self):
        ok, seen = self._capture_cmd("x0")
        self.assertTrue(ok)
        self.assertEqual(seen["cmd"], xe.X0_HEALTHCHECK_COMMAND)
        self.assertNotIn("echo", seen["cmd"])
        # 禁用 `x0 mode factory`（首次进入触发整板 reboot，不能当自检）
        self.assertNotEqual(seen["cmd"], xe.FACTORY_MODE_COMMAND)
        self.assertEqual(seen["expect"], xe.X0_HEALTHCHECK_EXPECT)


class X0CamScenarioTest(unittest.TestCase):
    """新场景 x0_cam.yaml：加载 + 静态校验 + 模块可解析（等价 dry-run 核心）。"""

    def test_scenario_loads_and_validates(self):
        from ATS.core.config import load_scenario, CONFIG_DIR
        from ATS.core.scenario_manager import ScenarioManager
        raw = load_scenario("x0_cam", CONFIG_DIR)
        sc = raw["scenario"]
        self.assertEqual(sc.get("firmware_profile"), "x0")
        self.assertIn("serial_init", sc["prepare"])
        self.assertIn("factory_mode_enter", sc["prepare"])
        # 本固件无 eMMC/推流 → prepare 不含 preclean（preclean 发 `cd /` + stop rtmp）
        self.assertNotIn("preclean", sc["prepare"])
        # 不测 WiFi/FTP/推流
        self.assertNotIn("wifi_connect", sc["prepare"])
        self.assertNotIn("ftp_ready", sc["prepare"])

        mgr = ScenarioManager(CONFIG_DIR)
        scenario = mgr.load("x0_cam")
        mgr.validate_scenario(scenario)   # 静态校验（无 IO）

        mods = [t.module for t in scenario.tasks]
        self.assertIn("photo", mods)
        self.assertIn("video", mods)
        self.assertIn("utest_flash_read", mods)
        self.assertIn("utest_imu_probe", mods)
        # 全量场景：photo 8（stress 未注释可用集）+ video 16 + utest 10
        self.assertEqual(mods.count("photo"), 8)
        self.assertEqual(mods.count("video"), 16)
        utest_mods = [m for m in mods if m.startswith("utest_")]
        self.assertEqual(len(utest_mods), 10)

    def test_photo_video_no_ftp(self):
        """本固件无 FTP → **所有** photo/video task 均 ftp_download:false。"""
        from ATS.core.config import load_scenario, CONFIG_DIR
        raw = load_scenario("x0_cam", CONFIG_DIR)
        candidates = [t for t in raw["scenario"]["tasks"]
                      if t["module"] in ("photo", "video")]
        self.assertTrue(candidates, "场景应含 photo/video task")
        for t in candidates:
            self.assertFalse(t["override"]["ftp_download"],
                             f"{t['module']} task 应 ftp_download:false")

    def test_all_task_modules_registered(self):
        import importlib
        importlib.import_module("ATS.modules")
        from ATS.modules.base import get_module_cls
        from ATS.core.config import load_scenario, CONFIG_DIR
        raw = load_scenario("x0_cam", CONFIG_DIR)
        for t in raw["scenario"]["tasks"]:
            self.assertIsNotNone(get_module_cls(t["module"]),
                                 f"模块未注册: {t['module']}")

    def test_list_scenarios_includes_x0_cam(self):
        from ATS.core.config import list_scenarios, CONFIG_DIR
        self.assertIn("x0_cam", list_scenarios(CONFIG_DIR))


class BusinessLayerNoInlineSentinelTest(unittest.TestCase):
    """业务层零内联固件回显正则（哨兵收敛通信层，ADR-011 / ADR-021 §5）。"""

    def test_no_inline_firmware_echo_regex_in_business(self):
        root = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                            "ATS", "modules")
        pattern = re.compile(r"\[VX_CMD\]|\[VX_UTEST\]|\[X0D\]|phase=TX")
        offenders = []
        for dirpath, _dirs, files in os.walk(root):
            for fn in files:
                if not fn.endswith(".py"):
                    continue
                path = os.path.join(dirpath, fn)
                with open(path, "r", encoding="utf-8") as f:
                    text = f.read()
                if pattern.search(text):
                    offenders.append(path)
        self.assertEqual(offenders, [], f"业务层不得内联固件回显正则: {offenders}")


if __name__ == "__main__":
    unittest.main()
