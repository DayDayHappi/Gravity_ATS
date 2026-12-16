"""imu_probe 模块：collected n/n frames 严格判据（沿用旧 imu_test）。

新固件把 ``imu_test`` 改名为 ``imu_probe``（ADR-020 / test_report_20261215 §4）。
**TODO-CONFIRM B6**：``imu_probe`` 是否与旧 ``imu_test`` 业务串/超时一致未知，故本模块
的 ``testcase`` 默认取 ``imu_commands.TESTCASE``（沿用旧名，待真机核对）；真机确认后
由 ``imu_commands.py`` 把 ``TESTCASE`` 改为 ``imu_probe`` / 补业务串，
本模块与超时映射自动跟随（模块名仍是 ``utest_imu_probe``）。
"""
from ..base import register
from .base import UtestCaseModule
from ...drivers.utest import imu_commands as commands


@register("utest_imu_probe")
class ImuProbeModule(UtestCaseModule):
    testcase = commands.TESTCASE
    business_res = commands.BUSINESS_RES
