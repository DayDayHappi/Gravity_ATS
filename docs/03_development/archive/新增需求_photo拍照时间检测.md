# 新增需求：photo 拍照时间异常检测（固件日志时间戳解析）

> 状态：**需求整理 + 影响评估**（Document Agent，2026-12-22）。待人工确认 §5 TODO-CONFIRM，再由 Code Agent 实施。
> **实施状态（2026-12-22）**：✅ 已实施（Code Agent，devlog `20261222_1401`），离线 11 测 OK + 真机回放 40 拍正常；**真机实时验证待跑**。
> **⚠ 真机验收悬而未决**：见 §5.1 / devlog Known limitation。
> 角色边界：本文档属 `docs/03_development/archive/`（需求规格），**非**架构文档。Code Agent 只实现
> `ATS/drivers/` + `ATS/modules/` + `ATS/config/` + `docs/03_development/devlog/`；**不改 core、不改 `01_architecture/`/`02_design/`/`05_handoff/`**。
> 需求来源：用户 2026-12-22（附真实串口日志 + 明确关键字/公式/判据）。

---

## 0. 评审结论（先读这里）

- **架构影响：无**。本需求是在 `photo` 模块内部**新增一条辅助判据**（拍照耗时是否异常），
  不改变任何模块职责 / 边界 / 数据流 / 生命周期 / 系统边界。
- **不需要新 ADR**。理由：属模块内部判据变更（类比 BUG-008「photo 阈值分档」、ADR-014「检测串集中化」的落地形态），
  不触发 `agent-workflow.md` 的 ADR 五条（模块边界 / 数据流 / 生命周期 / 系统边界 / 新核心机制）。
- **须遵守既有约定**：
  - **ADR-011**：新增的**关键字 / 正则 / 系数 / 开关**等协议判据常量沉淀到 `ATS/drivers/photo_commands.py`（唯一来源），
    业务代码只 `import` 引用、**不得内联**；**计算型判据逻辑**（解析+公式+比较）不放进 `*_commands.py`（对齐 ADR-011「判据逻辑不迁」）。
  - **ADR-007 模块红线**：本次只是「一次拍照动作内部」的一次解析，**不是** `for` 循环重复；拍照次数仍由 Scenario `repeat` 驱动。
- **落点**（详见 §4）：`modules/photo.py::_test_one` 的**成功路径**（复用 `exec_async` 已收集的 `r.clean`，无需另发命令或加 listener）。

---

## 1. 目标

在每次拍照（`cam_run photo` → 主判据 `Capture completed successfully.`）的**成功路径上**，
额外做一次「拍照耗时是否异常」检测：从**本次拍照的串口输出**中提取固件时间戳与帧计数，
按公式计算理论耗时，实际耗时超出理论值即判异常。

---

## 2. 需求（用户 2026-12-22，逐条照录）

### 2.1 搜关键字取值

| 含义 | 搜索关键字 | 取值变量 | 建议正则（进 `photo_commands.py`） |
|---|---|---|---|
| JPEG 编码完成时间戳（us） | `lastPIC1 encDone` | `encDone` | `\[JPEG\]\s+lastPIC1\s+encDone@(\d+)` |
| 拍照出流起始时间戳（us） | `[cap][perf] strmOn` | `strmOn` | `\[cap\]\[perf\]\s+strmOn@(\d+)` |
| 收敛帧数 | `SnapStream E` | `frame_conv` | `SnapStream E @ frm(\d+)` |
| 拍照张数 | `frame num` | `frame_num` | `frame num=(\d+)` |

**取值口径（用户 2026-12-22 确认；⚠ 真机取证后 Q1/Q3 复议，见 §3.4 / §5）**：
- `encDone` **恒取 `lastPIC1`**（正则恒锁 `lastPIC1`，不认 `lastPIC6` 等其它 N）。
  - ⚠ 真机取证：`lastPIC1` 是**缩略图**编码完成时间，且最多 **2 条**（主图 N=1 时 + 缩略图）→ 须取**末条**（§3.4-④）。
- `frame_num` 取「其 N 与 `lastPICN` 的 N **一致**」的那条 `frame num`——因 `encDone` 锁 `lastPIC1`（N=1），
  故实际恒取 `frame num=1`（真实日志中另有 `frame num=6` 必须**忽略**）。
  - 实现建议：抓取全部 `frame num=(\d+)`，选数值 == `encDone` 的 `lastPICN` 的 N 的那条（N 恒为 1）。
  - ⚠ 真机取证：多图模式（hdr/mfnr/auto）下此口径**恒判异常**（§3.4-⑤）→ 复议中（§5-Q1）。

### 2.2 公式与判据（用户原话）

```text
理论时间 = (frame_conv + frame_num) * 1.3 * 33 ms
判断异常 = (encDone - strmOn) us > 理论时间
```

- 单位换算：`理论时间_us = (frame_conv + frame_num) * 1.3 * 33 * 1000`
- `1.3`、`33ms` 为系数常量（是否可配置见 §5-Q6）。

### 2.3 用户示例（判为异常）

```text
[JPEG] lastPIC1 encDone@163124133           => encDone   = 163124133 us
[cap][perf] strmOn@154618186  ... swchCost=0 => strmOn     = 154618186 us
SnapStream E @ frm21                         => frame_conv = 21
frame num=1                                  => frame_num  = 1
理论时间 = (21 + 1) * 1.3 * 33 ms = 943800 us
实际时间 = encDone - strmOn       = 8505947 us
实际 > 理论  ==>  判异常
```

---

## 3. 数据来源与证据

### 3.1 关键事实（已核实）

四个取值**全部落在 photo 模块同一次 `exec_async(PHOTO_CAPTURE_COMMAND, expect=PHOTO_CAPTURE_EXPECT)` 的 `r.clean` 缓冲内**——
`strmOn` / `SnapStream E` / `frame num` / `encDone` 均出现在 `Capture completed successfully.` **之前**，
无需另发命令或新增串口 listener。因此本次检测可在 `photo.py::_test_one` 成功分支**就地解析**。

### 3.2 用户提供的真实串口日志（dark 场景，本次捕获 6 帧）

```text
[cap][perf] strmOn@272239071  feSof~>10697 conv[feSof~>1143897 meSof~>1156198] swchCost=0
[fe0][_cpm_cb_jpegInfo_proc:967]SnapStream E @ frm37!
[fe0][_cpm_cb_jpegInfo_proc:975]SnapStream X @ frm43!
frame num=6, pre frame=1950321 Bytes
[JPEG] lastPIC6 encDone@273694981
frame num=1, pre frame=8388608 Bytes
[JPEG] lastPIC1 encDone@274033689
... Save Photo Successful: /emmc/PIC/20260101_000432_2143/
... Capture completed successfully.
```

**注意**：本段真实日志中部分关键字**出现两次或形态与示例不同**（`frame num` 有 `=6`/`=1` 两条；
`encDone` 有 `lastPIC6`/`lastPIC1` 两条；`SnapStream` 有 `E`/`X` 两类）。取值口径见 §5-Q1/Q2/Q3。

### 3.3 同一段日志按两种口径试算（说明歧义影响）

| 口径 | encDone | strmOn | frame_conv | frame_num | 理论时间(us) | 实际时间(us) | 判定 |
|---|---|---|---|---|---|---|---|
| 取 `lastPIC1` + `frame num=1` | 274033689 | 272239071 | 37 | 1 | 38*42.9*1000 = 1630200 | 1794618 | **异常** |
| 取 `lastPIC1` + `frame num=6` | 274033689 | 272239071 | 37 | 6 | 43*42.9*1000 = 1844700 | 1794618 | 正常 |

> 同一段（疑似正常的 dark）拍照，`frame_num` 取 `1` 还是 `6` **结论相反**。此歧义必须由人工拍板（§5-Q1）。

### 3.4 真机取证（2026-12-22，Document Agent 分析）

**取证样本**：`logs/stress/20261222/20261222_110847`（stress cycle 1，photo 8/8 PASS，含全部 size）
+ 交叉验证 `logs/stress/20261217/20261217_150648`（stress，32 拍）。

**① 关键字结构（每次拍照窗口内，窗口 = `TX> cam_run photo` → `Capture completed successfully.`）**

真实日志里**每次拍照存在两个 `frame num` / 两个 `lastPICN encDone`**，分属**主图**与**缩略图**两段：

```text
... SnapStream E @ frm37!              # 收敛帧（主图阶段）
... frame num=8, pre frame=...  Bytes  # 主图段
... SnapStream X @ frm45!
... [JPEG] lastPIC8 encDone@89151410   # 主图 JPEG 编码完成（N = 主图张数）
... Capture Stop Success: total frames = 8
[cap][perf] strmOn@087629032 ...      # 本次出流起点（数值属本次拍照，见 ③）
... frame num=1, pre frame=8388608     # 缩略图段（恒 =1）
... [JPEG] lastPIC1 encDone@89379786   # 缩略图 JPEG 编码完成（恒 lastPIC1）
... thumbnail saved / Save Photo Successful
... Capture completed successfully.
```

**关键**：`lastPIC1` 是**缩略图**的编码完成时间，恒为 1，与主图张数无关。
用户口径「`encDone` 锁 `lastPIC1`」= **测的是缩略图编码完成时刻**；`frame_conv`（`SnapStream E @ frmN`）来自**主图预热**。

**③ 关键事实——`strmOn` 数值属「本次」拍照窗口（用板子时钟核实）**

⚠ 本条**更正**本文档早期版本的错误推断（曾据「行打印在 `Capture Stop` 之后」误判 `strmOn` 属上一拍）。
以**板子时钟**（行内首个 `[N]` ms）核实：

| 拍 | `Capture Start`(ms) | `strmOn` 数值(ms) | Δ = strmOn − Start | 结论 |
|---|---|---|---|---|
| 20261222_110847 #1 | 74711 | 74711.648 | ≈0 | **本窗** |
| #5 | 115728 | 115842.456 | 114 | **本窗** |
| #6 | 122046 | 122156.927 | 111 | **本窗** |
| #8 | 135182 | 135287.200 | 105 | **本窗** |

- 所有拍照 `strmOn` 数值与**本次** `Capture Start` 相差 **≈0~117 ms**（且逐次一致）→ `strmOn` 就是**本次出流起点**，`encDone − strmOn` **即单次拍照出流→编码完成耗时**。✅
- 之所以它在日志里「打印位置」靠后：该 `[cap][perf]` 行是**本次拍照结束后的汇总打印**（值仍属本次）。**数值归属 ≠ 打印位置**——此前结论作废。
- 用户 §2.3 示例 `strmOn@154618186 → encDone@163124133` 差值 ≈ 8.5 s，即该次拍照**确为耗时异常**，示例无误。

**④ 关键事实 2 —— 所有 `lastPICN` 唯一；`lastPIC1` 含「主图/缩略图」两段，须取末条**

| size | 主图 N | 缩略图 | `lastPIC1` 条数 | `SnapStream E` 条数 |
|---|---|---|---|---|
| 4032×3024 (hdr/mfnr/auto，多图) | 6/8 | 有 | 1（仅缩略图） | 1 |
| 1920×1080 / single-12m / heif | 主图 N=1 | 有 | **2**（主图1 + 缩略图） | 1 |
| 1280×720 | 主图 N=1 | **无** | 1（主图） | 1 |

- **`SnapStream E` 恒 1 条/拍**（32 + 8 拍全部为 1）；`strmOn` 恒 1 条/拍 → **无「多命中」问题**。
- **`lastPIC1` 取「窗口内最后一条」**（= 缩略图编码完成）；无缩略图时（1280×720）该唯一条即主图。这样对两种情形都自洽。

**⑤ 关键事实 3 —— 修正口径后，单独 `frame_num=1` 对「多图模式」会误判；改用「主图张数」后全部自洽**

用户原口径理论值 `(conv + 1) * 42.9ms` 对多图模式（hdr/mfnr/auto，`conv` 偏大）**恒判异常**（photo 实际 PASS）。
改用 **`frame_num` = 主图张数**（即 `Capture Stop Success: total frames = N`）后，比值落回 <1（详见 ⑥ 表）→ 与「正常」一致。

**⑥ 本次压力测试「每次拍照耗时」实测（用户口径：`encDone`=末条 `lastPIC1`；`frame_num`=主图张数）**

`20261222_110847`（stress，8 拍全 size；photo 8/8 PASS）：

| # | size | 主图张数 | conv | 拍照耗时(ms) = encDone末−strmOn | 理论(ms) | 比值 | 判定 |
|---|---|---|---|---|---|---|---|
| 1 | 4032×3024 (hdr) | 6 | 35 | **1732.1** | 1758.9 | 0.98 | 正常 |
| 2 | 4032×3024 (mfnr) | 8 | 37 | **1750.8** | 1930.5 | 0.91 | 正常 |
| 3 | 4032×3024 (auto) | 8 | 37 | **1768.5** | 1930.5 | 0.92 | 正常 |
| 5 | 1280×720 | 1 | 32 | **1108.4** | 1415.7 | 0.78 | 正常 |
| 6 | 4032×3024 (single-12m) | 1 | 37 | **1414.0** | 1630.2 | 0.87 | 正常 |
| 8 | 4032×3024 (heif-3m) | 1 | 37 | **1399.6** | 1630.2 | 0.86 | 正常 |

> 该次 run 所有拍照耗时 **1.1 ~ 1.8 s**，均 **< 理论值**（比值 0.78 ~ 0.98）→ **全部「正常」**，与 photo 8/8 PASS 一致。✅

`20261217_150648`（stress 32 拍）：拍照耗时 **1.0 ~ 1.4 s**，比值 **0.78 ~ 0.90**（除取样/拼接噪声项）；**全部正常**。

**⑦ 结论（对 §5 的判定，2026-12-22）**

- **Q8 撤销**：`strmOn` 数值属**本次**窗口，无需改口径（早期推断错误，已更正）。
- **Q1 定案**：`frame_num` 取**主图张数**（`total frames`），非恒 1。
- **Q3 定案**：无多命中；`lastPIC1` 取**末条**。
- **Q7 通过**：按上述口径，正常拍照比值 0.78~0.98（<1），未见误判；需**真异常样本**（如用户示例 8.5 s）做正向验证。
- **超时样本**：交叉日志 `20261217` 有 2 拍（`single-1080p`）实测 **≈1386 s / 2435 s**（明显超时）——但经核查为**跨拍拼接噪声**（`strmOn` 为行内截断/错拍），非真实耗时；**真机判定须以完整窗口解析为准**。

---

## 4. 建议实现方案（Code Agent 参考，Level 1）

### 4.1 协议层 `ATS/drivers/photo_commands.py`（新增，唯一来源，ADR-011）

```python
# 拍照时间异常检测——关键字正则（唯一来源，业务层不内联）
PHOTO_ENC_DONE_RE  = r"\[JPEG\]\s+lastPIC1\s+encDone@(\d+)"        # 取末条（缩略图）
PHOTO_STRM_ON_RE   = r"\[cap\]\[perf\]\s+strmOn@(\d+)"             # 本窗唯一（注意跨行:数值可能另起行）
PHOTO_SNAP_CONV_RE = r"SnapStream E @ frm(\d+)"
PHOTO_FRAME_TOTAL_RE = r"Capture Stop Success: total frames = (\d+)"  # frame_num=主图张数
# 系数默认值（Q6 定案：可配置）——代码侧只放**缺省常量**，实际值由 photo.yaml 覆盖。
PHOTO_TIME_FACTOR_DEFAULT = 1.3    # 余量系数
PHOTO_FRAME_MS_DEFAULT    = 33     # 每帧≈33ms（约 30fps）
```

### 4.2 模块层 `ATS/modules/photo.py`

- 在 `_test_one` 的**成功分支**（主判据 `Capture completed successfully.` 命中后）插入一段解析：
  0. **先判开关**：`self.config.get("photo_time_check", True)` 为假 → 整段跳过（行为同现状）；为真才继续；
  1. 从 `r.clean` 提取 `strmOn`（本窗唯一）、`frame_conv`（`SnapStream E`）、`frame_num`（`total frames`=主图张数）、
     `encDone`（**末条 `lastPIC1`**）；
  2. 系数从配置读（默认见 §4.1 常量）：`factor = config.get("photo_time_factor", PHOTO_TIME_FACTOR_DEFAULT)`、
     `frame_ms = config.get("photo_frame_ms", PHOTO_FRAME_MS_DEFAULT)`；
  3. 任一关键字**缺失**时：仅 `logger.warn` 留痕、**不判 FAIL**（Q4「不改判据」），跳过本次检测；
  4. 计算 `actual_us = encDone - strmOn`、`theory_us = (frame_conv + frame_num) * factor * frame_ms * 1000`；
  5. `actual_us > theory_us` → **仅追加 `TestResult.detail`（告警文案，含 actual/theory/比值）**，**不改 PASS/FAIL**（Q4）。
- **不新增串口命令、不新增 listener、不写循环**。
- ⚠ **跨行分块**：`strmOn@` 与数字可能分处两行（实测 `strmOn@` + 换行 + 数字），
  `r.clean` 拼接后正则需容忍（用 `@\s*(\d+)` 或先拼接再匹配），编码完成时间同理由 _test_one 已有逻辑处理。

### 4.3 配置层 `ATS/config/modules/photo.yaml`

- **Q5 定案**（写为开关，默认开）：新增 `photo_time_check: true`（false=关闭、整段不执行，行为同现状）。
- **Q6 定案**（可配置）：新增 `photo_time_factor: 1.3`、`photo_frame_ms: 33`（缺省即 §4.1 常量值；改之只影响理论阈值，不动代码）。
- 未配置/关闭时行为与当前完全一致（对齐 ADR-011 增量语义/可选能力默认值）。

```yaml
# 拍照时间异常检测（ADR-011 可选能力：默认开、只打印不改判据）
photo_time_check: true       # false=不做拍照时间检测
photo_time_factor: 1.3       # 理论时间余量系数
photo_frame_ms: 33           # 每帧≈33ms（约 30fps）
```

### 4.4 测试 `tests/`

- 用 §3.2 真实日志片段做**离线回放单测**：验证正则提取、公式换算（us↔ms）、异常/正常两条分支。

---

## 5. TODO-CONFIRM（实施前必须人工拍板）

| # | 事项 | 状态 / 结论 |
|---|---|---|
| **Q1** | `frame_num` 取哪一条 `frame num`？ | ✅ **定案（用户 2026-12-22）**：改取**主图张数**（`Capture Stop Success: total frames = N`），**不是** `frame num=1`。真机验证：改用主图张数后多图模式不再误判（§3.4-⑤）。 |
| **Q2** | `encDone` 关键字是否锁 `lastPIC1`？ | ✅ **定案**：恒锁 `lastPIC1`，取**末条**（=缩略图编码完成；无缩略图时为该唯一条，§3.4-④）。 |
| **Q3** | 多帧 / 多 `SnapStream E` 时是否唯一命中？ | ✅ **定案**：`SnapStream E`/`strmOn` 恒 1 条/拍（无多命中）；`lastPIC1` 最多 2 条 → 取**末条**（§3.4-④）。 |
| **Q4** | 异常时的结果语义？ | ✅ **定案（用户 2026-12-22，按此理解）**：**只打印，不改判据** —— 理由「拍照有可能成功、但耗时超时」；耗时异常**仅追加 `TestResult.detail`（观测/告警）**，**不影响 photo PASS/FAIL**（沿用「检测不改变 status」既有范式，同 string_hit_monitor）。若该句本意是「向我提问」，请再确认。 |
| **Q5** | 默认始终生效，还是配置开关（opt-in）？ | ✅ **定案（用户 2026-12-22）**：**写为开关**（`config/modules/photo.yaml` 可配置启用/关闭）。因本检测「只打印、不改判据」（Q4），存量场景零 FAIL 风险 → **默认开启**（键名如 `photo_time_check: true`；可关）。 |
| **Q6** | 公式系数 **`1.3` 与 `33`**（注：`33` 即你公式 `…*1.3*33ms` 中的「每帧≈33ms」系数）是否可配置？ | ✅ **定案（用户 2026-12-22）**：**不写死、写为可配置项** —— 代码侧只放缺省常量，实际值由 `photo.yaml` 的 `photo_time_factor`（默认 1.3）/ `photo_frame_ms`（默认 33）覆盖。 |
| **Q7** | 阈值/口径真机校准 | ✅ **通过（2026-12-22）**：按定案口径（主图张数 + 末条 `lastPIC1`），正常拍照比值 **0.78~0.98（<1，不判超时）**，与 photo PASS 一致（§3.4-⑥）；真异常样本待补。 |
| **Q8** | ~~`strmOn` 是否同一出流窗口？~~ | ✅ **撤销（误判已更正）**：`strmOn` 数值经**板子时钟**核实属**本次**窗口（§3.4-③），无需改口径。用户示例 8.5s 即真实耗时异常。 |

> 本文档不猜测上述未决歧义，统一标记 TODO-CONFIRM，等人工确认/真机取证后再由 Code Agent 实施。
> **全部口径已定案（Q1~Q8）**：Q6=系数可配置（`1.3`/`33` 走 yaml）、Q5=开关（默认开）、Q4=只打印不改判据。
> **任务单已出具**：[code_task_photo拍照时间检测.md](code_task_photo拍照时间检测.md)（含精确锚点、验收、边界，交 Code Agent 实施）。

### 5.1 本轮 stress 取证结论（已回填，2026-12-22）

`logs/stress/20261222/20261222_110847`（8 拍全 size）+ `20261217_150648`（32 拍）分析结论：

1. **Q3（是否多命中）**：`SnapStream E` / `strmOn` **各恒 1 条/拍，无多命中**；`lastPIC1` 每次最多 **2 段**（主图 + 缩略图）→ 取末条。
2. **Q7（口径校准）**：定案口径（`frame_num`=主图张数 + 末条 `lastPIC1`）下，正常拍照比值 **0.78~0.98**，**未见误判**。
3. **取值完整性**：四条关键字**每次拍照齐全**；`strmOn` 数值**属本次窗口**（板子时钟核实，§3.4-③）。
4. **先后关系稳定**：`lastPIC1`（末条）恒在 `Capture completed successfully.` 之前。
5. **每次拍照耗时实测（本轮）**：`20261222_110847` 各拍 **1.1~1.8 s**（均 < 理论值）；`20261217` 各拍 **1.0~1.4 s**。

> **实施前仅剩 Q5（是否配置开关）、Q6（`1.3`/`33ms` 是否可配置）待拍板**；其余口径已定案（详见 §5 表与 §3.4）。

---

## 6. 验收标准

- **离线**：新增单测用真实日志片段回放；`python3 -m unittest discover -s tests` 全过；
  受影响场景 `--dry-run` exit 0；`grep` 确认协议正则**仅**出现在 `photo_commands.py`（业务层无内联）。
- **真机**：至少覆盖 ①正常拍照（不应误判）②真异常拍照（应检出）两类样本，回填原始串口片段与试算值。

---

## 7. 明确不做

- ❌ 不改 `core`（`serial_console.py` / `result.py` / `runner.py` / `scenario_manager.py`）。
- ❌ 不改 photo 主判据链路（命令/`PHOTO_CAPTURE_EXPECT`/超时），除 §5-Q4 确认需变更为 FAIL。
- ❌ 不内联协议串（关键字/正则/系数进 `photo_commands.py`，ADR-011）。
- ❌ 不新增串口命令、不加 listener、不写 `for` 循环（ADR-007）。
- ❌ 不修改 `docs/01_architecture/`、`02_design/`、`05_handoff/`（Document Agent 负责同步）。

---

## 8. 交付要求（Code Agent 的文档义务）

1. 新建 `docs/03_development/devlog/<YYYYMMDD>_<HHMM>_photo拍照时间检测.md`（Change / Files / Reason / Verification（离线+真机原始片段）/ Known limitation）。
2. 在 `docs/03_development/devlog/README.md` 索引追加一行。
3. devlog 中列出：**最终生效的 4 条正则**、**系数取值**、**Q1~Q7 的最终结论**、**离线/真机结果是否全绿**。

---

## 9. 实施后 Document Agent 的同步范围（不在本任务内）

- `01_architecture/module_design.md`（photo 小节：新增「拍照时间异常检测」判据描述）；
- 必要时 `04_testing/`（用例/报告）；`05_handoff/current_status.md` / `next_step.md`（状态推进）。

---

## 10. Document Agent 复核（2026-12-22，Code Agent 实施后）

**结论：实现与任务单/定案口径一致，通过。**

| 核查点 | 结果 |
|---|---|
| 4 条正则进 `photo_commands.py`（唯一来源）、业务层无内联 | ✅ `grep ATS/modules` 0 命中 |
| `_check_photo_time` 口径（末条 `lastPIC1` / `total frames` / 跨行 `@\s*(\d+)`） | ✅ |
| 只打印不改判据（Q4）——仅拼 `detail`，不改 status | ✅ `_mk(extra=…)` 只拼 `detail` |
| 开关默认开、系数可配（Q5/Q6） | ✅ `photo.yaml` 三键 + 代码缺省 |
| 成功分支 6 处 return 都带 `time_note`；失败分支不带 | ✅ |
| 不改主判据/不加命令/不加 listener/不写 for/不改 core | ✅（仅动了约定三文件 + 测试） |
| 离线：`tests/test_photo_time_check.py` 11/11 OK | ✅（Document Agent 复跑验过） |
| 全量 `discover` 196 跑 1 失败 | ✅ 既有失败：`test_x0_sentinel::test_scenario_loads_and_validates`（`x0_cam` photo 8→6，**HEAD 提交 07e53d1 已引入**，与本次无关） |
| `stress/normal/photo_only --dry-run` exit 0 | ✅ |
| **真机日志回放实测** | ✅ 用真实 `serial.log` 重建 `r.clean` 窗口，调 `_check_photo_time`：`20261222_110847` 8 拍 + `20261217_150648` 32 拍 **全部解析正常、无 ⚠**，比值 0.78~0.98 |

### 10.1 待真机验证（未做，Cannot 离线替代）

- **真机实跑**（跑一轮 stress）：确认 `report` 的 detail 列可见 `拍照耗时 … / 理论 … (比值 …)` 文案；异常样本（真耗时超时）能出 `⚠ 耗时异常`。
  - 离线回放已证解析正确；只差「真实跑一轮 → report 渲染」这一步人工确认为真机待办。
- 既有失败 `test_x0_sentinel`（`x0_cam` photo 8→6）**属 HEAD `07e53d1` 场景改动的遗留漂移，需另案修复**（非本任务）。

### 10.2 复核发现（非阻塞）

- `devlog` 写「测试 11 例」——实测 11 跑 OK（含 `missing_total_frames` 等）✅；`discover` 的 196（1 既有失败）与 devlog 一致 ✅。
- 无阻塞问题。建议真机跑一轮 stress 后由 Code Agent 回填 devlog「真机」一节（现为待回填）。
