"""阈值使用原始像素值、归一化比例、秒及 dBFS。"""
from dataclasses import dataclass, fields
from math import isfinite


@dataclass(frozen=True)
class Settings:
    step: float = 0.5
    samples: int = 4
    long_edge: int = 320
    black_level: float = 15
    dark_level: float = 45
    bright_level: float = 218
    white_level: float = 245
    clipped_area: float = 0.75
    blur_variance: float = 50
    frozen_diff: float = 0.65
    still_diff: float = 1.8
    cut_diff: float = 48
    cut_histogram: float = 0.48
    brightness_jump: float = 40
    color_jump: float = 32
    motion_diff: float = 32
    shift_ratio: float = 0.09
    phase_response: float = 0.25
    shake_ratio: float = 0.035
    face_min_area: float = 0.012
    face_shift: float = 0.14
    face_area_ratio: float = 2.0
    silence_db: float = -55
    quiet_db: float = -36
    loud_db: float = -6
    level_jump_db: float = 12
    clip_peak: float = 0.99
    clip_fraction: float = 0.001
    usable_score: float = 70
    broken_score: float = 45
    join_penalty: float = 5
    continuity_weight: float = 16
    missing_penalty: float = 110

    def __post_init__(self):
        for f in fields(self):
            value = getattr(self, f.name)
            if type(value) not in (int, float) or not isfinite(value):
                raise ValueError(f"{f.name} 必须是有限数值")
            if type(f.default) is int and type(value) is not int:
                raise ValueError(f"{f.name} 必须是整数")
            if not f.name.endswith('_db') and value < 0:
                raise ValueError(f"{f.name} 不能为负")
        if not (0.05 <= self.step <= 60 and 2 <= self.samples <= 32 and 64 <= self.long_edge <= 1280):
            raise ValueError("时间片应为 0.05–60 秒，采样数 2–32，长边 64–1280")
        if not (0 <= self.broken_score < self.usable_score <= 100):
            raise ValueError("需满足 0 ≤ 崩坏分界 < 可用分界 ≤ 100")
        if not (self.black_level < self.dark_level < self.bright_level < self.white_level <= 255
                and self.frozen_diff < self.still_diff and self.silence_db < self.quiet_db < self.loud_db):
            raise ValueError("请检查曝光、静止或音量阈值的顺序")
        for key in ('clipped_area', 'cut_histogram', 'shift_ratio', 'phase_response', 'shake_ratio',
                    'face_min_area', 'face_shift', 'clip_peak', 'clip_fraction'):
            if not 0 < getattr(self, key) <= 1:
                raise ValueError(f"{key} 应在 (0, 1] 内")
