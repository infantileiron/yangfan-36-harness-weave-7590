import numpy as np

from .gauges import physical_tension

FEATURES = ("tension", "opening", "repeat")


def feature_row(row):
    """张力统一换算到旧尺物理口径，开口与周期为直接测量量。"""
    return [
        physical_tension(row["tension"], row.get("gauge", "旧尺")),
        row["opening"],
        row["repeat"],
    ]


class WeaveFeatures:
    def __init__(self, train):
        raw = self.raw(train)
        self.center = raw.mean(axis=0)
        self.scale = raw.std(axis=0)
        if (self.scale < 1e-6).any():
            raise ValueError("训练批在张力、开口和纹样周期上都需有非零变化。")

    @staticmethod
    def raw(rows):
        return np.array([feature_row(row) for row in rows])

    def transform(self, rows, crossed):
        values = (self.raw(rows) - self.center) / self.scale
        if not crossed:
            return values
        tension, opening, repeat = values.T
        return np.column_stack((values, tension * opening, opening * repeat))
