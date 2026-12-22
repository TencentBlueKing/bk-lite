"""
单位转换相关常量

定义单位转换器使用的所有常量配置
基于产品定义的单位体系，只有同一体系的单位才能互相转换
"""


class UnitConverterConstants:
    """单位转换器常量配置"""

    # 单位体系定义（按照产品文档，只有同一体系的单位才能互相转换）
    # 每个体系包含单位序列（从小到大）和换算基数
    UNIT_SYSTEMS = {
        # 百分比体系：percentunit 为 0.0–1.0 比例，percent 为 0–100
        'percent': {
            'units': ['percentunit', 'percent'],
            'base': 1,
            'display_units': ['%', '%'],
        },

        # 计数体系（1000进制）
        'count': {
            'units': ['counts', 'thousand', 'million', 'billion', 'trillion', 'quadrillion', 'quintillion', 'sextillion', 'septillion'],
            'base': 1000,
            'display_units': ['', 'K', 'Mil', 'Bil', 'Tri', 'Quadr', 'Quint', 'Sext', 'Sept'],
        },

        # 数据-比特体系（1000进制）
        'data_bits': {
            'units': ['bits', 'kilobits', 'megabits', 'gigabits', 'terabits', 'petabits'],
            'base': 1000,
            'display_units': ['b', 'Kb', 'Mb', 'Gb', 'Tb', 'Pb'],
        },

        # 数据-字节体系（1024进制）
        'data_bytes': {
            'units': ['bytes', 'kibibytes', 'mebibytes', 'gibibytes', 'tebibytes', 'pebibytes'],
            'base': 1024,
            'display_units': ['B', 'KiB', 'MiB', 'GiB', 'TiB', 'PiB'],
        },

        # 数据速率-比特体系（1000进制）
        'data_rate_bits': {
            'units': ['bitps', 'kbitps', 'mbitps', 'gbitps', 'tbitps', 'pbitps'],
            'base': 1000,
            'display_units': ['b/s', 'Kb/s', 'Mb/s', 'Gb/s', 'Tb/s', 'Pb/s'],
        },

        # 数据速率-字节体系（1024进制）
        'datarate_bytes': {
            'units': ['byteps', 'kibyteps', 'mibyteps', 'gibyteps', 'tibyteps', 'pibyteps'],
            'base': 1024,
            'display_units': ['B/s', 'KiB/s', 'MiB/s', 'GiB/s', 'TiB/s', 'PiB/s'],
        },

        # 时间体系
        'time': {
            'units': ['ns', 'µs', 'ms', 's', 'm', 'h', 'd'],
            'base': None,  # 非固定进制（1000, 1000, 1000, 60, 60, 24）
            'multipliers': [1, 1000, 1000, 1000, 60, 60, 24],  # 每级相对于前一级的倍数
            'display_units': ['ns', 'µs', 'ms', 's', 'min', 'hour', 'day'],
        },

        # 频率-赫兹体系（1000进制）
        'hertz': {
            'units': ['hertz', 'kilohertz', 'megahertz'],
            'base': 1000,
            'display_units': ['Hz', 'KHz', 'MHz'],
        },
    }

    # 目录仅含可选单位。hour 只用于兼容历史显示，us 归一后使用 µs。
    SYSTEM_DESCRIPTIONS = {
        "percent": "百分比体系",
        "count": "计数体系 (1000进制)",
        "data_bits": "数据-比特体系 (1000进制)",
        "data_bytes": "数据-字节体系 (1024进制)",
        "data_rate_bits": "数据速率-比特体系 (1000进制)",
        "datarate_bytes": "数据速率-字节体系 (1024进制)",
        "time": "时间体系",
        "hertz": "频率体系 (1000进制)",
        "standalone": "独立单位（不支持转换）",
    }
    STANDALONE_UNITS = ["none", "cps", "msps", "celsius", "fahrenheit", "kelvin", "watts", "volts"]
    SYSTEM_BY_UNIT = {unit: name for name, system in UNIT_SYSTEMS.items() for unit in system["units"]}
    UNIT_ID_TO_NAME = {
        **{unit: unit for unit in SYSTEM_BY_UNIT},
        **{unit: unit for unit in STANDALONE_UNITS},
        "us": "µs",
        "hour": "hour",
    }
    DISPLAY_UNIT_MAPPING = {
        unit: symbol
        for system in UNIT_SYSTEMS.values()
        for unit, symbol in zip(system["units"], system["display_units"], strict=True)
    }
    DISPLAY_UNIT_MAPPING.update({
        "hour": "小时",
        "none": "",
        "cps": "cps",
        "msps": "ms/s",
        "celsius": "°C",
        "fahrenheit": "°F",
        "kelvin": "K",
        "watts": "W",
        "volts": "V",
    })
    UNIT_CATEGORY_MAPPING = {
        "none": "Base",
        **dict.fromkeys(UNIT_SYSTEMS["percent"]["units"], "Base"),
        **dict.fromkeys(UNIT_SYSTEMS["count"]["units"], "Count"),
        **dict.fromkeys(UNIT_SYSTEMS["data_bits"]["units"], "Data (bits)"),
        **dict.fromkeys(UNIT_SYSTEMS["data_bytes"]["units"], "Data (bytes)"),
        **dict.fromkeys(UNIT_SYSTEMS["data_rate_bits"]["units"], "Data Rate（bits）"),
        **dict.fromkeys(UNIT_SYSTEMS["datarate_bytes"]["units"], "Data Rate（bytes）"),
        **dict.fromkeys(UNIT_SYSTEMS["time"]["units"], "Time"),
        **dict.fromkeys(["cps", *UNIT_SYSTEMS["hertz"]["units"], "msps"], "Rate"),
        **dict.fromkeys(["celsius", "fahrenheit", "kelvin"], "Temperature"),
        **dict.fromkeys(["watts", "volts"], "Other"),
    }

    # 单位建议策略配置
    STRATEGY_MEDIAN = 'median'  # 中位数（默认，抗干扰）
    STRATEGY_MAX = 'max'  # 最大值（确保所有值都能良好显示）
    STRATEGY_MEAN = 'mean'  # 平均值（平衡方案）
    STRATEGY_P95 = 'p95'  # 95分位数（忽略极端值）

    # 理想数值显示范围
    IDEAL_VALUE_RANGE_MIN = 1
    IDEAL_VALUE_RANGE_MAX = 1000
    IDEAL_VALUE_CENTER = 100  # 最接近此值的单位为最佳选择

    # 数值格式化精度配置
    DEFAULT_PRECISION = 2
    PRECISION_LARGE_VALUE = 1  # 值 >= 100 时的精度
    PRECISION_MEDIUM_VALUE = 2  # 值 >= 10 时的精度
    PRECISION_SMALL_VALUE = 3  # 值 < 10 时的精度
