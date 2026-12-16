"""imu_probe 模块：chip answered 业务判据（新固件用例名 imu_probe）。

新固件把 ``imu_test`` 改名为 ``imu_probe``（ADR-020 / test_report_20261215 §4，
用户 2026-12-16 确认）。``testcase`` / ``business_res`` 取自 ``imu_commands.py``
（协议唯一来源，ADR-011）——用例名 ``imu_probe`` + 真机取证业务串（§10.6）。
"""
from ..base import register
from .base import UtestCaseModule
from ...drivers.utest import imu_commands as commands


@register("utest_imu_probe")
class ImuProbeModule(UtestCaseModule):
    testcase = commands.TESTCASE
    business_res = commands.BUSINESS_RES
