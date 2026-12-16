"""key_test 业务判据（ADR-011 唯一来源）。

**TODO-CONFIRM B4**：新固件（``BUILD-MCU-094``）新增的 ``key_test`` 无真机日志样本，
per-case 业务关键串（BUSINESS_RES）未知。按任务单 §5「先按仅 result 行判据」实施：
BUSINESS_RES 暂空，只判 result 行 PASSED；真机取证后在此补业务正则。
"""

TESTCASE = "key_test"

# 业务关键串正则（D1 叠加：result 行 PASSED 前提下，全部命中才 PASS）。
# TODO-CONFIRM B4：暂空，待真机补。
BUSINESS_RES = []
