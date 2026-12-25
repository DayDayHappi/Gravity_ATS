"""配置加载与校验（拆分版）。

配置体系拆为三层，各司其职：
- ``config/system.yaml``：系统/环境级（串口、PC 地址、网络环境、报告、执行策略）。
- ``config/modules/<name>.yaml``：模块能力参数（每模块一个文件）。
- ``config/scenarios/<name>.yaml``：测试策略（流程/组合/循环/持续时间）。

职责：
1. 读取 YAML，``${ENV_VAR}`` 语法替换（敏感字段从环境变量读，未设保留原值）。
2. 基础 schema 校验（system 必填段、scenario 结构）。
3. CLI 参数覆盖（点号 key，优先级高于配置）。

配置是「数据驱动」核心：增删测试项/改流程，大多只动 YAML，不改代码。
"""
import os
import sys
import re
import copy
import glob

try:
    import yaml
except ImportError:  # pragma: no cover
    yaml = None

_ENV_RE = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)\}")

# 打包内置只读配置备份目录（PyInstaller --add-data 打进的 _MEIPASS/ATS/config）
_INTERNAL_CONFIG_DIR = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "config"
)


def _resolve_config_dir() -> str:
    """解析默认配置目录（T1，frozen 感知）。

    优先级：
    1. 显式 ``--config-dir`` 传入：由调用方传入，不在本函数处理。
    2. ``sys.frozen`` 为真（PyInstaller 打包 exe）：
       - 优先 ``<exe 同级>/config``（用户可编辑目录）；
       - 该目录不存在或缺 ``system.yaml`` 时，回退到打包内置的
         ``_MEIPASS/ATS/config``（只读备份，保证首次运行 ``--list-scenarios`` 可用）。
    3. 非 frozen：维持 ``__file__`` 向上两级派生的 ``ATS/config``（不影响 Linux 主线）。
    """
    if getattr(sys, "frozen", False):
        exe_side = os.path.join(os.path.dirname(os.path.abspath(sys.executable)), "config")
        if os.path.isfile(os.path.join(exe_side, "system.yaml")):
            return exe_side
        return _INTERNAL_CONFIG_DIR
    return _INTERNAL_CONFIG_DIR


# 默认配置目录：ATS/config（frozen 下优先 exe 同级 config/，缺 system.yaml 回退内置备份）
CONFIG_DIR = _resolve_config_dir()

# 模块名 -> 配置文件名（wifi_check/scan/join 共用一个 wifi.yaml）
_MODULE_FILE_MAP = {
    "wifi_check": "wifi", "wifi_scan": "wifi", "wifi_join": "wifi",
    "emmc": "emmc", "ftp": "ftp", "photo": "photo", "video": "video", "rtmp": "rtmp",
    # utest 每 case 一模块（ADR-012/D2），8 个 utest_<case> 共用 utest.yaml
    # 旧固件 case 集（保留映射，便于回退；inactive case 不再声明于场景）
    "utest_efuse": "utest", "utest_filesystem": "utest", "utest_i2c": "utest",
    "utest_imu": "utest", "utest_pvt_auto": "utest", "utest_pvt": "utest",
    "utest_flash_xip_speed": "utest", "utest_flash_read": "utest",
    # 新固件 case 集（ADR-020）：imu_test→imu_probe、新增 key/pmic_rw/cam/led
    "utest_imu_probe": "utest", "utest_key": "utest", "utest_pmic_rw": "utest",
    "utest_cam": "utest", "utest_led": "utest",
    # AON 双串口采集占位模块（ADR-023）
    "aon_capture": "aon",
}


class ConfigError(Exception):
    """配置错误（缺失/类型不对/校验失败）。"""


def _expand_env(value):
    """递归替换字符串中的 ``${ENV_VAR}``。

    环境变量未设置时保留原 ``${VAR}`` 字面量（调用方可据此判断是否需要交互输入）。
    """
    if isinstance(value, str):
        def repl(m):
            name = m.group(1)
            return os.environ.get(name, m.group(0))
        return _ENV_RE.sub(repl, value)
    if isinstance(value, dict):
        return {k: _expand_env(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_expand_env(v) for v in value]
    return value


def load_yaml_file(path: str) -> dict:
    """读取一个 YAML 文件，展开 ``${ENV}``，返回 dict（空文件返回 {}）。"""
    if yaml is None:
        raise ConfigError("缺少 pyyaml 依赖，请先 pip install pyyaml")
    if not os.path.isfile(path):
        raise ConfigError(f"配置文件不存在: {path}")
    try:
        with open(path, "r", encoding="utf-8") as f:
            raw = yaml.safe_load(f)
    except yaml.YAMLError as e:
        raise ConfigError(f"YAML 解析失败 {path}: {e}")
    if raw is None:
        return {}
    if not isinstance(raw, dict):
        raise ConfigError(f"配置文件根必须是字典: {path}")
    return _expand_env(raw)


# 基础 schema：仅校验框架运行必需的字段；模块自有字段由模块自行读取与校验
_SYSTEM_SCHEMA = {
    "serial": {
        "port": (str, True),
        "baudrate": (int, True),
        "timeout": ((int, float), False),
    },
}


def _validate_system(cfg: dict):
    """按 schema 校验 system 配置，失败抛 ConfigError。"""
    for section, fields in _SYSTEM_SCHEMA.items():
        if section not in cfg:
            raise ConfigError(f"system.yaml 缺少必填配置段: {section}")
        for key, (typ, required) in fields.items():
            if key not in cfg[section]:
                if required:
                    raise ConfigError(f"system.yaml 配置段 [{section}] 缺少必填项: {key}")
                continue
            val = cfg[section][key]
            types = typ if isinstance(typ, tuple) else (typ,)
            if not any(isinstance(val, t) for t in types):
                raise ConfigError(
                    f"配置项 [{section}].{key} 类型应为 {typ}，实际 {type(val).__name__}"
                )


def load_system(config_dir: str = None) -> dict:
    """加载并校验 system.yaml。"""
    config_dir = config_dir or CONFIG_DIR
    cfg = load_yaml_file(os.path.join(config_dir, "system.yaml"))
    _validate_system(cfg)
    return cfg


def _module_file(module_name: str) -> str:
    """模块名 -> 配置文件名。"""
    return _MODULE_FILE_MAP.get(module_name, module_name)


def load_module_config(module_name: str, config_dir: str = None) -> dict:
    """加载某模块的能力参数（modules/<file>.yaml），返回 dict。"""
    config_dir = config_dir or CONFIG_DIR
    path = os.path.join(config_dir, "modules", f"{_module_file(module_name)}.yaml")
    return load_yaml_file(path)


def load_scenario(name: str, config_dir: str = None) -> dict:
    """加载某测试场景（scenarios/<name>.yaml），返回含 ``scenario`` 键的 dict。"""
    config_dir = config_dir or CONFIG_DIR
    path = os.path.join(config_dir, "scenarios", f"{name}.yaml")
    cfg = load_yaml_file(path)
    if "scenario" not in cfg:
        raise ConfigError(f"场景 {name} 缺少 scenario 段")
    return cfg


def _validate_aon(cfg: dict):
    """校验 AON 环境绑定（ADR-023）：uart0/uart2 端口必填、非空、不得相同、波特率为 int。"""
    for key in ("uart0", "uart2"):
        sec = cfg.get(key)
        if not isinstance(sec, dict):
            raise ConfigError(f"aon.yaml 缺配置段: {key}")
        port = sec.get("port")
        if not isinstance(port, str) or not port.strip() or port.strip() == "auto":
            raise ConfigError(f"aon.yaml [{key}].port 必填且为显式端口（不支持 auto）")
        baud = sec.get("baudrate")
        if isinstance(baud, bool) or not isinstance(baud, int) or baud <= 0:
            raise ConfigError(f"aon.yaml [{key}].baudrate 应为正整数，实际 {baud!r}")
    p0 = cfg["uart0"]["port"].strip()
    p2 = cfg["uart2"]["port"].strip()
    if p0 == p2:
        raise ConfigError(f"aon.yaml uart0/uart2 端口不得相同: {p0}")
    ps = cfg.get("power_switch")
    if ps is not None and not isinstance(ps, dict):
        raise ConfigError("aon.yaml power_switch 应为字典")


def load_aon_config(config_dir: str = None) -> dict:
    """加载并校验 AON 双串口环境绑定（``config/aon.yaml``，ADR-023）。

    只由 ``aon_dual_serial_init`` 读取；其它场景零读取、零影响。
    """
    config_dir = config_dir or CONFIG_DIR
    cfg = load_yaml_file(os.path.join(config_dir, "aon.yaml"))
    _validate_aon(cfg)
    return cfg


def list_scenarios(config_dir: str = None) -> list:
    """列出所有可用场景名（按文件名）。"""
    config_dir = config_dir or CONFIG_DIR
    pat = os.path.join(config_dir, "scenarios", "*.yaml")
    names = []
    for p in sorted(glob.glob(pat)):
        base = os.path.basename(p)
        names.append(base[:-5])  # 去 .yaml
    return names


def apply_overrides(cfg: dict, overrides: dict) -> dict:
    """用 CLI 覆盖项合并进配置（覆盖项优先）。

    overrides 用扁平点号 key，如 ``{"serial.port": "/dev/ttyUSB1"}``。
    返回新的配置字典，不修改原 cfg。
    """
    out = copy.deepcopy(cfg)
    for dotted, val in overrides.items():
        if val is None:
            continue
        parts = dotted.split(".")
        node = out
        for p in parts[:-1]:
            node = node.setdefault(p, {})
        node[parts[-1]] = val
    return out
