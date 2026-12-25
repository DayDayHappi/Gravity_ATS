# Code Agent 任务单：AON 双串口模式

> 由 **Document Agent** 出具（2026-12-25 修订，Q1~Q6 已由用户确认），交 **Code Agent** 执行。
> 决策依据：[ADR-023](../02_design/decision_record/ADR-023-AON双串口模式.md)（Accepted）。
> 变更级别：**Level 3**（新增串口通道/配置/启动动作/日志通道/采集模块），已由 ADR 定案。
> 作用分支：`apoll_vx100_utest`（及后续合并线）。
> 相关约定：ADR-005（配置三层）、ADR-007（模块红线）、ADR-011（协议集中化）、ADR-013（指纹分派）、ADR-015（power_switch）。

---

## 1. 目标（一句话）

新增 AON 模式：`config/aon.yaml` 配置 `uart0`/`uart2`，`--scenario aon` 启动时**同时打开两串口**，**全程不发任何命令**，把两份日志保存为 `uart0.log` / `uart2.log`；`power_switch` 能力已接线但本次不启用；现有其它模式与串口链路零影响。

## 2. 已确认口径（用户 2026-12-25，照做）

| # | 口径 | 定案 |
|---|------|------|
| Q1 | 角色 | `uart0` = 主控台（`ctx.console`），后续需每固定时间向 uart0 发 `mentrace`（**本次不实现**，只预留通道）；`uart2` = 仅采集日志（`ctx.aon_uart2`） |
| Q2 | 场景行为 | **本次不发任何命令**（零 TX）；两个串口仅打开 + 读线程采集 |
| Q3 | 端口/波特率 | `aon.yaml` 显式端口（不支持 `auto`）；两串口波特率均 **2000000** |
| Q4 | 日志名 | AON：`uart0.log` + `uart2.log`；非 AON 仍 `serial.log`（不变，且不产生 uart0/uart2 日志） |
| Q5 | power_switch | AON 声明 `power_switch_init`/`power_switch_close` 接线，**本次不启用**（`aon.yaml` `power_switch.enabled: false` 默认关；覆盖 `system.yaml` 的 `enabled: true`，AON 下不探测） |
| Q6 | 旧残留 | 已清理（`tests/aon_demo/`、`logs/aon/`、旧 pyc）；不要基于旧残留实现 |

## 3. 改动锚点

### 3.1 新增配置文件

**`ATS/config/aon.yaml`**（AON 环境绑定）：

```yaml
# AON 双串口环境绑定（ADR-023）
uart0:
  port: "COM23"        # Windows COMx / Linux /dev/ttyUSBx；显式端口，不支持 auto
  baudrate: 2000000
uart2:
  port: "COM22"
  baudrate: 2000000
power_switch:
  enabled: false       # AON 专属开关（本次不启用；启用时复用 system.yaml power_switch 硬件参数）
```

**`ATS/config/scenarios/aon.yaml`**：

```yaml
scenario:
  name: aon
  preview:
    enabled: false
  prepare:
    - aon_dual_serial_init
    - power_switch_init      # 能力接线预留；aon.yaml enabled=false 时跳过探测
  tasks:
    - module: aon_capture
      duration: 60           # 采集时长（可由 modules/aon.yaml 覆盖）；不发任何串口命令
  cleanup:
    - power_switch_close
    - aon_dual_serial_close
```

**`ATS/config/modules/aon.yaml`**：

```yaml
capture_duration: 60       # aon_capture 等待/保活时长（秒）；TODO-CONFIRM 默认值
```

### 3.2 配置加载（加法式）

- `ATS/core/config.py`：新增 `load_aon_config(config_dir)`（只读 `config/aon.yaml`，复用 `load_yaml_file`）。校验 `uart0`/`uart2` 存在、`port` 非空字符串、两端口不相同、`baudrate` 为 int；错误抛 `ConfigError`。
- 不改 `load_system` / `load_scenario` / `load_module_config` 现有签名与行为。
- 在 `_MODULE_FILE_MAP` 中为新增模块 `aon_capture` 映射文件 `aon`（或按 `modules/<module>.yaml` 命名约定，二选一保持与实现一致）。

### 3.3 双日志通道

- `ATS/core/logger.py`：
  - 保留 `log_serial(direction, data)` / `log_serial_raw(direction, data)` 默认签名与行为（默认写 `serial.log`）。
  - 新增按通道/文件名写日志的能力（如 `log_channel(channel, direction, data)`，`channel="serial"→serial.log`、`"uart0"→uart0.log`、`"uart2"→uart2.log`；或 `log_serial(..., channel="serial")` 可选参数，实现自定）。
  - 每通道独立文件句柄 + 写锁；**懒加载**：只有该通道被写入/打开时才创建对应文件；`close_run_logs()` / `close()` 一并关闭。
  - 非 AON 场景不得创建 `uart0.log` / `uart2.log`。
- `ATS/core/serial_console.py`：
  - `SerialConsole.__init__` 增加可选 `log_channel: str = "serial"`（默认行为逐字不变）；读线程 RX 与 `_write_safe`/`send_raw` TX 按实例通道写日志。
  - **AON 场景零写串口**：不要为此修改 `send_raw`/命令逻辑；由启动动作与 `aon_capture` 保证不发命令。
  - 不改 `exec_sync` / `exec_async` / 哨兵 / 自动探测 / 指纹集逻辑。

### 3.4 场景动作与上下文

- `ATS/core/scenario_manager.py`：
  - 新增 `@prepare_action("aon_dual_serial_init")`：
    1. 加载 `config/aon.yaml`（用 `ctx.config_dir` 兼容 frozen 布局）；
    2. 构造两个 `SerialConsole`：uart0 `log_channel="uart0"`、uart2 `log_channel="uart2"`，均为 2000000，**只 `open()`**（不 `wait_for_ready` / `health_check` / `detect_port` / `send_raw` / `send`，零字节发送）；
    3. `ctx.console = uart0_console`；`ctx.aon_uart2 = uart2_console`；记录 AON 的 power_switch 开关（如 `ctx.aon_power_switch_enabled = False`）；
    4. 打开失败 → 关闭已打开者并抛 `ScenarioError`（含端口/错误原因）。
  - 新增 `@cleanup_action("aon_dual_serial_close")`：幂等关闭 `ctx.aon_uart2` 与 `ctx.console`（仅 AON 场景声明）。
  - `_action_power_switch_init`：当上下文处于 AON（或 `ctx.aon_power_switch_enabled` 存在）时，以 AON 开关为准——`false` 直接 return（**即使 `system.yaml power_switch.enabled: true` 也不探测**）；`true` 时复用 ADR-015 逻辑，且候选端口排除 AON 的 uart0/uart2 端口。非 AON 场景行为逐字不变。
  - 场景契约校验（仿 `_validate_scenario_runtime_contract`）：scenario 声明 `aon_dual_serial_init` 时 cleanup 必含 `aon_dual_serial_close`；声明 `power_switch_init` 时 cleanup 需 `power_switch_close`（如现状已有检查则复用）。
  - `ATS/core/context.py`：注释登记 `aon_uart2` 等 key（不改 `Context` 行为）。
- `ATS/core/runner.py`：无需修改（`self.console = ctx.console` 即 uart0）。
- **本次不实现** `mentrace` 定时发送（仅预留 uart0 通道；协议常量放 `AON_MENTRACE_COMMAND` 占位于 `drivers/aon_commands.py` 或留 TODO 注释，不得写业务代码）。

### 3.5 新增采集模块与协议常量

- 新增 `ATS/modules/aon_capture.py`：`@register("aon_capture")`，继承 `TestModule`。
  - 一次测试动作 = 按 `capture_duration` 等待/保活（`time.sleep` 分段或 `threading.Event.wait` 以响应中断）；**不发任何串口命令**；到点返回 `TestResult` PASS（message 说明双串口采集完成/时长）。
  - 循环/时长由 Scenario/Runner 驱动（`duration_key = "capture_duration"` 或直接读 config），模块内不写 `for` 循环遍历场景/模块；不感知场景类型。
  - 可被 Ctrl+C 中断：沿用 Runner 现有 `KeyboardInterrupt` 中断语义。
- 新增 `ATS/drivers/aon_commands.py`：ADR-011 唯一来源，暂留占位常量/注释（如后续 `mentrace` 命令、AON 指纹/判据）；业务代码不内联协议串。
- `ATS/modules/__init__.py` 等注册导入按现有方式自动发现（确认 `importlib.import_module("ATS.modules")` 能加载到新模块）。

### 3.6 离线测试（新增 `tests/test_aon_dual_uart.py`）
1. `load_aon_config`：字段缺失/端口为空/端口相同/baudrate 非法 → `ConfigError`。
2. 双串口 init 用 fake serial：两端口被打开、`ctx.console` 与 `ctx.aon_uart2` 身份正确；**零 TX 断言**（打开后向 fake 串口写入字节数 == 0）；第二条打开失败时第一条被关闭且抛 `ScenarioError`。
3. 两日志通道分离：AON 下 uart0 写 `uart0.log`、uart2 写 `uart2.log`，不产生 `serial.log`；非 AON 场景写 `serial.log` 且**不产生** `uart0.log`/`uart2.log`；`close_run_logs()` 关闭全部通道。
4. 场景契约：`aon_dual_serial_init` 无 `aon_dual_serial_close` → `ScenarioError`；`--scenario aon --dry-run` 静态校验通过（不连板子）。
5. power_switch：AON `power_switch.enabled: false` 时即使 `system.yaml power_switch.enabled: true` 也不探测（mock `detect_power_switch` 断言未被调用）；`enabled: true` 时候选排除列表含 uart0/uart2。
6. `aon_capture`：duration 到点返回 PASS；期间不调用 console 任何发送方法（用 fake console 记录调用）。

## 4. 验收标准（离线）

1. `python -m unittest discover -s tests` 全过（含新增测试）。
2. `python -m ATS.main --scenario aon --dry-run` 静态校验通过；其它场景 `--dry-run` 仍通过。
3. 非 AON 场景不产生 `uart0.log`/`uart2.log`，`serial.log` 内容格式不变。
4. AON 启动后（fake 串口）零 TX；只有读线程采集；日志为 `uart0.log`+`uart2.log`。
5. 不修改既有模块 `ATS/modules/*`（除新增 `aon_capture.py`）；不引入第二套串口协议栈；不内联协议正则。

## 5. 明确不做（红线）

- ❌ 不改 `serial_init` / `close_serial` / 现有场景 yaml / 现有模块语义 / `system.yaml` 的 `power_switch` 段。
- ❌ 不复制一套 `AonUart` 驱动替换/并列 `SerialConsole`（ADR-023 D3）。
- ❌ 不在 AON 启动动作/采集模块里发探测/自检/就绪/`echo`/回车命令（AON 本次零 TX）。
- ❌ 本次不实现 uart0 定时 `mentrace` 发送。
- ❌ 不修改 `docs/01_architecture/`、`02_design/`、`05_handoff/`（Document Agent 负责同步；本任务单与 ADR 除外）。

## 6. 交付要求

1. 新建 `docs/03_development/devlog/<YYYYMMDD>_<HHMM>_aon双串口模式.md`（Change/Files/Reason/Verification/Known limitation），并在 `docs/03_development/devlog/README.md` 追加索引行。
2. devlog 必须列出：`config/aon.yaml` 生效字段（端口/波特率/power_switch 开关）、双日志通道文件名、零 TX 验证、离线测试结果、剩余 TODO（`capture_duration` 默认值、`upload.artifacts`）。
3. 真机验证（另案）：在真实 COM 号下跑 `--scenario aon`，确认两串口打开、无任何发送字节、`uart0.log`+`uart2.log` 两份日志产生、`power_switch` 未探测；若板子行为与假设不符，回填原始日志再定，不自行凑判据。
