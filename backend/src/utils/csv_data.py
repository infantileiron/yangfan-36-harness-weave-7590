import csv
import hashlib
import io
import json
import math

from src.business.gauges import DEFAULT_GAUGE


def _accepted_headers(keys, columns):
    """表头可省略末尾连续的可空列（历史交班表没有 gauge 列）。"""
    optional = {field["key"] for field in columns if field.get("optional")}
    accepted = [keys]
    trimmed = list(keys)
    while trimmed and trimmed[-1] in optional:
        trimmed = trimmed[:-1]
        accepted.append(list(trimmed))
    return accepted


def parse_csv(contents, columns):
    keys = [field["key"] for field in columns]
    accepted = _accepted_headers(keys, columns)
    try:
        reader = csv.DictReader(io.StringIO(contents.lstrip("\ufeff"), newline=""), strict=True)
        header = reader.fieldnames
        if header not in accepted:
            raise ValueError(f"CSV 表头应按此顺序填写：{', '.join(keys)}")
        present = set(header)
        rows = []
        seen = set()
        for line, record in enumerate(reader, start=2):
            if len(rows) == 5000:
                raise ValueError("每份数据最多 5,000 条。")
            if None in record or None in record.values():
                raise ValueError(f"第 {line} 行列数与表头不符。")
            converted = {}
            for field in columns:
                key = field["key"]
                if key not in present:
                    if not field.get("optional"):
                        raise ValueError(f"CSV 缺少必填列：{key}")
                    converted[key] = None
                    continue
                converted[key] = coerce(record[key].strip(), field, line)
            if converted.get("gauge") is None:
                converted["gauge"] = DEFAULT_GAUGE
            sample = converted["sample_id"]
            if sample in seen:
                raise ValueError(f"第 {line} 行样本编号重复：{sample}")
            seen.add(sample)
            rows.append(converted)
    except csv.Error as exc:
        raise ValueError(f"CSV 格式错误：{exc}") from exc
    if not rows:
        raise ValueError("CSV 至少需要一条记录。")
    return rows


def coerce(value, field, line):
    label = f"第 {line} 行「{field['label']}」"
    if not value:
        if field.get("optional"):
            return None
        raise ValueError(f"{label}不能为空。")
    if field["type"] == "text":
        if len(value) > 120:
            raise ValueError(f"{label}最多 120 字符。")
        if field.get("choices") and value not in field["choices"]:
            raise ValueError(f"{label}应为 {' / '.join(field['choices'])}。")
        return value
    try:
        number = float(value)
    except ValueError as exc:
        raise ValueError(f"{label}应为数字。") from exc
    if not math.isfinite(number) or number < field.get("min", -math.inf) or number > field.get("max", math.inf):
        raise ValueError(f"{label}超出允许范围。")
    return 0.0 if number == 0 else number


def digest(rows):
    payload = json.dumps(rows, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(payload.encode()).hexdigest()


def spreadsheet_safe(value):
    if isinstance(value, str) and value.lstrip().startswith(("=", "+", "-", "@")):
        return "'" + value
    return value


def render_csv(rows, keys, protect=False):
    target = io.StringIO(newline="")
    writer = csv.DictWriter(target, keys)
    writer.writeheader()
    for row in rows:
        writer.writerow({key: spreadsheet_safe(row[key]) if protect else row[key] for key in keys})
    return target.getvalue()
