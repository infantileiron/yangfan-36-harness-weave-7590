import copy

from src.business.algorithm import analyze
from src.business.demo import demo_rows
from src.business.gauges import GAUGES, physical_tension, validate_rows
from src.business.handoff import plan_rows
from src.services.exports import result_keys

REQUIRED_KEYS = {"sample_id", "loom", "tension", "gauge", "tension_physical", "risk", "decision"}


def test_legacy_seed_results_unchanged():
    rows = validate_rows(demo_rows())
    result = analyze(rows, 0.7)
    by_id = {row["sample_id"]: row for row in result["rows"]}
    # profile.json verification 断言保持成立
    assert by_id["ZS-P01"]["decision"] == "当班复穿"
    assert by_id["ZS-P02"]["decision"] == "保留织样"
    assert by_id["ZS-P03"]["loom"] == "ZS-1"
    assert 0.76 <= by_id["ZS-P01"]["risk"] <= 1
    # 旧尺恒等换算
    for row in result["rows"]:
        assert row["gauge"] == "旧尺"
        assert row["tension_physical"] == row["tension"]


def test_export_columns_contain_raw_gauge_and_physical():
    assert REQUIRED_KEYS.issubset(set(result_keys()))
    rows = validate_rows(demo_rows())
    result = analyze(rows, 0.7)
    for row in result["rows"]:
        assert REQUIRED_KEYS.issubset(row)


def _invert_new_gauge(physical):
    spec = GAUGES["新尺"]
    return (physical - spec["offset"]) * spec["scale"]


def test_gauge_swap_keeps_same_physical_risk_and_decision():
    base = validate_rows(demo_rows())
    spec = GAUGES["新尺"]
    mixed = copy.deepcopy(base)
    swapped = []
    for row in mixed:
        if row["split"] == "待处理":
            raw = _invert_new_gauge(row["tension"])
            if spec["minimum"] <= raw <= spec["maximum"]:
                row["gauge"] = "新尺"
                row["tension"] = raw
                swapped.append(row["sample_id"])
    validate_rows(mixed)

    before = {r["sample_id"]: r for r in analyze(base, 0.7)["rows"]}
    after = {r["sample_id"]: r for r in analyze(mixed, 0.7)["rows"]}
    for sample_id in swapped:
        assert abs(before[sample_id]["risk"] - after[sample_id]["risk"]) < 1e-12
        assert before[sample_id]["decision"] == after[sample_id]["decision"]
        assert abs(after[sample_id]["tension_physical"] - before[sample_id]["tension_physical"]) < 1e-9
        # 原始读数随单留档，未被换算覆盖
        assert after[sample_id]["tension"] != before[sample_id]["tension"]


def test_analyze_notes_mixed_gauge_batch():
    spec = GAUGES["新尺"]
    mixed = copy.deepcopy(demo_rows())
    target = next(row for row in mixed if row["split"] == "待处理" and row["tension"] >= 5)
    target["gauge"] = "新尺"
    target["tension"] = _invert_new_gauge(target["tension"])
    validate_rows(mixed)
    notes = analyze(mixed, 0.7)["notes"]
    assert any("物理口径" in note for note in notes)


def test_plan_rows_tie_breaks_on_physical_tension_same_basis():
    pending = [
        dict(sample_id="A", loom="ZS-1", tension=14.0, gauge="新尺"),  # physical 10
        dict(sample_id="B", loom="ZS-1", tension=9.0, gauge="旧尺"),   # physical 9
        dict(sample_id="C", loom="ZS-1", tension=8.0, gauge="旧尺"),   # physical 8
    ]
    probs = [0.9, 0.9, 0.9]
    ordered = [row["sample_id"] for row in plan_rows(pending, probs, 0.7)]
    # 同分按同口径物理张力降序，而非按原始读数
    assert ordered == ["A", "B", "C"]
    first = plan_rows(pending, probs, 0.7)[0]
    assert first["tension"] == 14.0 and first["tension_physical"] == 10.0


def test_seat_capacity_per_loom_is_two_regardless_of_gauge():
    pending = [dict(sample_id=f"S{i}", loom="ZS-1", tension=5 + i, gauge="旧尺") for i in range(4)]
    decisions = [row["decision"] for row in plan_rows(pending, [0.95] * 4, 0.7)]
    assert decisions.count("当班复穿") == 2
    assert decisions.count("候补复穿") == 2
