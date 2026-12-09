from .calibration import train
from .gauges import mixed_gauges
from .handoff import plan_rows


def analyze(rows, parameter):
    pending, probability, scores = train(rows)
    result = plan_rows(pending, probability, parameter)
    notes = [
        "训练、独立校准、独立留出使用分离样片。",
        "同织台超过两席的高概率样保留在候补队列。",
    ]
    if mixed_gauges(rows):
        notes.append("本批混有新旧张力尺读数，张力已按旧尺物理口径统一换算后训练与排序，原始读数随单留档。")
    return {
        "rows": result,
        "summary": f"生成 {len(result)} 条错综复穿建议。",
        "metrics": [dict(label=label, value=round(float(value), 5)) for label, value in scores.items()],
        "notes": notes,
    }
