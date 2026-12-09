"""张力尺换算。

交班表可在最后一列带 ``gauge``（旧尺 / 新尺）。两把尺的零点、倍率与允许读数范围
都来自 ``profile.json`` 的 ``gauges``。所有训练、排序与导出比较一律换算到同一
物理口径（旧尺零点与倍率），原始读数则原样留档。
"""
import math

from .profile import PROFILE

DEFAULT_GAUGE = "旧尺"
GAUGES = PROFILE["gauges"]


def normalize_gauge(value):
    """空尺别按历史批次处理为旧尺，其余取值交由列校验。"""
    if value is None or value == "":
        return DEFAULT_GAUGE
    return value


def spec(gauge):
    try:
        return GAUGES[gauge]
    except KeyError as exc:  # pragma: no cover - 列校验已限定取值
        raise ValueError(f"未知张力尺：{gauge}") from exc


def physical_tension(raw, gauge):
    """把原始读数换算到旧尺物理口径：physical = raw / scale + offset。"""
    info = spec(normalize_gauge(gauge))
    return float(raw) / float(info["scale"]) + float(info["offset"])


def ensure_reading(raw, gauge, line=None):
    """按每把尺自己的允许读数范围校验原始值，避免新尺读数被旧尺上限退回。"""
    info = spec(normalize_gauge(gauge))
    minimum, maximum = float(info["minimum"]), float(info["maximum"])
    if not math.isfinite(raw) or raw < minimum or raw > maximum:
        prefix = f"第 {line} 行" if line is not None else "该记录"
        raise ValueError(f"{prefix}「经线张力原始读数」超出{gauge}允许范围（{minimum:g}–{maximum:g}）。")


def validate_rows(rows):
    """对整批按尺别做读数范围校验，并补全历史批次缺失的尺别。"""
    for line, row in enumerate(rows, start=2):
        gauge = normalize_gauge(row.get("gauge"))
        row["gauge"] = gauge
        ensure_reading(row["tension"], gauge, line)
    return rows


def mixed_gauges(rows):
    return len({normalize_gauge(row.get("gauge", DEFAULT_GAUGE)) for row in rows}) > 1
