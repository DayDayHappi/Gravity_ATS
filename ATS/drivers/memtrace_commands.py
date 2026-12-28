"""memtrace 定时发送协议定义（ADR-026 / ADR-011）。

本文件不发送串口、不读取 YAML、不编排任务，只保留**缺省常量**。

**配置化例外（ADR-026，沿用 ADR-024/025）**：定时发送命令放
``config/modules/memtrace.yaml`` 的 ``command``（可配置、可更换）；本常量仅在该 yaml
缺键时兜底，运行时以 yaml 为准。是否认可扩大该例外范围见 ADR-026 TODO-CONFIRM。

发送方式参照 ADR-025：``console.send_raw(f"{command}\\n")`` 裸发，不等回显、
不设 expect、不作判据。
"""

# 定时发送命令缺省值：仅 yaml ``command`` 缺键时兜底（运行时以 yaml 为准）。
MEMTRACE_COMMAND_DEFAULT = "memtrace"
