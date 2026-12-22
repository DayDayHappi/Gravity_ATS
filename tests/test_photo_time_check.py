"""photo 拍照时间异常检测的离线回放单测（Level 1，无 ADR）。

锁定 `modules/photo.py::_check_photo_time` 的解析口径与公式（用户 2026-12-22 定案，
详见 docs/03_development/archive/新增需求_photo拍照时间检测.md §3.4）：

- 4 个关键字的来源与正则（`strmOn` / `SnapStream E` / `total frames` / 末条 `lastPIC1`）；
- `frame_num` 取**主图张数**（`total frames`），**不是** `frame num=N`；
- `encDone` 取**末条** `lastPIC1`（缩略图编码完成；无缩略图时为该唯一条）；
- `actual_us > theory_us` → 告警行带 ⚠；否则正常行；
- 开关关闭 / 关键字缺失 → 返回 ""（仅 warn，不判 FAIL）；
- 系数（`photo_time_factor` / `photo_frame_ms`）从配置生效。

断言用**字符串包含**（不硬编码动态耗费值），并覆盖 `strmOn@` 跨行分块。
"""
import unittest

from ATS.drivers import photo_commands as commands
from ATS.modules.photo import PhotoModule


def _clean(strm_on, conv, frame_num, enc_vals, *, total_frames=True,
           frame_num_line=None, split_strm=False):
    """按真机日志形态拼一段本次拍照窗口的 `clean` 文本。

    Args:
        strm_on: `strmOn`（us）。
        conv: `SnapStream E @ frmN` 的 N。
        frame_num: 主图张数（写入 `Capture Stop Success: total frames`）。
        enc_vals: `lastPIC1 encDone` 的值列表（可多条 → 验末条）。
        total_frames: True 写 `total frames = <frame_num>`；False 则写 `frame num=`。
        frame_num_line: 额外插入的 `frame num=<n>` 行（干扰项）。
        split_strm: True 模拟 `strmOn@` 与数字被切到两行。
    """
    strm_line = ("[cap][perf] strmOn@\n    " + str(strm_on)
                 if split_strm else f"[cap][perf] strmOn@{strm_on}")
    lines = [strm_line, f"SnapStream E @ frm{conv}!"]
    if total_frames:
        lines.append(f"Capture Stop Success: total frames = {frame_num}")
    else:
        lines.append(f"frame num={frame_num}, pre frame=1950321 Bytes")
    if frame_num_line is not None:
        lines.append(f"frame num={frame_num_line}, pre frame=8388608 Bytes")
    for v in enc_vals:
        lines.append(f"[JPEG] lastPIC1 encDone@{v}")
    lines.append("... Save Photo Successful: /emmc/PIC/20260101_000432_2143/")
    lines.append("... Capture completed successfully.")
    return "\n".join(lines)


def _note_ms(note):
    """从 note 里抠出 `…ms / 理论 …ms` 两个数值（ms），返回 (actual, theory)。

    仅用于把「构造值」换算出的期望值与 note 对齐，避免硬编码 magic number。
    """
    import re
    m = re.search(r"拍照耗时 (\d+\.\d)ms / 理论 (\d+\.\d)ms", note)
    return float(m.group(1)), float(m.group(2))


class PhotoTimeCheckTest(unittest.TestCase):

    def setUp(self):
        self._module = PhotoModule({})

    def _check(self, clean, config=None):
        if config is not None:
            self._module = PhotoModule(config)
        return self._module._check_photo_time(clean)

    # 1) 正常样本（真机 20261222_110847 hdr-12m 口径）→ 不判异常、无 ⚠
    def test_normal_sample_no_warning(self):
        clean = _clean(strm_on=74711648, conv=35, frame_num=6,
                       enc_vals=[76443768])
        note = self._check(clean)
        self.assertNotIn("⚠", note)
        self.assertIn("拍照耗时:", note)
        # 试算：actual=1732120us(1732.1ms) < theory=(35+6)*1.3*33*1000=1758900us(1758.9ms)
        actual_ms, theory_ms = _note_ms(note)
        self.assertLess(actual_ms, theory_ms)

    # 2) 异常样本（用户示例）→ note 带 ⚠ 耗时异常
    def test_anomaly_sample_warns(self):
        clean = _clean(strm_on=154618186, conv=21, frame_num=1,
                       enc_vals=[163124133])
        note = self._check(clean)
        self.assertIn("⚠", note)
        self.assertIn("耗时异常", note)
        # actual = 8505947us(8505.9ms) > theory = (21+1)*1.3*33*1000 = 943800us(943.8ms)
        actual_ms, theory_ms = _note_ms(note)
        self.assertGreater(actual_ms, theory_ms)

    # 3) encDone 取末条 lastPIC1（主图 + 缩略图两段）
    def test_enc_done_uses_last_lastpic1(self):
        # 首条若被误用：actual=1000000000-999000000=1000000us(1000ms, 正常)；
        # 末条才是正确值：actual=1005000000-999000000=6000000us(6000ms → 异常)。
        clean = _clean(strm_on=999000000, conv=20, frame_num=2,
                       enc_vals=[1000000000, 1005000000])
        note = self._check(clean)
        self.assertIn("⚠", note)  # 只有取末条才会判异常
        actual_ms, _ = _note_ms(note)
        self.assertEqual(actual_ms, (1005000000 - 999000000) / 1000)

    # 4) frame_num 取 total frames（主图张数），而非 frame num=N
    def test_frame_num_uses_total_frames(self):
        # 干扰项 frame num=8 若被误用 → theory=(20+8)*42.9ms=1201.2ms；
        # 正确取 total frames=3 → theory=(20+3)*42.9ms=986.7ms。
        clean = _clean(strm_on=500000000, conv=20, frame_num=3,
                       enc_vals=[501000000], frame_num_line=8)
        note = self._check(clean)
        _, theory_ms = _note_ms(note)
        expected = (20 + 3) * 1.3 * 33
        self.assertEqual(theory_ms, expected)

    # 4b) 无 total frames 行（仅 frame num）→ 关键字缺失、跳过
    def test_missing_total_frames_skips(self):
        clean = _clean(strm_on=500000000, conv=20, frame_num=3,
                       enc_vals=[501000000], total_frames=False)
        # 仅 frame num 时补齐了 total frames 之外的所有关键字，但由于
        # PHOTO_FRAME_TOTAL_RE 不匹配 → 应判缺失、返回 ""。
        # 注意 _clean(total_frames=False) 仍写入 frame_num，故这里额外剥离。
        clean_without_total = clean.replace("frame num=3, pre frame=1950321 Bytes", "")
        self.assertEqual(self._check(clean_without_total), "")

    # 5) 开关关闭 → 返回 ""
    def test_switch_off_returns_empty(self):
        clean = _clean(strm_on=154618186, conv=21, frame_num=1,
                       enc_vals=[163124133])
        note = self._check(clean, config={"photo_time_check": False})
        self.assertEqual(note, "")

    # 6) 关键字缺失 → 返回 ""（不判 FAIL，仅 warn）
    def test_missing_keyword_returns_empty(self):
        # 缺 strmOn（只保留其它三关键字）
        clean = "\n".join([
            "SnapStream E @ frm21!",
            "Capture Stop Success: total frames = 1",
            "[JPEG] lastPIC1 encDone@163124133",
            "Capture completed successfully.",
        ])
        self.assertEqual(self._check(clean), "")

    # 7) 系数从配置生效（改 photo_time_factor 改变理论值/异常判定）
    def test_factor_from_config(self):
        # 同一段样本，默认 factor=1.3 判正常；factor 调小到 0.5 → 判异常。
        clean = _clean(strm_on=74711648, conv=35, frame_num=6,
                       enc_vals=[76443768])
        note_default = self._check(clean)
        self.assertNotIn("⚠", note_default)
        note_lo = self._check(clean, config={"photo_time_factor": 0.5})
        self.assertIn("⚠", note_lo)
        _, theory_default = _note_ms(note_default)
        _, theory_lo = _note_ms(note_lo)
        self.assertLess(theory_lo, theory_default)

    # 7b) frame_ms 从配置生效
    def test_frame_ms_from_config(self):
        clean = _clean(strm_on=74711648, conv=35, frame_num=6,
                       enc_vals=[76443768])
        note = self._check(clean, config={"photo_frame_ms": 10})
        _, theory_ms = _note_ms(note)
        self.assertEqual(theory_ms, (35 + 6) * 1.3 * 10)

    # 8) strmOn@ 与数字被切到两行 → 跨行容忍
    def test_strm_on_split_across_lines(self):
        clean = _clean(strm_on=154618186, conv=21, frame_num=1,
                       enc_vals=[163124133], split_strm=True)
        note = self._check(clean)
        self.assertIn("⚠", note)

    # 9) 缺省常量与配置键名对齐
    def test_defaults_align(self):
        self.assertTrue(commands.PHOTO_TIME_CHECK_DEFAULT)
        self.assertEqual(commands.PHOTO_TIME_FACTOR_DEFAULT, 1.3)
        self.assertEqual(commands.PHOTO_FRAME_MS_DEFAULT, 33)


if __name__ == "__main__":
    unittest.main()
