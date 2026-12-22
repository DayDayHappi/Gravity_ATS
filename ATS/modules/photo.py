"""拍照模块：遍历模式 + 每拍即 FTP 验证。

实测文件结构（与手册不同）：
  /emmc/PIC/<时间戳目录>/Image_<时间戳>_<序号>.jpg   (auto 模式生成 4 个 jpg)
每次拍照生成一个新的时间戳目录，里面是多个 jpg。

每个模式：
1. 记录 /emmc/PIC 旧时间戳目录集合
2. ``cam_set photo <mode> [size <SIZE>] [num]`` 切模式 + 稳定延时
   （参数结构化，命令经 drivers/photo_commands.py 的 PhotoParams 拼装）
3. 发 ``commands.PHOTO_CAPTURE_COMMAND`` 拍照（经通信层按固件 profile 加包络）
4. 轮询 FTP 列 /emmc/PIC，等出现新时间戳目录（超时 photo_capture_timeout）
5. 下载新目录里的全部图片，按产物类型（主图 / 缩略图 / HEIC）分别校验
   格式头（JPEG ``FF D8 FF`` / HEIF ``ftyp``）+ 各自的大小阈值

某模式失败只标记该模式 FAIL，继续下一个模式，不影响后续录像/推流。
返回多条 TestResult（每模式一条）。

``ftp_download: false`` 时走纯拍摄分支（不碰 FTP）：等 ``Capture completed successfully.``
即 PASS，仅扫描 /emmc/PIC/<ts>/ 作落盘证据展示，不做 JPEG 头/大小校验。
"""
import os
import re
import time

from .base import TestModule, register
from ..core import logger
from ..core.result import TestResult, Timer
from ..drivers import photo_commands as commands

# JPEG magic number（文件格式校验，非固件协议，保留在业务侧）
_JPEG_MAGIC = b"\xff\xd8\xff"

# HEIF（ISO BMFF）顶盒 box type：文件头前 4 字节为 box size（大端 u32），
# 随后 4 字节应为 "ftyp"。heif 拍照固件产出 .heic/.heif，不能套 JPEG 魔数校验。
_HEIF_FTYP = b"ftyp"

# 产物类型（BUG-008）：同一次拍照目录里主图与缩略图尺寸量级不同，大小阈值必须分档。
_KIND_MAIN = "main"
_KIND_THUMBNAIL = "thumbnail"
_KIND_HEIF = "heif"

_KIND_LABELS = {
    _KIND_MAIN: "主图",
    _KIND_THUMBNAIL: "缩略图",
    _KIND_HEIF: "HEIC",
}

# 固件缩略图命名：Image_<ts>_thum.jpg（480×360，实测 8.4–22.5KB）
_THUMB_SUFFIX = "_thum.jpg"


def _classify_image(name: str) -> str:
    """按文件名判定产物类型：thumbnail / heif / main。"""
    lower = name.lower()
    if lower.endswith(_THUMB_SUFFIX):
        return _KIND_THUMBNAIL
    if lower.endswith((".heic", ".heif")):
        return _KIND_HEIF
    return _KIND_MAIN


def _min_kb_by_kind(config: dict) -> dict:
    """从模块配置构建分档阈值表（缺省值与 photo.yaml 一致，老配置可不写新增键）。"""
    return {
        _KIND_MAIN: int(config.get("photo_min_size_kb", 10)),
        _KIND_THUMBNAIL: int(config.get("photo_thumb_min_size_kb", 4)),
        _KIND_HEIF: int(config.get("photo_heif_min_size_kb", 4)),
    }


@register("photo")
class PhotoModule(TestModule):
    """拍照测试。"""

    depends = []

    def run(self, ctx, console, params=None):
        self.config = self._merge(params)
        ftp_download = bool(self.config.get("ftp_download", True))

        # photo_modes 元素为结构化映射 {mode, size?, num?}（ADR-018，硬切；
        # 旧字符串形式报错）。提前全部校验，配置错误即整体拒绝执行、不猜测。
        try:
            param_list = [commands.resolve_photo_params(entry)
                          for entry in self.config.get("photo_modes", [{"mode": "auto"}])]
        except commands.PhotoParamsError as exc:
            return self._error(f"拍照配置错误：{exc}")
        settle = float(self.config.get("photo_settle_delay", 1.0))
        cap_timeout = float(self.config.get("photo_capture_timeout", 10.0))
        # 按产物类型分档阈值（BUG-008）：主图沿用 photo_min_size_kb；
        # 缩略图/HEIC 独立可选键，缺省值与 yaml 一致，老场景不配也安全。
        min_kb_by_kind = _min_kb_by_kind(self.config)

        ftp = None
        tmp_dir = None
        if ftp_download:
            ftp = getattr(ctx, "ftp_client", None)
            if ftp is None:
                return self._skip("FTP 客户端不可用，跳过拍照")

            # 确保 FTP 可用（固件 FTP 在重负载后会崩溃，这里检查并恢复）
            from .ftp import ensure_ftp
            ftp = ensure_ftp(ctx, console)
            if ftp is None:
                return self._fail("FTP 不可用且恢复失败，跳过拍照")

            tmp_dir = os.path.join(logger.log_dir() or "logs", "photos")
            os.makedirs(tmp_dir, exist_ok=True)

        results = []
        for photo_params in param_list:
            results.append(self._test_one(ctx, console, ftp, photo_params,
                                          settle, cap_timeout, min_kb_by_kind, tmp_dir,
                                          ftp_download))
        return results

    def _test_one(self, ctx, console, ftp, photo_params, settle, cap_timeout, min_kb_by_kind,
                  tmp_dir, ftp_download=True):
        # photo_params 为已校验的 PhotoParams（ADR-018）；key 无空格，直接用作报告名/目录名。
        mode = photo_params.key
        name = f"photo[{mode}]"
        timer = Timer().start()
        logger.step(f"  拍照测试: 模式 {mode}")

        # 1. 切模式（命令与判据均来自 drivers/photo_commands.py，ADR-011）
        r = console.exec_sync(photo_params.command,
                              timeout=commands.PHOTO_SET_TIMEOUT)
        if not r.success:
            return self._mk(name, "FAIL", f"设置模式 {mode} 失败", r.clean, timer)
        if settle > 0:
            time.sleep(settle)

        # 2. 拍照 + 等保存完成。
        # 拍照命令输出海量摄像头初始化日志，会打乱哨兵定界，故用 exec_async
        # （发命令后直接等正则，不依赖哨兵）。
        # ★ 主判据：Capture completed successfully.（相机日志全部打印完的完成标志）。
        #   不能用 Save Photo Successful：它出现早，此时日志未打印完、路径还可能被
        #   串口分块截断（实测出现 "Save Photo Successful: /e" 的截断），提前发下一条
        #   命令会打断相机流程造成错位。
        r = console.exec_async(commands.PHOTO_CAPTURE_COMMAND,
                               expect=commands.PHOTO_CAPTURE_EXPECT,
                               result_timeout=commands.PHOTO_CAPTURE_TIMEOUT)
        if not r.success:
            return self._mk(name, "FAIL", "拍照未完成保存", r.clean[-300:], timer)

        # 2.1 拍照时间异常检测（只观测、不改判据，Q4；详见 _check_photo_time）。
        #     每次拍照后解析本次输出（r.clean），成功路径的每条 detail 都带上它，
        #     否则告警会随 return 路径丢失。开关关闭 / 关键字缺失 → 返回 ""。
        time_note = self._check_photo_time(r.clean)

        # 3. 从累积缓冲扫描保存目录（如 /emmc/PIC/20260812_104009_9606/）。
        #    不能依赖 Save Photo Successful 行的捕获组——板端打印路径本身会分块截断；
        #    等 Capture completed successfully. 后整条路径已在 r.clean 中拼接完整，
        #    按 /emmc/PIC/<时间戳>/ 目录结构扫描才可靠。
        m2 = re.search(rf"{re.escape(commands._PIC_DIR)}/[^\s/]+/", r.clean)
        save_dir = m2.group(0).rstrip("/") if m2 else ""
        msg_base = f"拍照成功，保存到 {save_dir}"

        # 4. 无下载分支（ftp_download=false）：Capture completed successfully. 即 PASS，
        #    不做 JPEG 头/大小校验；存盘路径仅作落盘证据展示。
        if not ftp_download:
            msg = f"拍照成功，保存到 {save_dir}" if save_dir else "拍照成功（未扫到存盘路径）"
            return self._mk(name, "PASS", msg, r.clean[-200:], timer, extra=time_note)

        # 5. FTP 下载验证（辅助；FTP 在拍照后大概率崩，强制重连）
        from .ftp import ensure_ftp
        ftp2 = ensure_ftp(ctx, console, force=True)
        if ftp2 is None or not save_dir:
            return self._mk(name, "PASS", f"{msg_base}（FTP 验证跳过）", r.clean[-200:], timer,
                            extra=time_note)

        new_dir = save_dir.rsplit("/", 1)[-1]
        jpgs = self._list_jpgs(ftp2, save_dir)
        if not jpgs:
            # 再等一会重试一次
            time.sleep(1.5)
            jpgs = self._list_jpgs(ftp2, save_dir)
        if not jpgs:
            return self._mk(name, "PASS", f"{msg_base}（未列出 jpg 辅助验证）", r.clean[-200:], timer,
                            extra=time_note)

        # 下载整个时间戳目录下的全部 jpg（不只第一张）。
        # 本地建子目录 {mode}_{new_dir}/：mode 为 PhotoParams.key（无空格，如 single-12m），
        # 天然可作目录名，无需再 sanitize（ADR-018）。
        dl_dir = os.path.join(tmp_dir, f"{mode}_{new_dir}")
        os.makedirs(dl_dir, exist_ok=True)

        # 辅助判据：FTP 下载失败降级不判 FAIL（test_strategy 红线）；
        # 但「已成功下载的 jpg」逐张 JPEG 头+大小校验，任一失败判 FAIL
        # （与历史单张语义一致，只是覆盖范围从第一张扩展到全部）。
        downloaded = []         # 成功下载且校验通过的本地路径
        verify_failed = None    # (jpg, vmsg)：第一张已下载但校验失败的
        for jpg, size in jpgs:
            remote = f"{save_dir}/{jpg}"
            local = os.path.join(dl_dir, jpg)
            # download() 内部每次 connect() 重建连接，循环下载多张安全；
            # size 来自上面 _list_jpgs 的 LIST 结果，传 size_hint 免掉每张再 LIST 一次。
            if not ftp2.download(remote, local, timeout=30, retries=2, size_hint=size):
                continue   # 单张下载失败：辅助降级，继续下一张
            ok, vmsg = self._verify_image(local, _classify_image(jpg), min_kb_by_kind)
            if ok:
                downloaded.append(local)
            elif verify_failed is None:
                verify_failed = (jpg, vmsg)

        if not downloaded and verify_failed is None:
            # 一张都没下载成功 → 辅助降级 PASS（保持现状「下载验证失败」语义）
            return self._mk(name, "PASS", f"{msg_base}（下载验证失败）", r.clean[-200:], timer,
                            extra=time_note)

        if verify_failed is not None:
            # 存在已下载但校验失败的图片 → FAIL（与现状单张语义一致）
            jpg, vmsg = verify_failed
            return self._mk(name, "FAIL", f"{vmsg} | {msg_base} | {jpg} 校验失败",
                            f"含 {len(jpgs)} 张图片，已下载 {len(downloaded)} 张", timer,
                            extra=time_note)

        # 全部下载成功且校验通过 → PASS，message 含本地目录便于用户找到照片
        msg = (f"全部 {len(downloaded)} 张图片校验通过 | {msg_base} | "
               f"已下载到 {dl_dir}/")
        return self._mk(name, "PASS", msg, f"含 {len(jpgs)} 张图片", timer, extra=time_note)

    def _list_pic_dirs(self, ftp):
        """列 /emmc/PIC 下的时间戳目录（仅目录名）。"""
        try:
            # list_dir 返回所有项；用 list_files_detail 区分文件/目录较繁琐，
            # 这里用 _list_entries 直接取目录项
            entries = ftp._list_entries(commands._PIC_DIR)
            return [name for name, is_dir, _ in entries if is_dir]
        except Exception:
            return []

    def _list_jpgs(self, ftp, dir_path):
        """列指定目录图片，返回 ``[(name, size), ...]``（.jpg / .heic / .heif）。

        size 供 ``download(size_hint=...)`` 复用，避免每个文件再 LIST 一次父目录。
        heif 拍照固件产出 .heic（日志 `...heic saved` / `Save Heif Successful`），
        若只认 .jpg 会漏掉 heif 模式产物，导致「未列出 jpg 辅助验证」降级 PASS。

        固件缩略图 `*_thum.jpg` 也在此列出（仍下载留证 + 校验），但其大小阈值
        在 ``_verify_image`` 中按产物类型单独取（BUG-008）。
        """
        try:
            return [(n, sz) for n, sz in ftp.list_files_detail(dir_path)
                    if n.lower().endswith((".jpg", ".heic", ".heif"))]
        except Exception:
            return []

    def _wait_new_dir(self, ftp, before, timeout):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            now = set(self._list_pic_dirs(ftp))
            new = now - before
            if new:
                return next(iter(new))
            time.sleep(0.5)
        return None

    def _verify_image(self, local, kind, min_kb_by_kind):
        """按产物类型取阈值校验已下载图片：先大小，再格式头。

        Args:
            local: 本地文件路径。
            kind: ``main`` / ``thumbnail`` / ``heif``（见 ``_classify_image``）。
            min_kb_by_kind: {kind: 最小 KB} 阈值表。

        Returns:
            (ok, msg)。PASS/FAIL 语义不变：已下载且校验失败 → FAIL。
        """
        min_kb = min_kb_by_kind[kind]
        size = os.path.getsize(local)
        if size < min_kb * 1024:
            return False, f"文件过小 {size}B < {min_kb}KB（{_KIND_LABELS[kind]}）"
        with open(local, "rb") as f:
            head = f.read(12)
        if kind == _KIND_HEIF:
            # HEIF（ISO BMFF）：前 4 字节 box size + 随后 4 字节 "ftyp"。
            if head[4:8] != _HEIF_FTYP:
                return False, f"HEIF 头校验失败 {head[:8]!r}（{_KIND_LABELS[kind]}）"
            return True, f"HEIF OK {size//1024}KB（{_KIND_LABELS[kind]}）"
        # 主图与缩略图都是 JPEG
        if head[:3] != _JPEG_MAGIC:
            return False, f"JPEG 头校验失败 {head!r}（{_KIND_LABELS[kind]}）"
        return True, f"JPEG OK {size//1024}KB（{_KIND_LABELS[kind]}）"

    def _check_photo_time(self, clean: str) -> str:
        """从本次拍照输出解析固件时间戳/帧计数并判断耗时是否异常。

        只观测、不改判据（Q4）——异常仅作为额外 detail 行(带 ⚠)返回，
        **不影响 photo 的 PASS/FAIL**。开关关闭 / 关键字缺失 → 返回 ""（仅 warn 留痕）。

        Returns:
            要追加到 detail 的一行（正常 `拍照耗时: …` / 异常 `⚠ 耗时异常: …`）；
            不适用时返回 ""。
        """
        if not self.config.get("photo_time_check", commands.PHOTO_TIME_CHECK_DEFAULT):
            return ""
        factor = float(self.config.get("photo_time_factor", commands.PHOTO_TIME_FACTOR_DEFAULT))
        frame_ms = float(self.config.get("photo_frame_ms", commands.PHOTO_FRAME_MS_DEFAULT))

        # sysOut 起点 / 收敛帧数 / 主图张数 本窗各恒 1 条 → search；
        # 编码完成时间恒取**末条**缩略图那条（缩略图 N=1）→ findall 取最后一个
        # （否则单主图模式会误取主图那条，见需求 §3.4-④）。正则均来自
        # drivers/photo_commands.py（ADR-011，业务层不内联协议串）。
        m_strm = re.search(commands.PHOTO_STRM_ON_RE, clean)
        m_conv = re.search(commands.PHOTO_SNAP_CONV_RE, clean)
        m_num = re.search(commands.PHOTO_FRAME_TOTAL_RE, clean)
        m_encs = re.findall(commands.PHOTO_ENC_DONE_RE, clean)
        if not (m_strm and m_conv and m_num and m_encs):
            logger.warn(f"  拍照时间检测：关键字缺失，跳过（strmOn={bool(m_strm)} "
                        f"conv={bool(m_conv)} num={bool(m_num)} encDone={len(m_encs)}）")
            return ""
        strm_on = int(m_strm.group(1))
        conv = int(m_conv.group(1))
        frame_n = int(m_num.group(1))
        enc_done = int(m_encs[-1])                                  # 末条编码完成时间
        actual_us = enc_done - strm_on
        theory_us = (conv + frame_n) * factor * frame_ms * 1000
        ratio = actual_us / theory_us if theory_us else 0.0
        note = f"拍照耗时 {actual_us/1000:.1f}ms / 理论 {theory_us/1000:.1f}ms (比值 {ratio:.2f})"
        return ("⚠ 耗时异常: " + note) if actual_us > theory_us else ("拍照耗时: " + note)

    def _mk(self, name, status, msg, detail, timer, extra=""):
        if extra:
            detail = "\n".join(x for x in (detail, extra) if x)
        res = TestResult(name=name, module="photo", status=status,
                         message=msg, detail=detail, elapsed_ms=timer.elapsed_ms())
        return res
