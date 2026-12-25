"""AON 双串口采集保活 + 存活判据 + uart0 定时上行模块（ADR-023 / ADR-024 / ADR-025）。

一次测试动作 = 在 ``capture_duration`` 内等待/保活，并按 ``config/modules/aon.yaml`` 配置：
- ``liveness``（ADR-024）：listener 订阅 uart0(``console``)/uart2(``ctx.aon_uart2``) 原始 RX，
  判据串**字面串**匹配、**跨 chunk 拼接**；``startup_grace_s`` 后某通道 ``timeout_s`` 秒内未再
  命中 → FAIL（死机）；到 ``capture_duration`` 两通道均未超时 → PASS。
- ``memtrace``（ADR-025）：在等待循环内每 ``interval_s`` 向 **uart0** ``send_raw(f"{command}\\n")``
  （定时上行；``send_raw`` 自动把 TX 记入 ``uart0.log``）；**不作判据**（不等回显、不判 FAIL，
  发送异常仅 warn）；uart2 始终零 TX；未配置/``enabled: false`` → 不发（旧的纯零 TX 路径）。
- 两者均缺省 → 退化为 ADR-023 纯保活到点 PASS（向后兼容）。

时长由 Scenario/Runner 经 ``duration_key``（``capture_duration``）或 modules 配置驱动；
模块不写 for 循环遍历场景/模块、不感知场景类型（ADR-007）。
判据串/命令/间隔放 yaml（ADR-024/025 对 ADR-011 的显式例外），**不得在代码中写死**。
"""
import threading
import time

from .base import TestModule, register
from ..core import logger
from ..core.result import Timer
from ..drivers.aon_commands import (
    AON_MEMTRACE_COMMAND_DEFAULT,
    AON_MEMTRACE_INTERVAL_S_DEFAULT,
    AON_MEMTRACE_FIRST_DELAY_S_DEFAULT,
)

# 进度日志间隔（秒），仅作保活提示
_PROGRESS_INTERVAL_S = 10.0
# 超时检查 / 定时发送轮询间隔（秒）
_POLL_INTERVAL_S = 0.1
# 纯保活（未启用 memtrace 定时）时的等待粒度（秒）
_KEEPALIVE_STEP_S = 1.0

# 配置缺省常量（集中一处，不散落；yaml 缺键时用，运行时以 yaml 为准）
DEFAULT_STARTUP_GRACE_S = 30.0
DEFAULT_TIMEOUT_S = 10.0
DEFAULT_MEMTRACE_COMMAND = AON_MEMTRACE_COMMAND_DEFAULT
DEFAULT_MEMTRACE_INTERVAL_S = AON_MEMTRACE_INTERVAL_S_DEFAULT
DEFAULT_MEMTRACE_FIRST_DELAY_S = AON_MEMTRACE_FIRST_DELAY_S_DEFAULT


class _ChannelWatch:
    """单通道判据匹配状态（跨 chunk 拼接，线程安全）。"""

    def __init__(self, name: str, pattern: str):
        self.name = name
        self.pattern = pattern
        self.hits = 0
        self.last_hit = None
        self._tail = ""
        self._lock = threading.Lock()

    def on_chunk(self, text: str):
        """listener 回调：只做字面串匹配 + 记录时间（不阻塞、不做 IO、不发送）。"""
        if not isinstance(text, str):
            return
        with self._lock:
            buf = self._tail + text
            cnt = buf.count(self.pattern)
            if cnt:
                self.hits += cnt
                self.last_hit = time.monotonic()
            keep = len(self.pattern) - 1
            self._tail = buf[-keep:] if keep > 0 else ""

    def snapshot(self):
        with self._lock:
            return self.hits, self.last_hit


class _MemtraceScheduler:
    """uart0 定时上行调度（ADR-025）：在等待循环线程内按时间点触发，不新建线程。"""

    def __init__(self, console, command: str, interval_s: float,
                 first_delay_s: float, start: float):
        self.console = console
        self.command = command
        self.interval_s = interval_s
        self.next_send = start + max(0.0, first_delay_s)
        self.sent = 0   # 已尝试发送次数

    def maybe_send(self, now: float, deadline: float):
        """到期（``now >= next_send`` 且未过 ``deadline``）则发送一次；错过的不补发。"""
        if now < self.next_send or now >= deadline:
            return
        self._send()
        self.next_send += self.interval_s
        while self.next_send <= now:
            # 轮询滞后时跳过已错过的节拍（只发一次，不突发补发）
            self.next_send += self.interval_s

    def _send(self):
        self.sent += 1
        n = self.sent
        try:
            self.console.send_raw(f"{self.command}\n")
        except Exception as e:
            # 发送失败仅告警留痕，不作判据（死机由 liveness 判）
            logger.warn(f"aon_capture: uart0 定时发送 {self.command!r} 第 {n} 次失败"
                        f"（仅告警，不作判据）: {e}")
            return
        logger.info(f"aon_capture: TX uart0 定时发送 {self.command!r} 第 {n} 次"
                    f"（间隔 {self.interval_s:g}s）")


@register("aon_capture")
class AonCaptureModule(TestModule):
    """AON 双串口采集任务：保活 + 存活判据 + uart0 定时上行。"""

    depends = []
    duration_key = "capture_duration"

    def __init__(self, config):
        super().__init__(config)
        self._subs = []   # [(console_obj, cb)]

    # ---------- listener 管理 ----------

    def _remove_subs(self):
        subs, self._subs = self._subs, []
        for con, cb in subs:
            try:
                con.remove_listener(cb)
            except Exception:
                pass

    def teardown(self, ctx, console):
        """移除 listener（防泄漏/重复计数）；定时发送随等待循环退出自然停止。"""
        self._remove_subs()

    # ---------- 主逻辑 ----------

    def run(self, ctx, console, params=None):
        self.config = self._merge(params)
        timer = Timer().start()
        try:
            duration = float(self.config.get("capture_duration", 60))
        except (TypeError, ValueError):
            duration = 60.0
        if duration < 0:
            duration = 0.0

        # memtrace 配置（ADR-025）：非法 → ERROR（不静默）
        try:
            mt = self._parse_memtrace(self.config.get("memtrace"))
        except ValueError as e:
            res = self._error(f"AON memtrace 配置非法: {e}")
            res.elapsed_ms = timer.elapsed_ms()
            return res

        uart0_con = console if console is not None else getattr(ctx, "console", None)
        start = time.monotonic()
        deadline = start + duration
        sched = None
        mt_note = ""
        if mt is not None:
            if uart0_con is None:
                logger.warn("aon_capture: memtrace 启用但无 uart0 console，跳过定时发送")
            else:
                sched = _MemtraceScheduler(uart0_con, mt["command"], mt["interval_s"],
                                           mt["first_delay_s"], start)
                logger.info(
                    f"aon_capture: 启用 uart0 定时上行 memtrace command={mt['command']!r} "
                    f"interval={mt['interval_s']:g}s first_delay={mt['first_delay_s']:g}s"
                )

        live_cfg = self.config.get("liveness")
        patterns = self._parse_patterns(live_cfg)
        if not patterns:
            # liveness 未配置/判据串全空 → 退化 ADR-023 纯保活（仍支持 memtrace 定时上行）
            logger.info(f"aon_capture: 未配置 liveness 判据串，仅保活采集 {duration:g}s")
            self._wait(deadline, sched)
            sent = sched.sent if sched is not None else 0
            if mt is not None:
                mt_note = f"memtrace 发送 {sent} 次"
                msg = (f"AON 双串口采集完成（保活 {duration:g}s；uart0 定时上行 "
                       f"{mt_note}；uart2 零 TX）")
            else:
                msg = f"AON 双串口采集完成（保活 {duration:g}s，零 TX）"
            res = self._pass(msg)
            if mt_note:
                res.detail = mt_note
            res.elapsed_ms = timer.elapsed_ms()
            return res

        # 解析超时参数（非法 → 明确 ERROR，不静默）
        try:
            timeout_s = float(live_cfg.get("timeout_s", DEFAULT_TIMEOUT_S))
            grace_s = float(live_cfg.get("startup_grace_s", DEFAULT_STARTUP_GRACE_S))
        except (TypeError, ValueError) as e:
            res = self._error(f"AON liveness 配置非法（timeout_s/startup_grace_s）: {e}")
            res.elapsed_ms = timer.elapsed_ms()
            return res
        if timeout_s <= 0 or grace_s < 0:
            res = self._error(
                f"AON liveness 配置非法：timeout_s={timeout_s!r}（须>0） startup_grace_s={grace_s!r}（须>=0）"
            )
            res.elapsed_ms = timer.elapsed_ms()
            return res

        # 绑定通道：uart0=console（ctx.console），uart2=ctx.aon_uart2
        uart2_con = getattr(ctx, "aon_uart2", None)
        channels = (("uart0", uart0_con, patterns.get("uart0_pattern", "")),
                    ("uart2", uart2_con, patterns.get("uart2_pattern", "")))

        watches = []
        skipped = []
        for name, con, pat in channels:
            if not pat:
                continue
            if con is None:
                logger.warn(f"aon_capture: {name} 无 console，跳过该通道存活判定")
                skipped.append(f"{name}(无console)")
                continue
            w = _ChannelWatch(name, pat)
            cb = w.on_chunk
            try:
                con.add_listener(cb)
            except Exception as e:
                logger.warn(f"aon_capture: {name} 订阅 listener 失败，跳过该通道: {e}")
                skipped.append(f"{name}(订阅失败)")
                continue
            self._subs.append((con, cb))
            watches.append(w)

        if not watches:
            # 无可用监听通道（降级 warn，不崩）：退回纯保活
            logger.warn("aon_capture: 无可用通道做存活判定，仅保活采集")
            if sched is not None:
                # 已订阅的失败项无需保留
                self._remove_subs()
            self._wait(deadline, sched)
            sent = sched.sent if sched is not None else 0
            msg = f"AON 双串口采集完成（保活 {duration:g}s；未做存活判定）"
            if mt is not None:
                mt_note = f"memtrace 发送 {sent} 次"
                msg = (f"AON 双串口采集完成（保活 {duration:g}s；未做存活判定；uart0 定时上行 "
                       f"{mt_note}）")
            res = self._pass(msg)
            if mt_note:
                res.detail = mt_note
            res.elapsed_ms = timer.elapsed_ms()
            return res

        logger.info(
            "aon_capture: 启用存活判据 "
            + ", ".join(f"{w.name}={w.pattern!r}" for w in watches)
            + f"（startup_grace={grace_s:g}s, timeout={timeout_s:g}s, duration={duration:g}s）"
        )

        grace_end = start + grace_s
        try:
            res, failed = self._monitor(watches, deadline, grace_end, timeout_s, sched)
        finally:
            self._remove_subs()

        sent = sched.sent if sched is not None else 0
        if not failed:
            detail = " / ".join(f"{w.name} 命中 {w.snapshot()[0]} 次" for w in watches)
            if mt is not None:
                detail += f"；memtrace 发送 {sent} 次"
            if skipped:
                detail += "；跳过: " + ", ".join(skipped)
            tx_note = f"；memtrace 发送 {sent} 次" if mt is not None else "；零 TX"
            msg = f"AON 双串口采集完成（保活 {duration:g}s{tx_note}；存活判据通过：{detail}）"
            res = self._pass(msg)
            res.detail = detail
        elif mt is not None and res is not None:
            res.detail = (res.detail or "") + f" | memtrace 发送 {sent} 次"
        res.elapsed_ms = timer.elapsed_ms()
        return res

    # ---------- 内部 ----------

    @staticmethod
    def _parse_patterns(live_cfg):
        """取判据串；liveness 非 dict 或两条串均空/非字符串 → 返回 {}（不启用）。"""
        if not isinstance(live_cfg, dict):
            return {}
        out = {}
        for key in ("uart0_pattern", "uart2_pattern"):
            val = live_cfg.get(key)
            if isinstance(val, str) and val != "":
                out[key] = val
        return out

    @staticmethod
    def _parse_memtrace(raw):
        """解析 memtrace 配置（ADR-025）；未启用返回 None；非法抛 ValueError。"""
        if not isinstance(raw, dict):
            return None
        if not bool(raw.get("enabled", False)):
            return None
        try:
            interval_s = float(raw.get("interval_s", DEFAULT_MEMTRACE_INTERVAL_S))
            first_delay_s = float(raw.get("first_delay_s", DEFAULT_MEMTRACE_FIRST_DELAY_S))
        except (TypeError, ValueError) as e:
            raise ValueError(f"interval_s/first_delay_s 非数值: {e}")
        cmd = raw.get("command", DEFAULT_MEMTRACE_COMMAND)
        if not isinstance(cmd, str) or not cmd.strip():
            raise ValueError(f"command 须为非空字符串，实际 {cmd!r}")
        if interval_s <= 0:
            raise ValueError(f"interval_s 须 > 0，实际 {interval_s!r}")
        if first_delay_s < 0:
            raise ValueError(f"first_delay_s 须 >= 0，实际 {first_delay_s!r}")
        return {"command": cmd.strip(), "interval_s": interval_s,
                "first_delay_s": first_delay_s}

    def _wait(self, deadline: float, sched=None):
        """纯保活等待（不发命令；若启用 memtrace 则按时间点向 uart0 定时上行）。"""
        logger.info(f"aon_capture: 开始保活采集（deadline 剩余 {max(deadline - time.monotonic(), 0):.1f}s）")
        next_log = time.monotonic() + _PROGRESS_INTERVAL_S
        step = _POLL_INTERVAL_S if sched is not None else _KEEPALIVE_STEP_S
        while True:
            now = time.monotonic()
            if now >= deadline:
                break
            if sched is not None:
                sched.maybe_send(now, deadline)
            if now >= next_log:
                logger.info(f"aon_capture: 采集中，剩余 {max(deadline - now, 0):.0f}s")
                next_log += _PROGRESS_INTERVAL_S
            time.sleep(min(step, max(0.0, deadline - now)))

    def _monitor(self, watches, deadline: float, grace_end: float, timeout_s: float,
                 sched=None):
        """轮询检查各通道超时 + uart0 定时上行；返回 (TestResult|None, failed_flag)。"""
        next_log = time.monotonic() + _PROGRESS_INTERVAL_S
        while True:
            now = time.monotonic()
            if sched is not None:
                sched.maybe_send(now, deadline)
            for w in watches:
                hits, last_hit = w.snapshot()
                anchor = grace_end if last_hit is None else max(last_hit, grace_end)
                if now - anchor > timeout_s:
                    silent = now - anchor
                    msg = (f"AON {w.name} 存活判据超时：{silent:.1f}s 未命中 {w.pattern!r}"
                           f"（阈值 {timeout_s:g}s，累计命中 {hits} 次）")
                    detail = (f"channel={w.name} pattern={w.pattern!r} hits={hits} "
                              f"silent_s={silent:.2f} timeout_s={timeout_s:g} "
                              f"grace_end_offset={grace_end:.2f}")
                    logger.error(msg)
                    return self._fail(msg, detail=detail), True
            if now >= deadline:
                return None, False
            if now >= next_log:
                stat = ", ".join(f"{w.name} hits={w.snapshot()[0]}" for w in watches)
                logger.info(f"aon_capture: 采集中（{stat}），剩余 {max(deadline - now, 0):.0f}s")
                next_log += _PROGRESS_INTERVAL_S
            time.sleep(min(_POLL_INTERVAL_S, max(0.0, deadline - now)))
