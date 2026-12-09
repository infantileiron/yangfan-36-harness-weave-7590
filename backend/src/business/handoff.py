from collections import defaultdict

from .gauges import physical_tension


def _order_key(item):
    row, score = item
    # 风险优先；同分时同一片布按同一物理口径的张力排先后，再以编号兜底保证稳定。
    return (
        -float(score),
        -physical_tension(row["tension"], row.get("gauge", "旧尺")),
        row["sample_id"],
    )


def plan_rows(pending, probabilities, threshold):
    occupied = defaultdict(int)
    rows = []
    for row, score in sorted(zip(pending, probabilities), key=_order_key):
        loom = row["loom"]
        gauge = row.get("gauge", "旧尺")
        if score < threshold:
            decision = "保留织样"
        elif occupied[loom] >= 2:
            decision = "候补复穿"
        else:
            occupied[loom] += 1
            decision = "当班复穿"
        rows.append(dict(
            sample_id=row["sample_id"],
            loom=loom,
            tension=row["tension"],
            gauge=gauge,
            tension_physical=round(physical_tension(row["tension"], gauge), 5),
            risk=round(float(score), 5),
            decision=decision,
        ))
    return rows


def project_handoff(result, approved):
    groups = defaultdict(lambda: {"rethread": [], "overflow": [], "approved": []})
    for row in result["rows"]:
        group = groups[row["loom"]]
        if row["decision"] == "当班复穿":
            group["rethread"].append(row["sample_id"])
            if row["sample_id"] in approved:
                group["approved"].append(row["sample_id"])
        elif row["decision"] == "候补复穿":
            group["overflow"].append(row["sample_id"])
    return {"rows": result["rows"], "looms": dict(groups)}
