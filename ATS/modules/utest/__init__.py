"""utest 模块包：每 testcase 一个模块（D2），替代原单文件 utest.py。

导入各 case 模块触发 @register；注册名 = utest_<case>。

新固件（``BUILD-MCU-094``，ADR-020）case 集由 8 → **10** 项（见 ``config/scenarios/utest.yaml``）：
- 保留：``efuse_test``/``pvt_test``/``pvt_auto_test``/``flash_read``/``flash_xip_speed``
- 改名：``imu_test`` → ``imu_probe``（模块 ``imu_probe.py``）
- 移除：``filesystem``/``i2c_test``（``filesystem.py``/``i2c.py`` 保留文件但**不在此
  import**，inactive 便于回退）
- 新增：``key_test``/``pmic_rw``/``cam_test``/``led_test``（模块 key/pmic_rw/cam/led）
"""
from . import efuse  # noqa: F401
from . import flash_read  # noqa: F401
from . import flash_xip_speed  # noqa: F401
from . import imu_probe  # noqa: F401
from . import pvt  # noqa: F401
from . import pvt_auto  # noqa: F401
from . import key  # noqa: F401
from . import pmic_rw  # noqa: F401
from . import cam  # noqa: F401
from . import led  # noqa: F401
