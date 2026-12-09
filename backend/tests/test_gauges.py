import copy

import pytest

from src.business.gauges import (
    DEFAULT_GAUGE,
    ensure_reading,
    mixed_gauges,
    normalize_gauge,
    physical_tension,
    validate_rows,
)
from src.business.profile import PROFILE
from src.utils.csv_data import parse_csv, render_csv

COLUMNS = PROFILE["columns"]
KEYS = [field["key"] for field in COLUMNS]


def _csv(rows, include_gauge=True):
    keys = KEYS if include_gauge else [key for key in KEYS if key != "gauge"]
    return render_csv(rows, keys)


def _row(sid, tension, gauge):
    return dict(sample_id=sid, split="待处理", loom="ZS-1", tension=tension,
                opening=4.0, repeat=14.0, fault=None, gauge=gauge)


def test_physical_conversion_matches_profile_formula():
    # 旧尺是恒等口径
    assert physical_tension(10.5, "旧尺") == 10.5
    # 新尺 physical = raw / 2 + 3
    assert physical_tension(20.0, "新尺") == 13.0
    assert physical_tension(3.0, "新尺") == 4.5


def test_normalize_defaults_missing_gauge_to_old():
    assert normalize_gauge(None) == DEFAULT_GAUGE
    assert normalize_gauge("") == DEFAULT_GAUGE
    assert normalize_gauge("新尺") == "新尺"


def test_same_physical_value_across_gauges():
    old_raw, new_raw = 10.0, 14.0  # 14/2+3 == 10
    assert physical_tension(old_raw, "旧尺") == physical_tension(new_raw, "新尺")


def test_validate_uses_per_gauge_range_not_single_old_cap():
    # 新尺读数 20（超过旧尺上限 12）应被接受，旧尺 15 应被退回
    validate_rows([_row("A", 20.0, "新尺")])
    with pytest.raises(ValueError, match="旧尺"):
        validate_rows([_row("B", 15.0, "旧尺")])
    with pytest.raises(ValueError, match="新尺"):
        validate_rows([_row("C", 28.0, "新尺")])


def test_parse_accepts_optional_gauge_column_and_defaults_it():
    rows = [_row("A", 10.0, "新尺"), _row("B", 8.0, "旧尺")]
    parsed = validate_rows(parse_csv(_csv(rows, include_gauge=True), COLUMNS))
    assert [row["gauge"] for row in parsed] == ["新尺", "旧尺"]

    legacy = [{k: v for k, v in row.items() if k != "gauge"} for row in rows]
    parsed_legacy = validate_rows(parse_csv(_csv(legacy, include_gauge=False), COLUMNS))
    assert all(row["gauge"] == "旧尺" for row in parsed_legacy)


def test_parse_rejects_wrong_header_order_and_bad_gauge_value():
    rows = [_row("A", 10.0, "新尺")]
    good = _csv(rows)
    assert parse_csv(good, COLUMNS)[0]["sample_id"] == "A"
    reordered = good.replace("gauge", "gauge").replace(
        "sample_id,split,loom,tension,opening,repeat,fault,gauge",
        "sample_id,split,loom,tension,opening,repeat,gauge,fault",
    )
    with pytest.raises(ValueError, match="表头"):
        parse_csv(reordered, COLUMNS)
    bad = _csv([{**_row("A", 10.0, "新尺"), "gauge": "外尺"}])
    with pytest.raises(ValueError, match="张力尺"):
        parse_csv(bad, COLUMNS)


def test_mixed_gauges_detection():
    assert mixed_gauges([_row("A", 1, "旧尺"), _row("B", 2, "新尺")])
    assert not mixed_gauges([_row("A", 1, "旧尺")])
    assert not mixed_gauges([{}])  # 缺省按旧尺


def test_ensure_reading_boundary_values():
    ensure_reading(12.0, "旧尺")
    ensure_reading(0.0, "旧尺")
    ensure_reading(27.0, "新尺")
    ensure_reading(3.0, "新尺")
    with pytest.raises(ValueError):
        ensure_reading(12.0001, "旧尺")
