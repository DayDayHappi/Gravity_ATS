"""串口通信层（核心）。

实现设计文档第 3 章：
- **常驻读线程**：持续采集串口字节，全量写日志 + 喂环形缓冲，避免漏掉异步后台日志。
- **两种命令执行模型**：
  - ``exec_sync``（同步命令，如 ifconfig / wifi scan / cd / cam_set）：
    发「命令 + echo 哨兵」，等哨兵出现定界。哨兵在此只表示「前一条同步 Shell 命令已
    返回」，解决 msh 提示符被后台日志/回显打碎粘连的问题
    （``msh />[32m...``、``msh />wifi scan``）。
  - ``exec_async``（异步命令，如 wifi join / cam_run photo / cam_run live start）：
    **只发命令、不发哨兵**，直接等业务完成字符串（Got IP / Save Photo Successful）。
    因为哨兵只能表示命令已返回、不能表示异步业务真正完成。
- **自动探测**：未指定端口时通过平台抽象层枚举候选串口（Linux ``/dev/ttyUSB*``/``/dev/ttyACM*``、
  Windows ``COMx``），按候选波特率逐个尝试，用 EVB 指纹（JX009 / msh /> / Some IC design company.cn Build）匹配。
- **波特率回退**：默认 2000000 探不到时回退 [250000, 115200, 921600]。

对外只暴露 ``SerialConsole`` 和 ``detect_port``，上层模块通过 ``exec_sync``/``exec_async``
发命令，不感知底层细节。
"""
import re
import time
import threading
import secrets
from collections import deque

try:
    import serial
except ImportError:  # pragma: no cover
    serial = None

from . import ansi
from . import logger
from ..drivers import x0_envelope
from .result import Response, Timer

# EVB 指纹：启动日志或 msh 提示符，用于自动探测识别 EVB 串口
_EVB_FINGERPRINTS = [
    r"JX009\b",
    r"GravityXR\.cn\s+Build",
    r"msh\s+/[^>]*>|msh\s*/>",
]
_FINGERPRINT_RE = re.compile("|".join(_EVB_FINGERPRINTS))

# msh 就绪标志：提示符可能是 msh />(根目录) 或 msh /xxx>(子目录)
_READY_RE = re.compile(r"FW\s+start\s+ok|msh\s+/[^>]*>|msh\s*/>")

# 指纹/就绪按场景分派（ADR-013）：场景 YAML 只声明「用哪套指纹」的选择键（默认 default）。
# 正则本体留在本文件（ADR-011 单一来源），yaml 不存正则，避免正则散落配置层。
# - default：旧固件原三条指纹 / 原就绪正则，逐字不动（向后兼容，未声明场景零影响）。
# - utest：追加认 ``msh >``（无斜杠；``msh\s+[^>]*>`` 同时匹配 msh >、msh />、msh /emmc>，
#   是旧指纹超集，但只作为 utest 场景的追加项，default 场景不受影响）。
_FINGERPRINT_SETS = {
    "default": _EVB_FINGERPRINTS,
    "utest": _EVB_FINGERPRINTS + [r"msh\s+[^>]*>"],
    # x0（新固件，ADR-022 D5）：NORMAL 态**无 `msh />`**、冷启动 banner 已过 → 自动探测
    # 「发 \n 读窗口」内须认**NORMAL 态周期性遥测**（`[X0D] type=` / `[CPU_PROFILE]`）。
    # 正则留本文件单一来源（值取自 x0_envelope，避免两处漂移）。
    "x0": list(x0_envelope.X0_FINGERPRINT_PATTERNS),
}
_READY_RE_SETS = {
    "default": _READY_RE,
    "utest": re.compile(r"FW\s+start\s+ok|msh\s+[^>]*>"),
    # x0（ADR-022 D1）：x0 就绪语义 = 「板已 boot 且 UART 在响应」（**不含 shell**）——
    # NORMAL 态无 `msh />`（shell 仅 FACTORY 态出现，shell 由 factory_mode_enter 建立）。
    "x0": re.compile(x0_envelope.X0_READY_RE),
}
# 各指纹集的预编译正则（探测循环内避免反复 compile）
_FINGERPRINT_SET_RE = {
    name: re.compile("|".join(patterns))
    for name, patterns in _FINGERPRINT_SETS.items()
}

# 默认错误关键字（exec_sync 未提供 expect 时据此判定失败）。
# invalid 加负向前瞻排除「invalid[, ]use default」：固件相机正常 fallback 日志
# ``preset capCfg ... invalid, use default``（RTMP 阶段持续刷，实测 780 条）非错误；
# 其余 invalid（如 invalid argument/parameter）仍判失败。video 的 cam_set 另有
# VIDEO_SET_ERROR 二次判定兜底，photo 的 cam_set 失败由后续 capture 超时兜底。
_ERROR_RE = re.compile(
    r"\b(error|failed|fail|cannot|no such|not found|"
    r"invalid(?![\s,]*use\s+default)|exception)\b",
    re.IGNORECASE,
)

# 哨兵 token 前缀，避免与正常输出混淆
_SENTINEL_PREFIX = "__EVBTEST_END_"

# 分片发送参数：板子串口接收环形缓冲 RT_SERIAL_RB_BUFSZ 偏小（默认约 64 字节），
# 且 rtmp 阶段 FTP 崩溃刷屏使板子 CPU 忙、来不及搬移接收字节，一次性写入长命令
# （如 cam_run live start <url> + echo 哨兵，约 77 字节）会溢出丢字节，命令被截断报
# "command not found"。故按固定字节分片 + 片间延时写入，见 devBugLog 记录。
_WRITE_CHUNK_BYTES = 32     # 每片最大字节数（< RT_SERIAL_RB_BUFSZ 默认 64，留余量）
_WRITE_CHUNK_DELAY = 0.1    # 片间延时（秒），给板子接收/搬移字节时间

# 探测候选波特率（默认值优先，回退到手册值与常见值）
DEFAULT_BAUD_CANDIDATES = [2000000, 250000, 115200, 921600]


class SerialError(Exception):
    """串口通信异常。"""


class SerialConsole:
    """串口控制台：封装与 EVB msh 的命令-响应交互。

    线程模型：``open()`` 后启动一个常驻读线程，持续把串口字节写入
    ``serial.log`` 并存入环形缓冲；``exec_sync`` 从缓冲匹配哨兵，
    ``exec_async`` 从缓冲匹配业务期望。``close()`` 停止线程。
    """

    # 日志通道默认值（类属性，兼容测试用 __new__ 构造的实例；ADR-023）
    _log_channel = "serial"

    def __init__(self, port, baudrate=2000000, timeout=2.0,
                 ready_timeout=60, sentinel_timeout=5.0, ready_set="default",
                 firmware_profile="default", log_channel="serial"):
        if serial is None:
            raise SerialError("缺少 pyserial 依赖，请先 pip install pyserial")
        self.port = port
        self.baudrate = baudrate
        # 日志通道（ADR-023）：默认 "serial"→serial.log（逐字不变）；
        # AON 双串口用 "uart0"/"uart2"→uart0.log/uart2.log。
        self._log_channel = log_channel or "serial"
        self.timeout = timeout
        self.ready_timeout = ready_timeout
        self.sentinel_timeout = sentinel_timeout
        self._ready_re = _READY_RE_SETS.get(ready_set, _READY_RE_SETS["default"])
        # 固件 profile（ADR-020）：选择是否对**下行命令**加 x0 包络。默认 default
        # （旧固件）= 不加任何前缀，旧链路逐字不变；通信层发送前按 profile 拼接。
        self.firmware_profile = firmware_profile

        self._ser = None
        self._reader_thread = None
        self._stop_event = threading.Event()
        self._lock = threading.Lock()
        # 环形缓冲：存最近收到的文本（剥离 ANSI 前），供命令匹配。
        # 每个 chunk 打全局自增序号 (seq, text)（方案 A）：命令响应定位用「序号游标」
        # 而非「字符串前缀」，避免 deque 滚满后 startswith 失效致增量定位失败。
        self._buffer = deque(maxlen=65536)
        self._buffer_seq = 0   # 全局单调递增 chunk 序号（读线程 append 时自增）
        self._buffer_lock = threading.Lock()
        self._cond = threading.Condition(self._buffer_lock)  # 缓冲有新数据时通知
        # 原始数据监听器：读线程收到串口数据时回调（只通知原始文本，不做业务判断）。
        # 供 RTMPMonitor 等独立检测模块订阅 heartbeat，串口层不感知具体业务。
        self._listeners = set()
        self._listeners_lock = threading.Lock()

    # ---------- 生命周期 ----------

    def open(self):
        """打开串口并启动读线程。"""
        try:
            self._ser = serial.Serial(
                self.port, self.baudrate,
                timeout=self.timeout,  # read 超时
                write_timeout=self.timeout,
            )
        except Exception as e:
            raise SerialError(f"打开串口 {self.port} 失败: {e}")
        self._ser.reset_input_buffer()
        self._ser.reset_output_buffer()
        self._stop_event.clear()
        self._reader_thread = threading.Thread(
            target=self._reader_loop, name="serial-reader", daemon=True
        )
        self._reader_thread.start()
        logger.info(f"串口已打开: {self.port} @ {self.baudrate} bps")

    def close(self):
        """停止读线程并关闭串口。"""
        self._stop_event.set()
        self._notify_all()
        if self._reader_thread and self._reader_thread.is_alive():
            self._reader_thread.join(timeout=2.0)
        if self._ser:
            try:
                self._ser.close()
            except Exception:
                pass
            self._ser = None
        logger.debug("串口已关闭")

    def reconnect(self, port=None, baudrate=None):
        """重建底层 pyserial transport（ADR-016 NEW-P0-06），保持对象身份不变。

        运行中 PowerCycle 后 EVB UART 可能消失并重枚举，旧 pyserial 句柄失效。
        本方法关闭旧 transport 后重新 open，**不**创建第二个 SerialConsole——
        避免 Runner/Coordinator/listener 持有旧引用形成引用分裂。

        实施要求（设计文档 §15）：
        1. listener 集合不清空（reconnect 后继续收 RX）；
        2. ``_buffer_seq`` 保持单调递增（fresh-ready 游标跨 reconnect 继续有效）；
        3. 旧 reader thread 正确停止；
        4. 旧 pyserial handle 释放；
        5. 新 reader thread 正确启动；
        6. 不清空日志系统；
        7. 不创建第二个 SerialConsole。

        Args:
            port: 新端口；None 则沿用 self.port。
            baudrate: 新波特率；None 则沿用 self.baudrate。
        """
        if port is not None:
            self.port = port
        if baudrate is not None:
            self.baudrate = baudrate

        # 停旧 reader + 关旧 handle（不清 _buffer/_buffer_seq/_listeners）
        self._stop_event.set()
        self._notify_all()
        if self._reader_thread and self._reader_thread.is_alive():
            self._reader_thread.join(timeout=2.0)
        if self._ser:
            try:
                self._ser.close()
            except Exception:
                pass
            self._ser = None

        # 重新 open（open() 会 reset stop_event 并启动新 reader）
        self.open()
        logger.info(f"SerialConsole 已重连: {self.port} @ {self.baudrate} bps（对象身份不变，"
                    f"buffer seq 继续单调）")

    # ---------- 常驻读线程 ----------

    def _reader_loop(self):
        """后台线程：持续读串口，写日志 + 喂缓冲。"""
        while not self._stop_event.is_set():
            try:
                if self._ser is None or not self._ser.is_open:
                    time.sleep(0.05)
                    continue
                # 按块读，timeout 控制单次等待
                chunk = self._ser.read(256)
                if not chunk:
                    continue
                text = chunk.decode("utf-8", errors="replace")
                # 写全量日志（保留 ANSI 原始字节）
                logger.log_serial_raw("RX<", chunk, channel=self._log_channel)
                # 喂缓冲（保留原始，匹配时再按需剥离 ANSI）
                with self._cond:
                    self._buffer_seq += 1
                    self._buffer.append((self._buffer_seq, text))
                    self._cond.notify_all()
                # 通知原始数据监听器（只转发原始文本，不做任何业务/PASS/FAIL 判断）
                if self._listeners:
                    with self._listeners_lock:
                        listeners = list(self._listeners)
                    for cb in listeners:
                        try:
                            cb(text)
                        except Exception:
                            # 监听器异常不影响串口主流程
                            pass
            except Exception as e:
                if not self._stop_event.is_set():
                    logger.warn(f"串口读异常: {e}")
                time.sleep(0.1)

    def _buffer_text(self) -> str:
        """获取当前缓冲全部文本（线程安全）。

        供 ``wait_for_ready`` 等「检查整个缓冲」的场景使用（不需要增量定位）。
        """
        with self._buffer_lock:
            return "".join(text for _, text in self._buffer)

    def _snapshot_seq(self) -> int:
        """记录发命令前的序号游标（线程安全）。"""
        with self._buffer_lock:
            return self._buffer_seq

    def snapshot_rx_cursor(self) -> int:
        """记录当前 RX 序号游标（ADR-016 P0-06：PowerCycle 前的 fresh-ready 起点）。

        Recovery 流程在 PowerCycle 前记录游标，之后 ``wait_for_ready_since``
        只匹配 ``seq > cursor`` 的新 RX，避免命中 reboot 前的旧 msh 缓冲。
        """
        return self._snapshot_seq()

    def _buffer_text_since(self, start_seq: int) -> str:
        """返回 ``seq > start_seq`` 的 chunk 拼接文本（命令响应的增量定位）。

        deque FIFO 淘汰的必然是 ``seq <= start_seq`` 的旧 chunk，不影响增量定位；
        因此无需依赖「字符串前缀相等」这一在缓冲滚满后失效的假设（方案 A）。
        """
        with self._buffer_lock:
            return "".join(text for seq, text in self._buffer if seq > start_seq)

    def _drain_buffer_from(self, marker: str) -> str:
        """从缓冲中截取 marker 之后的内容作为新命令的响应起点。

        为简化实现，命令匹配基于"自命令发出后累积的全部新输出"。
        本方法在发命令前记录当前缓冲快照起点。
        """
        return marker

    def _notify_all(self):
        with self._cond:
            self._cond.notify_all()

    # ---------- 原始数据订阅 ----------

    def add_listener(self, callback):
        """订阅串口原始数据事件。

        ``callback(text)`` 在常驻读线程里被调用，参数是刚收到的解码文本（含 ANSI）。
        串口层只负责转发原始数据，不做任何业务判断；监听器异常会被吞掉，不影响主流程。
        """
        with self._listeners_lock:
            self._listeners.add(callback)

    def remove_listener(self, callback):
        """取消订阅。未订阅时静默忽略。"""
        with self._listeners_lock:
            self._listeners.discard(callback)

    # ---------- 底层发送 ----------

    def _write_safe(self, text: str):
        """统一安全发送：把给定文本（含换行）分片写入串口，片间延时。

        命令 + echo 哨兵（同步）或长命令（如 cam_run live start <url>）可能达几十字节，
        板子串口接收环形缓冲（RT_SERIAL_RB_BUFSZ，默认约 64 字节）偏小，且 FTP 崩溃
        刷屏时板子 CPU 忙、来不及搬移接收字节，一次性写入会溢出导致命令被截断
        （"command not found"）。分片后每片字节数远小于缓冲，片间延时给板子搬移时间。

        本方法不关心业务语义（同步/异步、是否带哨兵），只负责可靠发送：
        同步（exec_sync）传入「命令 + echo 哨兵」，异步（exec_async）只传入「命令」。
        """
        if self._ser is None:
            raise SerialError("串口未打开")
        # 按固件 profile 加 x0 包络（ADR-020）：默认 profile 原样返回（逐字不变）；
        # 日志与实际上线字节都记录**包络后**的命令，便于真机核对 TX 原文。
        text = x0_envelope.apply_envelope(text, self.firmware_profile)
        # 先记 TX 日志（开始发送时刻），再分片写入。若放在分片循环之后，TX 时间戳
        # 会记成"最后一片写完"的时刻，晚于板子回显（RX）的实时时间戳，导致
        # serial.log 里同一命令的 TX 反而晚于 RX，造成"先收后发"的假象。
        logger.log_serial("TX>", text.rstrip("\n"), channel=self._log_channel)
        data = text.encode("utf-8")
        for i in range(0, len(data), _WRITE_CHUNK_BYTES):
            chunk = data[i:i + _WRITE_CHUNK_BYTES]
            with self._lock:
                self._ser.write(chunk)
                self._ser.flush()
            time.sleep(_WRITE_CHUNK_DELAY)

    def send_raw(self, data):
        """裸发送（如复位后发回车唤醒 shell）。"""
        if isinstance(data, str):
            data = data.encode("utf-8")
        with self._lock:
            if self._ser:
                self._ser.write(data)
                self._ser.flush()
        logger.log_serial_raw("TX>", data, channel=self._log_channel)

    # ---------- 哨兵匹配核心 ----------

    def _gen_sentinel(self) -> str:
        return f"{_SENTINEL_PREFIX}{secrets.token_hex(4)}__"

    def _wait_pattern(self, pattern: str, timeout: float, start_seq: int) -> tuple:
        """等待 pattern 出现在"start_seq 游标之后的新输出"中。

        哨兵 pattern 会出现在两处：(1) 命令回显行 ``cmd; echo <TOKEN>``，
        (2) echo 的真正输出行 ``<TOKEN>``。这里匹配行首的真正输出，避免命中回显。

        Returns:
            (matched_bool, new_text)：new_text 为本次新增的输出（含哨兵行）。
        """
        deadline = time.monotonic() + timeout
        # 匹配行首的哨兵（前面是换行或字符串开头），不匹配回显行里的 "; echo TOKEN"
        pat = re.compile(r"(?:^|\n)" + re.escape(pattern))
        while True:
            new = self._buffer_text_since(start_seq)
            m = pat.search(new)
            if m:
                # 截到哨兵结束位置
                end = m.end()
                return True, new[:end]
            if time.monotonic() >= deadline:
                return False, new
            with self._cond:
                remaining = deadline - time.monotonic()
                if remaining > 0:
                    self._cond.wait(timeout=remaining)

    def _wait_regex(self, regex: str, timeout: float, start_seq: int) -> tuple:
        """等待正则 regex 匹配新输出，返回 (是否匹配, match对象, 新输出)。"""
        deadline = time.monotonic() + timeout
        pat = re.compile(regex)
        while True:
            new = self._buffer_text_since(start_seq)
            m = pat.search(ansi.strip(new))
            if m:
                return True, m, new
            if time.monotonic() >= deadline:
                return False, None, new
            with self._cond:
                remaining = deadline - time.monotonic()
                if remaining > 0:
                    self._cond.wait(timeout=remaining)

    # ---------- 命令执行 ----------

    def exec_sync(self, cmd: str, expect=None, timeout: float = 10.0,
                  error_on_no_sentinel: bool = True, sentinel_re: str = None) -> Response:
        """执行同步命令：按固件 profile 分派定界机制。

        - **default（旧固件）**：发 ``cmd\\necho <TOKEN>``，等 echo 哨兵出现定界
          （逐字不变，向后兼容）。哨兵在此仅表示「前一条同步 Shell 命令已返回」。
        - **x0（新固件）**：固件**不识别 `echo`**（真机 5/5 被拒，ADR-021），改用固件
          自带的**回显行**作哨兵（``[VX_CMD] phase=TX`` / ``[VX_UTEST] ... phase=TX`` /
          ``[X0D] type=...``），按命令前缀自动选择（``sentinel_re`` 可显式覆盖）。
          只发 ``cmd\\n``、**不发 echo**。哨兵语义仍只表「命令已被固件接受」，**非业务完成**。

        Args:
            cmd: 要发送的命令（不含换行）。
            expect: 成功判据正则；None 则看无 error 关键字。
            timeout: 等哨兵/期望超时（秒）。
            error_on_no_sentinel: 哨兵/期望超时是否判失败。
            sentinel_re: x0 profile 下显式指定固件回显行哨兵正则；None 则按命令前缀自动选
                （业务层一般无需传，符合 ADR-011）。default profile 忽略本参数。

        Returns:
            Response：含 raw/clean/success/elapsed_ms/matched/error。
        """
        if x0_envelope.is_x0_profile(self.firmware_profile):
            return self._exec_sync_x0(cmd, expect, timeout, error_on_no_sentinel, sentinel_re)

        timer = Timer().start()
        sentinel = self._gen_sentinel()
        # 记录发命令前的序号游标，作为"新输出"起点（方案 A）
        start_seq = self._snapshot_seq()
        # 该 msh 不支持 `;` 分隔命令，改用换行分隔：先发 cmd，再发 echo "TOKEN"
        # echo 必须带引号（固件 echo "string" 用法）。
        # 用 _write_safe 分片写入（命令+哨兵可能达几十字节，避免板子串口接收缓冲溢出）
        # 包络在 _write_safe 内按 firmware_profile 施加；回显行匹配用包络后的命令。
        final_cmd = x0_envelope.apply_envelope(cmd, self.firmware_profile)
        try:
            self._write_safe(f'{cmd}\necho "{sentinel}"\n')
        except SerialError as e:
            return Response(error=str(e), elapsed_ms=timer.elapsed_ms())

        ok, new = self._wait_pattern(sentinel, timeout, start_seq)
        elapsed = timer.elapsed_ms()

        # 响应 = 哨兵前的新输出，去掉回显的命令本身和哨兵行
        resp_raw = self._extract_response(new, final_cmd, sentinel)
        resp_clean = ansi.strip(resp_raw)

        res = Response(raw=resp_raw, clean=resp_clean, elapsed_ms=elapsed)
        if not ok:
            res.error = f"哨兵超时({timeout}s)，命令可能未执行完"
            if error_on_no_sentinel:
                res.success = False
                return res
            # 否则继续按已有输出判定
        res.success = self._judge(resp_clean, expect)
        if expect and res.success:
            m = re.search(expect, resp_clean)
            if m:
                res.matched = m.group(1) if m.groups() else m.group(0)
        return res

    def _exec_sync_x0(self, cmd: str, expect, timeout: float,
                      error_on_no_sentinel: bool, sentinel_re: str) -> Response:
        """x0 profile 的同步命令定界（ADR-021 方案 A）：不发 echo，等固件回显行。

        固件对每条命令回一行结构化确认（``[VX_CMD]`` / ``[VX_UTEST]`` / ``[X0D]``），
        该行**紧跟命令、早于业务完成**（真机 §10：utest ≈16ms、cam ≈10ms），可作
        「命令已送达」哨兵。定界规则：

        - **有 ``expect``**（业务完成判据，如 utest result 行）：等 ``expect``；固件回显行
          只表「命令被接受」，业务完成可能在回显行**之后**出现（utest result 行滞后于
          ``[VX_UTEST] phase=TX``），故**不能**在回显行处截断。
        - **无 ``expect``**（如 cam_set）：等固件回显行作「命令已被接受」的定界。
        - 兜底：超时内既无回显行、也无 expect → 沿用「超时即失败（error_on_no_sentinel）」。

        响应取「命令发出后的全部新输出」，供调用方按 expect 自行提取（不截断业务行）。
        """
        timer = Timer().start()
        if sentinel_re is None:
            sentinel_re = x0_envelope.sentinel_for_command(cmd)
        # 记录发命令前的序号游标，作为"新输出"起点（沿用方案 A 游标定界）
        start_seq = self._snapshot_seq()
        # x0 固件不认 echo：只发命令本身（包络在 _write_safe 内按 profile 施加）。
        try:
            self._write_safe(f'{cmd}\n')
        except SerialError as e:
            return Response(error=str(e), elapsed_ms=timer.elapsed_ms())

        if expect:
            # 有业务判据：等业务完成正则；回显行仅作诊断（出现过即证明命令被接受）。
            matched, _m, new = self._wait_regex(expect, timeout, start_seq)
            sentinel_seen = re.search(sentinel_re, ansi.strip(new)) is not None
            ok = matched
        else:
            # 无业务判据：等固件回显行（命令已被固件接受）作定界。
            sentinel_seen, _m, new = self._wait_regex(sentinel_re, timeout, start_seq)
            ok = sentinel_seen

        elapsed = timer.elapsed_ms()
        resp_clean = ansi.strip(new)
        res = Response(raw=new, clean=resp_clean, elapsed_ms=elapsed)
        if not ok:
            res.error = (f"固件回显行/期望超时({timeout}s)，命令可能未送达或未完成"
                         f"（哨兵 {sentinel_re!r}）")
            if error_on_no_sentinel:
                res.success = False
                return res
            # 否则继续按已有输出判定
        res.success = self._judge(resp_clean, expect)
        if expect and res.success:
            m = re.search(expect, resp_clean)
            if m:
                res.matched = m.group(1) if m.groups() else m.group(0)
        elif not expect and sentinel_seen:
            res.matched = sentinel_re
        return res

    def exec_async(self, cmd: str, expect: str, send_timeout: float = 5.0,
                   result_timeout: float = 30.0) -> Response:
        """执行异步命令（如 wifi join / cam_run photo / cam_run live start）。

        异步命令 Shell 返回后业务仍在后台继续，哨兵只能表示「命令已返回」、不能表示
        业务真正完成，故**不发送哨兵**：只发送业务命令，然后直接在 result_timeout 内
        等 expect（真正的业务完成字符串，如 Got IP address / Save Photo Successful）。

        Args:
            cmd: 命令。
            expect: 异步业务完成的正则（命令回显不算，必须是业务状态变化）。
            send_timeout: 兼容旧参数（已并入 result_timeout）。
            result_timeout: 等待期望结果的总超时（秒）。
        """
        timer = Timer().start()
        start_seq = self._snapshot_seq()
        # 只发命令、不发哨兵。用 _write_safe 分片写入，避免长命令溢出丢字节。
        try:
            self._write_safe(f'{cmd}\n')
        except SerialError as e:
            return Response(error=str(e), elapsed_ms=timer.elapsed_ms())

        # 直接在 result_timeout 内等期望正则（命令执行期间持续读流）
        matched, m, new = self._wait_regex(expect, result_timeout, start_seq)
        elapsed = timer.elapsed_ms()
        res = Response(raw=new, clean=ansi.strip(new), elapsed_ms=elapsed)
        if matched:
            res.success = True
            res.matched = m.group(1) if m.groups() else m.group(0)
        else:
            res.success = False
            res.error = f"期望结果未出现({result_timeout}s): {expect}"
        return res

    def _extract_response(self, new_text: str, cmd: str, sentinel: str) -> str:
        """从新输出中提取响应：截到"行首哨兵"之前，去掉命令回显行和哨兵行。

        哨兵出现两处：(1) 回显行 ``cmd; echo <sentinel>``，(2) echo 的真正输出行
        ``<sentinel>``。取行首哨兵（前面是换行或串首）作为命令结束标志。
        """
        # 找行首哨兵位置（跳过回显行里的 "; echo sentinel"）
        m = re.search(r"(?:^|\n)" + re.escape(sentinel), new_text)
        if m:
            text = new_text[:m.start()]
        else:
            text = new_text
        # 去掉命令回显行（msh 会回显 "cmd; echo TOKEN"）
        lines = text.splitlines()
        out = []
        for ln in lines:
            if sentinel in ln:
                continue
            clean_ln = ansi.strip(ln).strip()
            if clean_ln and (clean_ln.startswith(cmd) or cmd in clean_ln):
                continue
            out.append(ln)
        return "\n".join(out)

    def _judge(self, clean_text: str, expect) -> bool:
        """判定命令是否成功。"""
        if expect:
            return re.search(expect, clean_text) is not None
        # 无 expect：无 error 关键字即视为成功
        return not _ERROR_RE.search(clean_text)

    # ---------- 启动就绪 ----------

    def wait_for_ready(self, timeout: float = None) -> bool:
        """等待 EVB 启动就绪（FW start ok 或 msh 提示符）。

        若串口打开时已在缓冲中看到就绪标志，立即返回。
        """
        timeout = timeout or self.ready_timeout
        # 主动发回车唤醒 shell，触发提示符输出（EVB 可能已启动完，不再主动打印）
        try:
            self.send_raw("\n")
        except Exception:
            pass
        deadline = time.monotonic() + timeout
        # 先看已有缓冲
        if self._ready_re.search(ansi.strip(self._buffer_text())):
            logger.info("EVB 已就绪")
            return True
        while time.monotonic() < deadline:
            start_seq = self._snapshot_seq()
            matched, _, _ = self._wait_regex(self._ready_re.pattern, 1.0, start_seq)
            if matched:
                logger.info("EVB 已就绪")
                return True
            # 仍无提示符，再发回车
            try:
                self.send_raw("\n")
            except Exception:
                pass
        logger.error(f"等待 EVB 就绪超时({timeout}s)")
        return False

    def wait_for_ready_since(self, cursor: int, timeout: float = None) -> bool:
        """等待「cursor 之后」出现新的就绪标志（ADR-016 P0-06：fresh-ready）。

        与 ``wait_for_ready`` 不同：本方法**不检查历史缓冲**，只匹配
        ``seq > cursor`` 的新 RX。供 PowerCycle 后判断「新板已真正 boot 到 msh」，
        避免命中 reboot 前残留的旧 ``msh />`` 缓冲。

        Args:
            cursor: ``snapshot_rx_cursor()`` 在 PowerCycle 前记录的序号游标。
            timeout: 超时（秒）；None 用 ready_timeout。
        """
        timeout = timeout or self.ready_timeout
        # 主动发回车唤醒 shell（新板 boot 后可能不再主动打印提示符）
        try:
            self.send_raw("\n")
        except Exception:
            pass
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            # 只匹配 cursor 之后的新 RX（_wait_regex 内部按游标取增量）
            matched, _, _ = self._wait_regex(self._ready_re.pattern, 1.0, cursor)
            if matched:
                logger.info("EVB 已就绪（fresh-ready，仅认 reboot 后新 RX）")
                return True
            try:
                self.send_raw("\n")
            except Exception:
                pass
        logger.error(f"等待 EVB 重启后就绪超时({timeout}s，未发现新 boot 证据)")
        return False

    # ---------- 自检 ----------

    def health_check(self) -> bool:
        """打开后的自检：发一次探针命令，确认收发链路正常（波特率对、不乱码）。

        用于验证非标波特率 250000/2000000 是否被 USB-串口芯片支持。

        - **default（旧固件）**：发 ``echo "EVBTEST_HELLO"``，等其回显（echo 命令必须带
          引号，该固件 ``echo "string"`` 用法）。
        - **x0（新固件）**：固件**不识别 `echo`**（ADR-021），改发一条**只读** op
          （``X0_HEALTHCHECK_COMMAND``，不发 reboot），等固件回显行 ``[X0D] type=MEDIA``
          证明链路正常。**禁用 ``x0 mode factory``**——首次进入工厂态会触发整板 reboot。
          **兜底（D6 / TODO-CONFIRM C2）**：NORMAL 态该 op 未必回 `[X0D] type=MEDIA`；
          若未回但**板存活信号仍在**（``X0_READY_RE``），仍视为链路正常（自检只需证 UART
          在收发、波特率对，而非证某 op 语义）。
        """
        try:
            if x0_envelope.is_x0_profile(self.firmware_profile):
                # 先发只读 op，等 [X0D] type=MEDIA 回显。
                r = self.exec_sync(x0_envelope.X0_HEALTHCHECK_COMMAND,
                                   expect=x0_envelope.X0_HEALTHCHECK_EXPECT, timeout=5.0)
                if r.success:
                    logger.debug("串口自检通过（x0：只读 op 回显）")
                    return True
                # 兜底：未回 MEDIA 但板存活信号仍在 → 链路也正常（NORMAL 态该 op 可能不回）。
                if re.search(x0_envelope.X0_READY_RE, ansi.strip(r.clean or "")):
                    logger.debug("串口自检通过（x0：存活信号）")
                    return True
                logger.error(f"串口自检失败: 收发异常或波特率不匹配。输出: {r.clean!r}")
                return False
            r = self.exec_sync('echo "EVBTEST_HELLO"', expect=r"EVBTEST_HELLO", timeout=5.0)
            if not r.success:
                logger.error(f"串口自检失败: 收发异常或波特率不匹配。输出: {r.clean!r}")
                return False
            logger.debug("串口自检通过")
            return True
        except Exception as e:
            logger.error(f"串口自检异常: {e}")
            return False


# ---------- 自动探测 ----------

def _list_candidate_ports(port_provider=None) -> list:
    """枚举候选串口：Linux /dev/ttyUSB*、/dev/ttyACM* 与 Windows COMx 统一走平台抽象层。"""
    if port_provider is None:
        from ..platform.serial_ports import PySerialPortProvider
        port_provider = PySerialPortProvider()
    try:
        return list(port_provider.candidate_names())
    except Exception as exc:
        logger.error(f"串口枚举失败: {exc}")
        return []


def _probe_port_baud(port: str, baudrate: int, detect_timeout: float = 2.0,
                     fingerprint_set: str = "default") -> bool:
    """用指定端口+波特率探测是否为 EVB：发 \\n 后读输出匹配指纹。

    ``fingerprint_set`` 选择用哪套指纹（ADR-013），默认 ``default``（旧固件）。
    """
    if serial is None:
        return False
    fingerprint_re = _FINGERPRINT_SET_RE.get(fingerprint_set)
    if fingerprint_re is None:
        logger.error(f"未知指纹集: {fingerprint_set}")
        return False
    try:
        s = serial.Serial(port, baudrate, timeout=detect_timeout, write_timeout=1.0)
    except Exception:
        return False
    try:
        s.reset_input_buffer()
        # 发回车唤醒 shell
        s.write(b"\n")
        s.flush()
        time.sleep(0.3)
        data = b""
        end = time.monotonic() + detect_timeout
        while time.monotonic() < end:
            chunk = s.read(256)
            if chunk:
                data += chunk
            else:
                break
        if not data:
            return False
        text = data.decode("utf-8", errors="replace")
        return bool(fingerprint_re.search(ansi.strip(text)))
    except Exception:
        return False
    finally:
        try:
            s.close()
        except Exception:
            pass


def detect_port(baudrate: int = 2000000,
                baud_candidates=None,
                interactive: bool = True,
                detect_timeout: float = 2.0,
                fingerprint_set: str = "default",
                port_provider=None):
    """自动探测 EVB 串口。

    遍历候选端口 × 候选波特率，用指纹匹配。默认波特率优先，探不到则回退候选列表。

    Args:
        baudrate: 优先尝试的波特率（配置里的默认值）。
        baud_candidates: 回退候选波特率列表；None 用默认 [2000000,250000,115200,921600]。
        interactive: 多个匹配时是否交互让用户选。
        detect_timeout: 每个组合的探测超时。
        fingerprint_set: 指纹集选择键（ADR-013），默认 ``default``（旧固件）。
        port_provider: 串口枚举提供者（默认惰性构造 PySerialPortProvider，测试可传 mock）。

    Returns:
        (port, baudrate) 元组；未探测到返回 (None, None)。
    """
    if serial is None:
        raise SerialError("缺少 pyserial 依赖，请先 pip install pyserial")
    candidates = list(baud_candidates) if baud_candidates else list(DEFAULT_BAUD_CANDIDATES)
    # 优先尝试默认波特率，再去重其余候选
    ordered = [baudrate] + [b for b in candidates if b != baudrate]

    ports = _list_candidate_ports(port_provider)
    if not ports:
        logger.error("未发现可用串口设备（Linux ttyUSB/ttyACM 或 Windows COM）")
        logger.error("请检查 EVB 供电/USB 连接、串口驱动、端口占用和当前用户权限")
        return None, None

    logger.info(f"开始自动探测 EVB 串口，候选端口 {ports}，候选波特率 {ordered}")
    matches = []
    for port in ports:
        for baud in ordered:
            logger.debug(f"探测 {port} @ {baud} ...")
            if _probe_port_baud(port, baud, detect_timeout, fingerprint_set):
                logger.info(f"  命中 EVB 指纹: {port} @ {baud}")
                matches.append((port, baud))
                break  # 该端口已命中，不再试其他波特率

    if not matches:
        logger.error("未探测到 EVB 串口（无指纹匹配）。请确认 EVB 已启动到 msh。")
        return None, None
    if len(matches) == 1:
        port, baud = matches[0]
        logger.info(f"探测到 EVB: {port} @ {baud}")
        return port, baud
    # 多个匹配：交互选择
    logger.info("探测到多个候选 EVB 串口:")
    for i, (p, b) in enumerate(matches):
        print(f"  [{i}] {p} @ {b}")
    if not interactive:
        return matches[0]
    while True:
        try:
            sel = input(f"请选择 [0-{len(matches)-1}] (默认0): ").strip()
            sel = int(sel) if sel else 0
            return matches[sel]
        except (ValueError, IndexError):
            print("输入无效，请重试")
