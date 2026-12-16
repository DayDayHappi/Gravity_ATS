"""cam_test 业务判据（ADR-011 唯一来源）。

固件 testcase 名为 ``cam_test``（unit ``cam_bringup_test``，真机日志佐证 PASSED）。
按 ADR-012 命名约定模块注册名 = ``utest_cam``（去掉 ``_test`` 后缀）。

**TODO-CONFIRM B4**：本 case 真机样本仅有 result 行 PASSED（``utest_run cam_test``，
unit ``cam_bringup_test``），per-case 业务关键串（BUSINESS_RES）未知。按任务单 §5
「先按仅 result 行判据」实施：BUSINESS_RES 暂空，只判 result 行 PASSED；
真机取证后在此补业务正则。
"""

TESTCASE = "cam_test"

# 业务关键串正则（D1 叠加：result 行 PASSED 前提下，全部命中才 PASS）。
# TODO-CONFIRM B4：暂空，待真机补。
BUSINESS_RES = []
