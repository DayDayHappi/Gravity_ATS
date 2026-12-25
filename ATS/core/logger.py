"""日志系统。

两类输出：
1. **串口原始日志** ``serial.log`` —— 串口收发的每个字节，带毫秒时间戳，
   保留 ANSI 原始字节（便于问题回溯）。由 ``SerialConsole`` 的常驻读线程调用 ``log_serial`` 写入。
2. **运行日志 + 控制台** ``run.log`` + stdout —— 框架/模块的运行轨迹和
   测试进度（``[PASS]/[FAIL]``），同时写文件和控制台。

输出目录由 ``init_logger(log_root)`` 决定：在 ``log_root`` 下创建 ``<run_ts>/`` 子目录，
``serial.log`` / ``run.log`` 都写在该子目录内。``log_root`` 由 main.py 按
「场景 / 日期」拼好（如 ``logs/stress/20260828/``），本模块不关心上层分层结构。

设计为单例风格：``get_logger()`` 返回全局实例，各层共用，避免传参耦合。
"""
import os
import sys
import datetime as _dt
import threading

_RUN_TS = None          # 本次运行时间戳（目录名）
_LOG_DIR = None         # 本次运行日志目录
_SERIAL_FP = None       # serial.log 文件句柄
_RUN_FP = None          # run.log 文件句柄
_PWR_FP = None          # power_switch.log 文件句柄（懒加载，首次写才创建）
_RECOVERY_FP = None     # recovery.log 文件句柄（懒加载，恢复控制流独立留痕）
_UPLOAD_FP = None       # upload.log 文件句柄（懒加载，上传控制流独立留痕，ADR-017）
_VERBOSE = False        # 详细模式

# 串口日志多通道（ADR-023）：channel -> 文件句柄。
# "serial" → serial.log（init_logger 即打开，逐字不变）；"uart0"/"uart2" → 同名 .log（懒加载，
# 首次写入才创建，非 AON 场景不产生这些文件）。
_CHANNEL_FPS = {}
_CHANNEL_LOCK = threading.Lock()


def _channel_filename(channel: str) -> str:
    channel = channel or "serial"
    if channel == "serial":
        return "serial.log"
    return f"{channel}.log"


def _enable_windows_vt():
    """Windows 旧控制台默认不解析 ANSI 颜色码，用 SetConsoleMode 启用 VT 处理。

    Win10+ 原生支持，零第三方依赖；非 Windows 或非 tty 时静默跳过。
    失败（如被重定向到文件）静默忽略，不影响日志落盘。
    """
    if os.name != "nt":
        return
    try:
        import ctypes
        kernel32 = ctypes.windll.kernel32
        # STD_OUTPUT_HANDLE = -11；GetStdHandle 拿控制台输出句柄
        handle = kernel32.GetStdHandle(-11)
        mode = ctypes.c_uint32()
        if not kernel32.GetConsoleMode(handle, ctypes.byref(mode)):
            return
        ENABLE_VIRTUAL_TERMINAL_PROCESSING = 0x0004
        if mode.value & ENABLE_VIRTUAL_TERMINAL_PROCESSING:
            return
        kernel32.SetConsoleMode(
            handle, ctypes.c_uint32(mode.value | ENABLE_VIRTUAL_TERMINAL_PROCESSING))
    except Exception:
        pass


def _now() -> str:
    """当前时间字符串，精确到毫秒。"""
    return _dt.datetime.now().strftime("%H:%M:%S.") + "%03d" % (
        _dt.datetime.now().microsecond // 1000
    )


def init_logger(log_root: str, verbose: bool = False) -> str:
    """初始化本次运行的日志目录。

    Args:
        log_root: 日志根目录（如 ``logs``），会在其下创建时间戳子目录。
        verbose: 是否输出详细（DEBUG 级）日志到控制台。

    Returns:
        本次运行的时间戳（用作 reports/logs 子目录名）。
    """
    global _RUN_TS, _LOG_DIR, _VERBOSE
    _RUN_TS = _dt.datetime.now().strftime("%Y%m%d_%H%M%S")
    _LOG_DIR = os.path.join(log_root, _RUN_TS)
    os.makedirs(_LOG_DIR, exist_ok=True)
    _VERBOSE = verbose
    _enable_windows_vt()
    _open_files()
    return _RUN_TS


def _open_files():
    global _SERIAL_FP, _RUN_FP
    for fp in _CHANNEL_FPS.values():
        try:
            fp.close()
        except Exception:
            pass
    _CHANNEL_FPS.clear()
    _SERIAL_FP = open(os.path.join(_LOG_DIR, "serial.log"), "w", encoding="utf-8", errors="replace")
    _CHANNEL_FPS["serial"] = _SERIAL_FP
    _RUN_FP = open(os.path.join(_LOG_DIR, "run.log"), "w", encoding="utf-8", errors="replace")


def _channel_fp(channel: str):
    """取（或懒加载打开）某串口日志通道的文件句柄。"""
    channel = channel or "serial"
    fp = _CHANNEL_FPS.get(channel)
    if fp is not None:
        return fp
    if _LOG_DIR is None or "serial" not in _CHANNEL_FPS:
        # 未初始化或已 close_run_logs()：不再懒加载新通道（不产生空文件）
        return None
    with _CHANNEL_LOCK:
        fp = _CHANNEL_FPS.get(channel)
        if fp is None:
            fp = open(os.path.join(_LOG_DIR, _channel_filename(channel)), "w",
                      encoding="utf-8", errors="replace")
            _CHANNEL_FPS[channel] = fp
    return fp


def log_serial(direction: str, data: str, channel: str = "serial"):
    """写一行串口日志。

    Args:
        direction: ``"TX>"``（发送）或 ``"RX<"``（接收）。
        data: 本次收发的文本（可含多行，已按需拼接）。
        channel: 日志通道（ADR-023）：默认 ``"serial"`` → ``serial.log``（逐字不变）；
            ``"uart0"``/``"uart2"`` → ``uart0.log``/``uart2.log``（懒加载）。
    """
    fp = _channel_fp(channel)
    if fp is None:
        return
    ts = _now()
    # data 可能多行，每行都加前缀，便于对齐阅读
    for line in data.splitlines() or [""]:
        fp.write(f"[{ts}] {direction} {line}\n")
    fp.flush()


def log_serial_raw(direction: str, data: bytes, channel: str = "serial"):
    """写串口原始字节（解码失败时用 repr 保底，绝不丢字节）。"""
    if _channel_fp(channel) is None:
        return
    try:
        text = data.decode("utf-8", errors="replace")
    except Exception:
        text = repr(data)
    log_serial(direction, text, channel=channel)


def log_power_switch(direction: str, data: str):
    """写一行上下电控制器日志（power_switch.log，懒加载）。

    控制器走独立 pyserial 直连，通信字节与板子的 serial.log 分离留痕，
    便于压测时回溯开关切换帧（稀疏，不宜混入板子高频串口流）。

    懒加载：首次调用才创建 ``power_switch.log``；``_LOG_DIR`` 为 None
    （logger 未初始化）时静默 return，不产生空文件。

    Args:
        direction: ``"TX>"``（发送）或 ``"RX<"``（接收）。
        data: 帧的 hex 大写文本（如 ``"A0 01 03 A4"``）。
    """
    global _PWR_FP
    if _LOG_DIR is None:
        return
    if _PWR_FP is None:
        _PWR_FP = open(os.path.join(_LOG_DIR, "power_switch.log"), "w",
                       encoding="utf-8", errors="replace")
    _PWR_FP.write(f"[{_now()}] {direction} {data}\n")
    _PWR_FP.flush()


def log_recovery(msg: str):
    """写一行恢复控制流日志（recovery.log，懒加载，ADR-016）。

    职责边界：serial.log=EVB 原始串口、power_switch.log=电源控制器原始 TX/RX、
    recovery.log=恢复控制流、run.log=整体运行轨迹。Monitor/Coordinator 的
    分析信息写 recovery.log，禁止写入 serial.log。

    懒加载：首次调用才创建 ``recovery.log``；``_LOG_DIR`` 为 None 时静默 return。
    """
    global _RECOVERY_FP
    if _LOG_DIR is None:
        return
    if _RECOVERY_FP is None:
        _RECOVERY_FP = open(os.path.join(_LOG_DIR, "recovery.log"), "w",
                            encoding="utf-8", errors="replace")
    _RECOVERY_FP.write(f"[{_now()}] {msg}\n")
    _RECOVERY_FP.flush()


def log_upload(msg: str):
    """写一行上传控制流日志（upload.log，懒加载，ADR-017）。

    上传发生在常规日志 close 之后（协议 §2 先落盘再算摘要），因此 upload 阶段
    需要一条**独立于 run.log** 的留痕通道——否则上传成功/失败只打 stdout 不入文件，
    事后无法排查（真机 20260929_160736 已暴露）。

    懒加载：首次调用才创建 ``upload.log``；``_LOG_DIR`` 为 None 时静默 return。
    注意：``close_run_logs()`` 只关 serial/run/pwr/recovery，**不关** upload 通道；
    最终由 ``close()`` 关闭 ``_UPLOAD_FP``。
    """
    global _UPLOAD_FP
    if _LOG_DIR is None:
        return
    if _UPLOAD_FP is None:
        _UPLOAD_FP = open(os.path.join(_LOG_DIR, "upload.log"), "w",
                           encoding="utf-8", errors="replace")
    _UPLOAD_FP.write(f"[{_now()}] {msg}\n")
    _UPLOAD_FP.flush()


def _write_run(level: str, msg: str, to_console: bool):
    if _RUN_FP is not None:
        _RUN_FP.write(f"[{_now()}] [{level}] {msg}\n")
        _RUN_FP.flush()
    if to_console:
        print(f"[{level}] {msg}", flush=True)


def info(msg: str, to_console: bool = True):
    _write_run("INFO", msg, to_console)


def debug(msg: str):
    """详细日志，仅在 verbose 模式输出到控制台，但始终写文件。"""
    _write_run("DEBUG", msg, _VERBOSE)


def warn(msg: str, to_console: bool = True):
    _write_run("WARN", msg, to_console)


def error(msg: str, to_console: bool = True):
    _write_run("ERROR", msg, to_console)


def step(msg: str):
    """测试步骤提示（不带级别前缀，控制台醒目）。"""
    if _RUN_FP is not None:
        _RUN_FP.write(f"[{_now()}] {msg}\n")
        _RUN_FP.flush()
    print(msg, flush=True)


def result_line(status: str, name: str, elapsed_ms: int, msg: str = ""):
    """控制台打印一行测试结果，带颜色。"""
    color = {
        "PASS": "\033[32m",   # 绿
        "FAIL": "\033[31m",   # 红
        "SKIP": "\033[33m",   # 黄
        "ERROR": "\033[35m",  # 紫
    }.get(status, "")
    reset = "\033[0m"
    line = f"[{color}{status}{reset}] {name} ({elapsed_ms}ms)"
    if msg:
        line += f" - {msg}"
    if _RUN_FP is not None:
        # 文件里不写颜色码
        _RUN_FP.write(f"[{_now()}] [{status}] {name} ({elapsed_ms}ms) - {msg}\n")
        _RUN_FP.flush()
    print(line, flush=True)


def close_run_logs():
    """关闭常规日志文件（serial/run/power_switch/recovery + AON 串口通道），**保留 upload 通道**。

    ADR-017：上传发生在常规日志 close 之后（协议 §2 先落盘再算摘要），但 upload.log
    仍需要在后续上传阶段可写。故拆两段：本函数关常规日志，``close()`` 最后关 upload。
    """
    global _SERIAL_FP, _RUN_FP, _PWR_FP, _RECOVERY_FP
    with _CHANNEL_LOCK:
        for fp in _CHANNEL_FPS.values():
            try:
                fp.close()
            except Exception:
                pass
        _CHANNEL_FPS.clear()
    _SERIAL_FP = None
    if _RUN_FP:
        _RUN_FP.close()
        _RUN_FP = None
    if _PWR_FP:
        _PWR_FP.close()
        _PWR_FP = None
    if _RECOVERY_FP:
        _RECOVERY_FP.close()
        _RECOVERY_FP = None


def close():
    """关闭所有日志文件（含 upload.log）。"""
    close_run_logs()
    global _UPLOAD_FP
    if _UPLOAD_FP:
        _UPLOAD_FP.close()
        _UPLOAD_FP = None


def log_dir() -> str:
    return _LOG_DIR or ""


def run_ts() -> str:
    return _RUN_TS or ""
