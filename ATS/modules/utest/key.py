"""key_test 模块：result 行判据（业务串缺样本，TODO-CONFIRM B4）。"""
from ..base import register
from .base import UtestCaseModule
from ...drivers.utest import key_commands as commands


@register("utest_key")
class KeyModule(UtestCaseModule):
    testcase = commands.TESTCASE
    business_res = commands.BUSINESS_RES
