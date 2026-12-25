"""AON 固件协议定义（ADR-011 / ADR-023 / ADR-024 / ADR-025）。

本文件不发送串口、不读取 YAML，也不安排测试次数或时长。

**配置化例外（ADR-024 D3 / ADR-025）**：AON 两条存活判据串与超时（``liveness.*``）、
以及 uart0 定时上行命令/间隔/开关（``memtrace.*``）按用户要求放
``config/modules/aon.yaml``（可配置、可更换），**不**放本文件——这是 ADR-011 的
唯一显式例外；其它模块的协议/判据串仍守 ADR-011 留 ``drivers/*_commands.py``。

本文件只保留上述 yaml 缺键时的**缺省常量**（运行时以 yaml 为准）。
"""

# AON 定时上行命令缺省值（ADR-025）：仅 yaml ``memtrace.command`` 缺键时兜底；
# 拼写以 yaml 为准（memtrace vs mentrace 为 TODO-CONFIRM，用户最新口述 memtrace）。
AON_MEMTRACE_COMMAND_DEFAULT = "memtrace"
# 定时上行间隔缺省（秒）：仅 yaml 缺键时兜底
AON_MEMTRACE_INTERVAL_S_DEFAULT = 30.0
# 首次发送相对模块开始的延时缺省（秒；0 = 立即发一次）：仅 yaml 缺键时兜底
AON_MEMTRACE_FIRST_DELAY_S_DEFAULT = 0.0

# 旧占位常量（ADR-023 Q1 预留，已由 ADR-025 正式实施取代；保留仅防外部引用断裂）
AON_MENTRACE_COMMAND = "mentrace"
AON_MENTRACE_INTERVAL_S = None
