"""模块层包初始化。

导入所有模块子模块以触发 @register 注册。
新增模块时，在此追加一行 import 即可（或新建模块文件后在这里加导入）。
"""
from . import base  # noqa: F401
from . import wifi  # noqa: F401  (注册 wifi_scan, wifi_join)
from . import emmc  # noqa: F401
from . import ftp  # noqa: F401
from . import photo  # noqa: F401
from . import video  # noqa: F401
from . import rtmp  # noqa: F401
from . import video_integrity  # noqa: F401
from . import utest  # noqa: F401  (utest 为包：8 个 utest_<case> 模块，ADR-012/D2)
from . import aon_capture  # noqa: F401  (AON 双串口采集占位模块，ADR-023)
from . import memtrace  # noqa: F401  (stress 定时发送 memtrace 单动作模块，ADR-026)
