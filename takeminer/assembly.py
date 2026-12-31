"""对已评分的时间轴做无损规划。内部用整数微秒表示半开区间。"""
from bisect import bisect_right
from dataclasses import dataclass
import math

from .config import Settings
from .reference import check_weight

SECOND = 1_000_000


def ticks(value):
    if not math.isfinite(value) or value < 0:
        raise ValueError("时间必须是非负有限数")
    return round(value * SECOND)


@dataclass(frozen=True)
class Piece:
    take: str
    start: int
    end: int
    score: float
    metrics: dict
    locked: bool = False


def split(takes, locks, excludes, reference_weight=0):
    limits = {t['id']: ticks(t['timeline'][-1]['end']) for t in takes}
    if len(limits) != len(takes):
        raise ValueError("take 编号重复")
    rules = {key: [] for key in limits}
    for items, locked in [(locks, True), (excludes, False)]:
        for key, start, end in items:
            a, b = ticks(start), ticks(end)
            if key not in limits or not 0 <= a < b <= limits[key]:
                raise ValueError(f"区间 {key}:{start}:{end} 无效，请核对编号及已评分时长")
            rules[key].append((a, b, locked))
    pieces = []
    for take in takes:
        key = take['id']
        cursor = 0
        for row in take['timeline']:
            left, right = ticks(row['start']), ticks(row['end'])
            if left != cursor or left >= right or not 0 <= row['score'] <= 100:
                raise ValueError(f"{key} 时间轴不连续或分数无效")
            score = row['score']
            if reference_weight:
                match = row.get('reference_score')
                if match is None or not 0 <= match <= 100:
                    raise ValueError(f"{key} 缺少有效的参考图匹配分")
                score = (1 - reference_weight) * score + reference_weight * match
            cursor = right
            cuts = sorted({left, right} | {x for a, b, _ in rules[key] for x in (a, b) if left < x < right})
            for a, b in zip(cuts, cuts[1:]):
                flags = {lock for l, r, lock in rules[key] if l <= a and b <= r}
                if len(flags) > 1:
                    raise ValueError(f"{key} 锁定和排除区间重叠")
                if False not in flags:
                    pieces.append(Piece(key, a, b, score, row.get('metrics', {}), bool(flags)))
    return pieces


def continuity(left, right):
    """片边界采样的外观、主脸位置、音量距离，返回 0–1。"""
    color = sum(abs(a - b) for a, b in zip(left.get('bgr', ()), right.get('bgr', ()))) / 765
    luma = abs(left.get('luma', 0) - right.get('luma', 0)) / 255
    a, b = left.get('face'), right.get('face')
    face = 0
    if a and b:
        if a['center'] and b['center']:
            face = min(1, math.dist(a['center'], b['center']))
        elif a['count'] != b['count']:
            face = 1
    a, b = left.get('audio'), right.get('audio')
    sound = min(1, abs(a['rms_db'] - b['rms_db']) / 40) if a and b else float(bool(a) != bool(b))
    return (color + luma) * 0.35 + face * 0.2 + sound * 0.1


@dataclass(frozen=True)
class Plan:
    clips: tuple = ()
    duration: int = 0
    total: float = 0
    penalty: float = 0
    tail: dict | None = None
    multi: bool = False

    def append(self, piece, length, cfg):
        clips = self.clips
        penalty = self.penalty
        if clips and clips[-1][0] == piece.take and clips[-1][2] == piece.start:
            clips = clips[:-1] + ((piece.take, clips[-1][1], piece.start + length),)
        else:
            if clips:
                penalty += cfg.continuity_weight * continuity(self.tail, piece.metrics)
            clips += ((piece.take, piece.start, piece.start + length),)
        return Plan(clips, self.duration + length, self.total + length * piece.score,
                    penalty, piece.metrics, self.multi or clips[0][0] != piece.take)

    def cost(self, cfg):
        return max(0, len(self.clips) - 1) * cfg.join_penalty + self.penalty

    def rank(self, target, cfg):
        # 相同目标下可加的收益，时长缺口按目标占比计罚。
        return (self.total + (target - self.duration) * (100 - cfg.missing_penalty)) / target - self.cost(cfg)

    def export(self, target, cfg):
        kind = 'multi_take' if self.multi else 'single_take' if len(self.clips) == 1 else 'single_take_cuts'
        return dict(kind=kind, score=round(self.rank(target, cfg), 3),
                    quality=round(self.total / self.duration, 3), duration=self.duration / SECOND,
                    shortfall=(target - self.duration) / SECOND, continuity_cost=round(self.penalty, 3),
                    cut_cost=(len(self.clips) - 1) * cfg.join_penalty,
                    clips=[dict(take=k, start=a / SECOND, end=b / SECOND) for k, a, b in self.clips])


def single_windows(pieces, target, required):
    """连续窗口的积分在评分边界间为线性，检查左右端点经过边界的所有位置。"""
    runs = []
    for p in pieces:
        if not runs or runs[-1][-1].take != p.take or runs[-1][-1].end != p.start:
            runs.append([])
        runs[-1].append(p)
    for run in runs:
        locked = [p for p in run if p.locked]
        if sum(p.end - p.start for p in locked) != required:
            continue
        edges = [run[0].start]
        sums = [0]
        for p in run:
            edges.append(p.end)
            sums.append(sums[-1] + p.score * (p.end - p.start))

        def integral(x):
            j = min(len(run) - 1, bisect_right(edges, x) - 1)
            return sums[j] + run[j].score * (x - edges[j])

        length = min(target, edges[-1] - edges[0])
        for a in sorted(set(edges) | {x - length for x in edges}):
            b = a + length
            if a < edges[0] or b > edges[-1]:
                continue
            if locked and (a > locked[0].start or b < locked[-1].end):
                continue
            yield Plan(((run[0].take, a, b),), length, integral(b) - integral(a))


def montages(pieces, target, required, cfg):
    """按导入顺序扫描，分桶保留高分路径。锁定耗时预留，任何路径都不能跳过锁定片。"""
    plans = [Plan()]
    bucket = max(1, target // 160)
    remaining = required
    for p in pieces:
        size = p.end - p.start
        if p.locked:
            remaining -= size
        best = {}

        def keep(plan, connected):
            key = (plan.duration // bucket, connected, plan.multi, plan.duration == target)
            choices = best.setdefault(key, [])
            choices.append(plan)
            choices.sort(key=lambda x: x.rank(target, cfg), reverse=True)
            del choices[2:]

        for plan in plans:
            if not p.locked:
                keep(plan, False)
            length = min(size, target - plan.duration - remaining)
            if length:
                keep(plan.append(p, length, cfg), length == size)
                # 目标比单个采样片还短时，也给跨 take 留出一个切点。
                if not plan.duration and not required and 1 < target <= size:
                    keep(plan.append(p, target // 2, cfg), False)
        plans = [p for group in best.values() for p in group]
    return [plan for plan in plans if plan.duration and len(plan.clips) > 1]


def matched_scores(plan, timelines):
    """按源片实际取用时长回算两项原始分，含只取部分的首尾片。"""
    quality = match = 0
    positions = {}
    for key, start, end in plan.clips:
        rows = timelines[key]
        i = positions.get(key, 0)
        while i < len(rows) and ticks(rows[i]['start']) < end:
            row = rows[i]
            right = ticks(row['end'])
            length = min(end, right) - max(start, ticks(row['start']))
            if length > 0:
                quality += length * row['score']
                match += length * row['reference_score']
            if right > end:
                break
            i += 1
        positions[key] = i
    return dict(quality=round(quality / plan.duration, 3),
                reference_score=round(match / plan.duration, 3))


def assemble(report, target, locks=(), excludes=(), cfg=None, *, reference_weight=0):
    """约束为 (take_id, start_seconds, end_seconds) 的可迭代对象。"""
    target = ticks(target)
    if not target:
        raise ValueError("目标时长必须大于 0")
    cfg = cfg or Settings(**report.get('settings', {}))
    check_weight(reference_weight, report.get('reference'))
    pieces = split(report['takes'], locks, excludes, reference_weight)
    required = sum(p.end - p.start for p in pieces if p.locked)
    if not pieces:
        raise ValueError("没有可供拼镜的片段，请调整排除区间")
    if required > target:
        raise ValueError("锁定区间总时长超过目标时长")
    singles = list(single_windows(pieces, target, required))
    cuts = montages(pieces, target, required, cfg)

    def priority(plan):
        return plan.duration == target, plan.rank(target, cfg)

    ranked = sorted(singles + cuts, key=priority, reverse=True)
    chosen = []
    # 各保留最佳连续单条和跨源方案，剩余名额按综合表现补足。
    for group in (singles, [p for p in cuts if p.multi]):
        if group:
            chosen.append(max(group, key=priority))
    for plan in ranked:
        if len(chosen) == 3:
            break
        if all(p.clips != plan.clips for p in chosen):
            chosen.append(plan)
    chosen.sort(key=priority, reverse=True)
    warnings = []
    if not singles:
        warnings.append('约束下没有可行的单条连续方案')
    if len(chosen) < 3:
        warnings.append('仅列出找到的不同方案，素材或约束可能限制了候选数量')
    candidates = [p.export(target, cfg) for p in chosen]
    result = dict(target=target / SECOND, sources={t['id']: t['path'] for t in report['takes']},
                  warnings=warnings, candidates=candidates)
    if report.get('reference'):
        timelines = {t['id']: t['timeline'] for t in report['takes']}
        for plan, candidate in zip(chosen, candidates):
            candidate.update(matched_scores(plan, timelines))
        result.update(reference=report['reference'], reference_weight=reference_weight)
    return result
