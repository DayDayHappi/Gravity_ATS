# Code Agent 任务单：photo 拍照时间异常检测

> 由 **Document Agent** 出具，交 **Code Agent** 执行。
> **状态：已定型，可实施**。全部口径已由用户于 2026-12-22 拍板（Q1~Q8），详见需求文档
> [新增需求_photo拍照时间检测.md](新增需求_photo拍照时间检测.md)（含真机取证 §3.4）。
> 变更级别：**Level 1**（模块内部新增辅助判据；**无需新 ADR**）。
> 相关约定：[ADR-011 串口协议集中化](../../02_design/decision_record/ADR-011-串口协议集中化.md)（正则/系数进 `*_commands.py` 唯一来源）、[ADR-007 模块红线](../../02_design/decision_record/ADR-007-模块红线.md)。
> 作用分支：`apoll_vx100_utest`（或按当前活跃分支）。
> 需求来源：用户 2026-12-22（附真实串口日志 + 公式 + 判据）+ 一轮 stress 真机取证。

---

## 1. 目标（一句话）

在**每次拍照成功**后，从本次拍照的串口输出（模块已有的 `r.clean`）解析固件时间戳与帧计数，
按公式判断「拍照耗时是否异常」；**异常只记录、不改判据**（不改 photo 的 PASS/FAIL）。

## 2. 全部已定案口径（Q1~Q8，逐条照做）

| # | 口径 | 结论 |
|---|---|---|
| Q1 | `frame_num`（拍照张数） | 取 **主图张数** = `Capture Stop Success: total frames = N`（**不是** `frame num=1`）|
| Q2 | `encDone`（编码完成时间戳） | 恒锁 `lastPIC1`，且取**末条**（= 缩略图编码完成；无缩略图时为那条唯一的）|
| Q3 | 多命中 | `SnapStream E`/`strmOn` 恒 1 条/拍；`lastPIC1` 最多 2 条 → **取末条** |
| Q4 | 异常语义 | **只打印、不改判据**：异常仅追加 `TestResult.detail`（告警），**不影响 PASS/FAIL** |
| Q5 | 开关 | 写为**配置开关**（`photo_time_check`），**默认开启** |
| Q6 | 系数 | **不写死、可配置**：`1.3`/`33` 走 yaml（默认即此值），代码只放缺省常量 |
| Q7 | 校准 | 定案口径下正常拍照比值 0.78~0.98（<1，不判超时）→ 不误判 |
| Q8 | `strmOn` 窗口 | 取**本窗**那条（板子时钟已核实其数值属本次拍照；无需特殊处理）|

### 公式

```text
actual_us = encDone - strmOn
theory_us = (frame_conv + frame_num) * factor * frame_ms * 1000     # factor 默认1.3, frame_ms 默认33
异常条件  = actual_us > theory_us
```

### 取值定义（务必与真机日志对齐，见需求文档 §3.4）

| 变量 | 来源（本次拍照窗口内） | 说明 |
|---|---|---|
| `strmOn` | `[cap][perf] strmOn@<us>` | 本窗**唯一**；是本次出流起点（值属本次，行打印位置靠后但值正确）|
| `frame_conv` | `SnapStream E @ frm<N>` | 收敛帧数；本窗唯一 |
| `frame_num` | `Capture Stop Success: total frames = <N>` | **主图张数** |
| `encDone` | `[JPEG] lastPIC1 encDone@<us>` 的**最后一条** | 缩略图编码完成（无缩略图时为唯一那条）|

---

## 3. 精确改动锚点

### 3.1 `ATS/drivers/photo_commands.py`（协议/正则/缺省系数唯一来源，ADR-011）

新增（**只存常量，不写解析逻辑**）：

```python
# 拍照时间异常检测——关键字正则（唯一来源，业务层不内联）
# 注意：串口分块可能把 "@" 与数字切到两行 → 用 @\s*(\d+) 容忍跨行
PHOTO_STRM_ON_RE     = r"\[cap\]\[perf\]\s+strmOn@\s*(\d+)"
PHOTO_SNAP_CONV_RE   = r"SnapStream E @ frm(\d+)"
PHOTO_FRAME_TOTAL_RE = r"Capture Stop Success: total frames = (\d+)"
PHOTO_ENC_DONE_RE    = r"\[JPEG\]\s+lastPIC1\s+encDone@\s*(\d+)"

# 缺省系数（Q6：可配置；代码只放缺省值，实际由 photo.yaml 覆盖）
PHOTO_TIME_CHECK_DEFAULT  = True
PHOTO_TIME_FACTOR_DEFAULT = 1.3    # 理论时间余量系数
PHOTO_FRAME_MS_DEFAULT    = 33     # 每帧≈33ms（约 30fps）
```

- **`encDone` 取末条**：用 `findall` 后取**最后一个**匹配（不要只用 `search` 取首个，否则 `single-1080p`/`single-12m` 会误取主图那条）。
- **`strmOn` 取本窗唯一**：`search`（本窗恒 1 条）。
- 判据逻辑（解析+公式+比较）**不放进** `photo_commands.py`（ADR-011「判据逻辑不迁」），放模块。

### 3.2 `ATS/modules/photo.py`

**落点**：`_test_one()` 中，主判据 `Capture completed successfully.` 命中（`r.success`）**之后**
（即现有 `r = console.exec_async(...)` + `if not r.success: ...` 之后，路径扫描/下载之前）。

新增一个内部方法（示意，实现细节 Code Agent 可微调，但须满足 Q1~Q8）：

```python
def _check_photo_time(self, clean: str) -> str:
    """从本次拍照输出解析并判断耗时；返回要追加到 detail 的一行（异常带 ⚠）。

    只观测、不改判据（Q4）。开关关闭 / 关键字缺失 → 返回 ""（不判 FAIL，仅 warn 留痕）。
    """
    if not self.config.get("photo_time_check", commands.PHOTO_TIME_CHECK_DEFAULT):
        return ""
    factor   = float(self.config.get("photo_time_factor", commands.PHOTO_TIME_FACTOR_DEFAULT))
    frame_ms = float(self.config.get("photo_frame_ms",    commands.PHOTO_FRAME_MS_DEFAULT))

    m_strm = re.search(commands.PHOTO_STRM_ON_RE, clean)
    m_conv = re.search(commands.PHOTO_SNAP_CONV_RE, clean)
    m_num  = re.search(commands.PHOTO_FRAME_TOTAL_RE, clean)
    m_encs = re.findall(commands.PHOTO_ENC_DONE_RE, clean)      # 取末条
    if not (m_strm and m_conv and m_num and m_encs):
        logger.warn(f"  拍照时间检测：关键字缺失，跳过（strmOn={bool(m_strm)} "
                    f"conv={bool(m_conv)} num={bool(m_num)} encDone={len(m_encs)}）")
        return ""
    strm_on = int(m_strm.group(1))
    conv    = int(m_conv.group(1))
    frame_n = int(m_num.group(1))
    enc_done = int(m_encs[-1])                                  # 末条 lastPIC1
    actual_us = enc_done - strm_on
    theory_us = (conv + frame_n) * factor * frame_ms * 1000
    note = f"拍照耗时 {actual_us/1000:.1f}ms / 理论 {theory_us/1000:.1f}ms (比值 {actual_us/theory_us:.2f})"
    return ("⚠ 耗时异常: " + note) if actual_us > theory_us else ("拍照耗时: " + note)
```

**把 `note` 并入该次拍照结果**（关键：`_test_one` 有多个 return 路径，**成功后的每个 `_mk` 调用都必须带上它**，否则告警会丢）：

- 推荐实现：给 `_mk` 增加可选参数 `extra: str = ""`，在 `_mk` 内
  `detail = "\n".join(x for x in (detail, extra) if x)`；然后把**成功分支**的各 `_mk` 调用补 `extra=time_note`。
  - 需补 `extra` 的 return（均在 `r.success` 之后）：① 无下载 PASS 分支；② FTP 验证跳过 PASS；③ 未列出 jpg PASS；④ 下载验证失败降级 PASS；⑤ 校验失败 FAIL；⑥ 全部通过 PASS。
  - **不补**的 return：`cam_set` 失败（未拍照）、主判据「拍照未完成保存」失败（无成功拍照输出，无从检测；跳过即可）。
- 等价可接受方式：在 `_test_one` 内用局部变量/实例字段承载 `time_note`，只要**保证上述成功分支的 detail 都带它**、且**每次 `_test_one` 开头重置**（模块会被同 task 多次调用，防残留）。

- ⚠ **`r.clean` 已是跨 chunk 拼接文本**：正则用 `@\s*(\d+)` 覆盖「`@` 与数字被切到两行」的情况（实测偶发）。

### 3.3 `ATS/config/modules/photo.yaml`

新增三键（Q5 开关 + Q6 系数）：

```yaml
# 拍照时间异常检测（ADR-011 可选能力：默认开、只打印不改判据）
photo_time_check: true       # false = 不做拍照时间检测
photo_time_factor: 1.3       # 理论时间余量系数
photo_frame_ms: 33           # 每帧≈33ms（约 30fps）
```

- 未配置时用代码缺省（默认开 / 1.3 / 33）→ 与未加该能力前**行为一致**（除成功路径多一行 detail）。

### 3.4 `tests/test_photo_time_check.py`（新增，离线回放）

用需求文档 §3.4 的**真实日志片段**构造 `clean` 文本，断言：

1. 正常样本（如 `20261222_110847` 的 `hdr-12m`：`conv=35, frame_num=6, strmOn=74711648, encDone(末)=76443768`）→ **不判异常**（`actual < theory`）、note 无 ⚠；
2. 异常样本（用户示例：`encDone@163124133, strmOn@154618186, conv=21, frame_num=1`）→ note **带 ⚠ 耗时异常**；
3. **取末条 `lastPIC1`**：构造含 `lastPIC1`×2（主图+缩略图）的文本，断言用的是末条值；
4. **`frame_num` 取 `total frames`**：构造含 `frame num=8` 与 `total frames = 8` 的文本，断言用的是 `total frames` 的值；
5. 开关关闭（`photo_time_check: false`）→ 返回 `""`；
6. 关键字缺失 → 返回 `""` 且**不判 FAIL**（仅 warn）；
7. 系数从配置生效（改 `photo_time_factor` 会改变理论值/异常判定）。

> 断言用**字符串包含**（不硬编码动态耗费值），注意 `r.clean` 里 `strmOn@` 可能跨行。

---

## 4. 验收标准

### 离线

1. `python -m unittest discover -s tests` 全过（含新增 `test_photo_time_check.py`）。
2. `python -m ATS.main --scenario stress --dry-run`（及 normal/photo_only）exit 0。
3. `grep -rn "strmOn@\|lastPIC\|total frames" ATS/modules` → **0 命中**（协议正则只在 `photo_commands.py`，业务层未内联，ADR-011）。
4. `photo_time_check: false` 时与现状等价（无新增 detail 行）。

### 真机（必须回填原始片段）

1. 正常拍照（多 mode × size，含 hdr/mfnr/auto 多图）→ photo PASS 且**无 ⚠ 耗时异常**，report detail 可见每次拍照耗时（≈1.0~1.8s / 理论值 / 比值 <1）。
2. **异常样本**（如触发到用户示例那种 8s 级）→ photo **仍 PASS/FAIL 由原判据决定**，detail 出现 **⚠ 耗时异常**。
3. 确认 report 中 detail 文案可读（含 actual/theory/比值）。

---

## 5. 明确不做（红线）

- ❌ **不改 photo 主判据链路**：命令、`PHOTO_CAPTURE_EXPECT`、超时、下载/校验逻辑零改动；耗时异常**绝不**改 PASS/FAIL（Q4）。
- ❌ **不动 `photo_modes` / `num` 语义**（ADR-018 未完成项，工作区仍有漂移）；本任务只加时间检测，与 ADR-018 解耦。
- ❌ 不在 `modules/photo.py` 内联 `strmOn@…`/`lastPIC…` 等协议串（进 `photo_commands.py`，ADR-011）。
- ❌ 不新增串口命令、不加 listener、不写 `for` 循环（ADR-007）。
- ❌ 不改 `core/`（`serial_console.py`/`result.py`/`runner.py`/`scenario_manager.py`）。
- ❌ 不修改 `docs/01_architecture/`、`02_design/`、`05_handoff/`、`docs/03_development/archive/`（Document Agent 负责同步；本任务单本身除外）。

---

## 6. 交付要求（Code Agent 的文档义务）

1. 新建 `docs/03_development/devlog/<YYYYMMDD>_<HHMM>_photo拍照时间检测.md`，含：
   Change / Files / Reason / Verification（**离线结果 + 真机原始片段与试算值**）/ Known limitation。
2. 在 `docs/03_development/devlog/README.md` 索引追加一行。
3. devlog 中列出**最终生效的 4 条正则**、**缺省系数**、**真机每拍耗时样本**、**正常/异常两类结果**。
4. 真机若发现口径不符（如某 size 无 `SnapStream E` / 多 `lastPIC1` 异常），**先回报原始日志再定**，不要自行凑判据。

---

## 7. 完成后 Document Agent 的同步范围（不在本任务内）

- `01_architecture/module_design.md`（photo 小节补「拍照时间异常检测」判据描述）；
- `05_handoff/current_status.md` / `next_step.md`（状态推进）；
- 需求文档 `新增需求_photo拍照时间检测.md` 标注「已实施」。
