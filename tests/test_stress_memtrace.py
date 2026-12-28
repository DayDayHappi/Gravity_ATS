"""stress 按轮数定时发送 memtrace 离线单测（ADR-026）。

覆盖任务单 §4：
1. 解析/校验：``Task.every_n_cycles`` 缺省=1；合法 N 解析为 N；0/-1/"x"/True/float → ScenarioError。
2. 调度语义：Runner 仅在命中轮（cycle % N == 0）调用模块并记结果；缺省每轮都调用。
3. repeat 与 every_n_cycles 正交：命中轮按 repeat 执行。
4. memtrace 模块：单次 ``send_raw("memtrace\\n")``；命令可配置；不调用 exec_sync/exec_async；
   非法 command → ERROR。
5. 不作判据：send_raw 抛异常 / console=None → PASS + 告警文案。
6. stress 接线：tasks 数 26、末尾 memtrace（repeat 1 / every_n_cycles 5）、
   ``--dry-run stress`` exit 0、list_modules 含 memtrace。
"""
import os
import shutil
import tempfile
import unittest
from unittest import mock

import ATS.core.runner as rmod
from ATS.core.config import CONFIG_DIR, load_module_config
from ATS.core.context import Context
from ATS.core.scenario import LoopConfig, Scenario, Task
from ATS.core.scenario_manager import ScenarioError, ScenarioManager
from ATS.modules.base import TestModule, get_module_cls, list_modules, register


def _write(tmp_dir: str, name: str, text: str) -> str:
    with open(os.path.join(tmp_dir, f"{name}.yaml"), "w", encoding="utf-8") as f:
        f.write(text)
    return tmp_dir


class EveryNCyclesParseTest(unittest.TestCase):
    """1. every_n_cycles 解析/校验。"""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _load(self, task_yaml: str):
        os.makedirs(os.path.join(self.tmp, "scenarios"), exist_ok=True)
        with open(os.path.join(self.tmp, "scenarios", "s.yaml"), "w",
                  encoding="utf-8") as f:
            f.write(f"scenario:\n  name: s\n  tasks:\n{task_yaml}")
        return ScenarioManager(self.tmp).load("s")

    def test_default_is_1_when_missing(self):
        sc = self._load("    - module: photo\n")
        self.assertEqual(sc.tasks[0].every_n_cycles, 1)

    def test_default_is_1_for_string_task(self):
        sc = self._load("    - photo\n")
        self.assertEqual(sc.tasks[0].every_n_cycles, 1)

    def test_valid_n_parsed(self):
        for val in (5, 2, "3"):
            sc = self._load(f"    - module: photo\n      every_n_cycles: {val}\n")
            self.assertEqual(sc.tasks[0].every_n_cycles, int(val))

    def test_none_treated_as_1(self):
        sc = self._load("    - module: photo\n      every_n_cycles: null\n")
        self.assertEqual(sc.tasks[0].every_n_cycles, 1)

    def test_invalid_values_raise(self):
        for val in (0, -1, "x", "0", "True", "true", 1.5, '""', "'   '", []):
            with self.subTest(val=val):
                with self.assertRaises(ScenarioError) as cm:
                    self._load(f"    - module: photo\n      every_n_cycles: {val}\n")
                msg = str(cm.exception)
                self.assertIn("every_n_cycles", msg)
                self.assertIn("s", msg)          # 场景名
                self.assertIn("photo", msg)       # 模块名


@register("_mt_sched_even2")
class _Even2Mock(TestModule):
    depends = []
    calls = []

    def run(self, ctx, console, params=None):
        _Even2Mock.calls.append("even2")
        return self._pass("ok")


@register("_mt_sched_every")
class _EveryMock(TestModule):
    depends = []
    calls = []

    def run(self, ctx, console, params=None):
        _EveryMock.calls.append("every")
        return self._pass("ok")


@register("_mt_sched_repeat")
class _RepeatMock(TestModule):
    depends = []
    calls = []

    def run(self, ctx, console, params=None):
        _RepeatMock.calls.append("repeat")
        return self._pass("ok")


class EveryNCyclesRunnerTest(unittest.TestCase):
    """2/3. Runner 按轮次跳过 + repeat 正交。"""

    def setUp(self):
        _Even2Mock.calls = []
        _EveryMock.calls = []
        _RepeatMock.calls = []
        _write_ctx = Context()
        _write_ctx.system_config = {"runner": {}}
        _write_ctx.console = None
        self.ctx = _write_ctx
        self._p1 = mock.patch.object(rmod, "load_module_config",
                                     lambda name, config_dir=None: {})
        self._p1.start()

    def tearDown(self):
        self._p1.stop()

    def _run(self, scenario):
        runner = rmod.TestRunner({"runner": {}}, self.ctx, scenario)
        runner.retry = 1
        return runner

    def test_only_hit_cycles_invoked_and_no_result_on_skip(self):
        sc = Scenario(name="t", tasks=[
            Task(module="_mt_sched_even2", every_n_cycles=2),
        ], loop=LoopConfig(enable=True, count=6))
        runner = self._run(sc)
        runner.run()
        self.assertEqual(_Even2Mock.calls, ["even2"] * 3)
        self.assertEqual([r.cycle for r in runner.results], [2, 4, 6])
        self.assertTrue(all(r.status == "PASS" for r in runner.results))

    def test_default_every_cycle_invoked(self):
        sc = Scenario(name="t", tasks=[Task(module="_mt_sched_every")],
                      loop=LoopConfig(enable=True, count=3))
        runner = self._run(sc)
        runner.run()
        self.assertEqual(len(_EveryMock.calls), 3)
        self.assertEqual([r.cycle for r in runner.results], [1, 2, 3])

    def test_repeat_orthogonal_with_every_n_cycles(self):
        sc = Scenario(name="t", tasks=[
            Task(module="_mt_sched_repeat", repeat=2, every_n_cycles=2),
        ], loop=LoopConfig(enable=True, count=4))
        runner = self._run(sc)
        runner.run()
        self.assertEqual(_RepeatMock.calls, ["repeat"] * 4)   # cycle 2/4 各 2 次
        self.assertEqual([r.cycle for r in runner.results], [2, 2, 4, 4])
        self.assertEqual([r.rep for r in runner.results], [1, 2, 1, 2])


class _FakeMemtraceConsole:
    """只允许 send_raw 的假 console；其它发送/等待方法被调用即失败。"""

    def __init__(self, raise_on_send=False):
        self.sends = []
        self._raise = raise_on_send

    def send_raw(self, data):
        self.sends.append(data)
        if self._raise:
            raise RuntimeError("serial write failed")

    def exec_sync(self, *a, **kw):
        raise AssertionError("memtrace 不得调用 exec_sync")

    def exec_async(self, *a, **kw):
        raise AssertionError("memtrace 不得调用 exec_async")


class MemtraceModuleTest(unittest.TestCase):
    """4/5. memtrace 模块行为。"""

    def _get_cls(self):
        import ATS.modules  # noqa: F401  触发注册
        cls = get_module_cls("memtrace")
        self.assertIsNotNone(cls)
        return cls

    def test_send_raw_once_with_default_command(self):
        cls = self._get_cls()
        con = _FakeMemtraceConsole()
        cfg = load_module_config("memtrace", CONFIG_DIR)
        m = cls(cfg)
        r = m.run(Context(), con)
        self.assertEqual(r.status, "PASS")
        self.assertEqual(con.sends, ["memtrace\n"])
        self.assertIn("memtrace", r.message)

    def test_override_command_changes_sent_content(self):
        cls = self._get_cls()
        con = _FakeMemtraceConsole()
        m = cls(load_module_config("memtrace", CONFIG_DIR))
        r = m.run(Context(), con, params={"command": "memtrace_v2"})
        self.assertEqual(r.status, "PASS")
        self.assertEqual(con.sends, ["memtrace_v2\n"])

    def test_yaml_command_configurable(self):
        cls = self._get_cls()
        tmp = tempfile.mkdtemp()
        try:
            os.makedirs(os.path.join(tmp, "modules"))
            with open(os.path.join(tmp, "modules", "memtrace.yaml"),
                      "w", encoding="utf-8") as f:
                f.write('command: "memtrace_yaml"\n')
            cfg = load_module_config("memtrace", tmp)
            self.assertEqual(cfg.get("command"), "memtrace_yaml")
            con = _FakeMemtraceConsole()
            m = cls(cfg)
            m.run(Context(), con)
            self.assertEqual(con.sends, ["memtrace_yaml\n"])
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_missing_command_key_falls_back_to_default_constant(self):
        cls = self._get_cls()
        con = _FakeMemtraceConsole()
        m = cls({})
        m.run(Context(), con)
        self.assertEqual(con.sends, ["memtrace\n"])

    def test_invalid_command_returns_error(self):
        cls = self._get_cls()
        for bad in ("", "   ", None, 123, ["memtrace"]):
            with self.subTest(bad=bad):
                con = _FakeMemtraceConsole()
                m = cls({"command": bad})
                r = m.run(Context(), con)
                self.assertEqual(r.status, "ERROR")
                self.assertEqual(con.sends, [])

    def test_send_exception_only_warns_and_returns_pass(self):
        cls = self._get_cls()
        con = _FakeMemtraceConsole(raise_on_send=True)
        m = cls({"command": "memtrace"})
        r = m.run(Context(), con)
        self.assertEqual(r.status, "PASS")
        self.assertEqual(con.sends, ["memtrace\n"])
        self.assertIn("告警", r.message)

    def test_no_console_returns_pass_with_warning(self):
        cls = self._get_cls()
        m = cls({"command": "memtrace"})
        r = m.run(Context(), None)
        self.assertEqual(r.status, "PASS")
        self.assertIn("无 console", r.message)

    def test_no_loop_in_module_source(self):
        import ast
        import ATS.modules.memtrace as mm
        tree = ast.parse(open(mm.__file__, encoding="utf-8").read())
        loops = [n for n in ast.walk(tree)
                 if isinstance(n, (ast.For, ast.AsyncFor, ast.While))]
        self.assertEqual(loops, [], "memtrace 模块内不得有循环（ADR-007）")
        calls = [n.func.attr for n in ast.walk(tree)
                 if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)]
        self.assertNotIn("exec_sync", calls)
        self.assertNotIn("exec_async", calls)

    def test_module_registered_in_list_modules(self):
        import ATS.modules  # noqa: F401
        self.assertIn("memtrace", [n for n, _ in list_modules()])


class StressWiringTest(unittest.TestCase):
    """6. stress.yaml 接线 + dry-run 等价判定。"""

    def _stress(self):
        import ATS.modules  # noqa: F401
        mgr = ScenarioManager(CONFIG_DIR)
        return mgr, mgr.load("stress")

    def test_stress_tasks_count_and_last_task(self):
        _mgr, sc = self._stress()
        self.assertEqual(len(sc.tasks), 26)
        self.assertEqual(sc.tasks[-1].module, "memtrace")
        self.assertEqual(sc.tasks[-1].repeat, 1)
        self.assertEqual(sc.tasks[-1].every_n_cycles, 5)
        self.assertEqual(sc.tasks[-2].module, "rtmp")
        self.assertEqual(sc.loop.count, 40)

    def test_stress_validate_and_modules_registered(self):
        mgr, sc = self._stress()
        from ATS.core.config import load_system
        mgr.validate_scenario(sc, load_system(CONFIG_DIR))
        for t in sc.tasks:
            self.assertIsNotNone(get_module_cls(t.module), f"未注册模块: {t.module}")

    def test_stress_dry_run_cli_exit_zero(self):
        import ATS.main as main_mod
        tmp = tempfile.mkdtemp()
        try:
            with mock.patch.object(main_mod.logger, "init_logger",
                                   return_value="20261225_000000"), \
                 mock.patch.object(main_mod.logger, "close"), \
                 mock.patch.object(main_mod, "check_dependencies", return_value=True):
                rc = main_mod.main(["--scenario", "stress", "--dry-run",
                                    "--output-dir", tmp])
            self.assertEqual(rc, 0)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_existing_scenarios_unaffected(self):
        import ATS.modules  # noqa: F401
        from ATS.core.config import list_scenarios, load_scenario
        mgr = ScenarioManager(CONFIG_DIR)
        for name in list_scenarios(CONFIG_DIR):
            if name == "stress":
                continue
            sc = mgr.load(name)
            for t in sc.tasks:
                self.assertEqual(t.every_n_cycles, 1, f"{name}:{t.module} 不应有轮次间隔")
            self.assertNotIn("memtrace", [t.module for t in sc.tasks])


if __name__ == "__main__":
    unittest.main()
