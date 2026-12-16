"""imu_probe 业务判据（ADR-011 唯一来源）。

用例名：新固件把 ``imu_test`` 改名为 ``imu_probe``（ADR-020 / test_report_20261215 §4.2，
用户 2026-12-16 确认）。旧常量 ``"imu_test"`` 会让脚本发 ``x0 media vx utest_run imu_test``
→ 固件回 ``[VX_UTEST] case=imu_probe phase=TX rc=ARG``（无此 case）→ 该 task 永远不可能 PASS
（真机复现 2026-12-16，devlog `20261216_164631`）。

业务关键串来自真机实测（test_report_20261215 §10.6，2026-12-16 用户取证）：

    IMU probe: OK -- chip answered (data path up)

取稳定短串作 D1 叠加判据（result 行 PASSED 前提下，命中才 PASS）。
"""

TESTCASE = "imu_probe"

# 业务关键串正则（D1 叠加：result 行 PASSED 前提下，全部命中才 PASS）。
BUSINESS_RES = [
    # 真机取证串（§10.6）：`IMU probe: OK -- chip answered (data path up)`。
    # 取到 `chip answered` 为止的稳定核心（尾部括号说明可能变动，不纳入）。
    r"IMU probe:\s*OK\b.*chip answered",
]
