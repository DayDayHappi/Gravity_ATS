"""pmic_rw 业务判据（ADR-011 唯一来源）。

**注意**：固件 testcase 名为 ``pmic_rw``（**不带 ``_test`` 后缀**），按 ADR-012 命名约定
模块注册名 = ``utest_pmic_rw``（去掉 ``_test`` 后缀后仍为 ``pmic_rw``）。

**TODO-CONFIRM B4**：新固件新增的 ``pmic_rw`` 无真机日志样本，per-case 业务关键串
（BUSINESS_RES）未知。按任务单 §5「先按仅 result 行判据」实施：BUSINESS_RES 暂空，
只判 result 行 PASSED；真机取证后在此补业务正则。
"""

TESTCASE = "pmic_rw"

# 业务关键串正则（D1 叠加：result 行 PASSED 前提下，全部命中才 PASS）。
# TODO-CONFIRM B4：暂空，待真机补。
BUSINESS_RES = []
