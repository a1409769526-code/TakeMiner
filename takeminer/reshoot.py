"""按同镜源时间找替代缺口，候选结果只用于判断取用情况和成片时长。"""
from collections import defaultdict

from .assembly import SECOND, ticks

SKIP_TAGS = {'人脸检测不可用', '未检出人脸', '采样不足'}


def gaps(takes):
    """扫描半开区间的边界。任一覆盖该时刻的非崩坏片均视为潜在替代。"""
    events = defaultdict(dict)
    for take in takes:
        for row in take['timeline']:
            events[ticks(row['start'])][take['id']] = row
            events[ticks(row['end'])][take['id']] = None
    active = {}
    gap = None
    times = sorted(events)
    for at, until in zip(times, times[1:]):
        for key, row in events[at].items():
            if row is None:
                active.pop(key, None)
            else:
                active[key] = row
        if active and all(r.get('state') == 'broken' for r in active.values()):
            if gap is None:
                gap = dict(start=at, takes=set(), tags=set())
            gap['end'] = until
            gap['takes'].update(active)
            for row in active.values():
                gap['tags'].update(row.get('tags', ()))
        elif gap:
            yield gap
            gap = None
    if gap:
        yield gap


def suggestion(shot, start, end, reasons, priority, scope, *, timeline='source',
               takes=(), blocks=(), affected=()):
    a, b = start / SECOND, end / SECOND
    seconds = (end - start) / SECOND
    axis = '源片' if timeline == 'source' else '成片'
    tips = []
    for tags, tip in [
        ({'黑帧', '过曝', '欠曝', '亮度跳变'}, '稳定曝光，保留明暗细节'),
        ({'模糊'}, '保持主体合焦'),
        ({'疑似冻结', '疑似硬切', '运动过强', '疑似抖动'}, '保持动作连贯、运镜平稳'),
        ({'色彩跳变'}, '使白平衡与前后画面一致'),
    ]:
        if tags.intersection(reasons):
            tips.append(tip)
    if blocks:
        tips.append('对齐字幕第' + '、'.join(map(str, blocks)) + '块的时间')
    tips.append('与前后片段自然衔接')
    prompt = (f'【启发式补拍建议】{shot or "未分镜"} · {axis} {a}–{b} 秒。{scope}。'
              f'需复核{"、".join(reasons)}。\n'
              f'请补拍 {seconds} 秒。画面［待填］，动作［待填］，光线［待填］，构图［待填］。'
              + '，'.join(tips) + '。')
    return dict(shot_id=shot, timeline=timeline, start=a, end=b, suggested_seconds=seconds,
                priority=priority, reasons=reasons, scope=scope, take_ids=sorted(takes),
                subtitle_blocks=list(blocks), affected_candidates=list(affected),
                heuristic=True, prompt=prompt)


def reshoot_suggestions(report, plans=None):
    plans = plans or {}
    candidates = plans.get('candidates', [])
    groups = defaultdict(list)
    assignments = report.get('board', {}).get('groups', {})
    for take in report['takes']:
        shot = report.get('shot', {}).get('id') or assignments.get(take['id'], '')
        groups[shot].append(take)
    cues = report.get('subtitles', {}).get('entries', [])
    items = []
    for shot, takes in groups.items():
        for gap in gaps(takes):
            a, b = gap['start'], gap['end']
            ids = gap['takes']
            blocks = [c['block'] for c in cues if ticks(c['start']) < b and ticks(c['end']) > a
                      and any(c['takes'].get(k, {}).get('needs_reshoot') for k in ids)]
            affected = [i for i, p in enumerate(candidates, 1)
                        if any(c['take'] in ids and ticks(c['start']) < b and ticks(c['end']) > a
                               for c in p['clips'])]
            reasons = sorted(gap['tags'] - SKIP_TAGS) or ['画面或声音评分崩坏']
            used_by_all = bool(affected) and len(affected) == len(candidates)
            if blocks:
                reasons.append('字幕覆盖区崩坏')
                scope = '保留这段字幕时无同时间替代'
            elif used_by_all:
                scope = '现有候选均用到此处，未找到同时间替代'
            else:
                scope = '仅在需要保留原时序时补拍，同时间无替代'
            priority = '高' if blocks or used_by_all else '中'
            items.append(suggestion(shot, a, b, reasons, priority, scope, takes=ids,
                                    blocks=blocks, affected=affected))

    if candidates and plans.get('target'):
        longest = max(ticks(p['duration']) for p in candidates)
        target = ticks(plans['target'])
        if longest < target:
            shot = next(iter(groups)) if len(groups) == 1 else '跨镜方案'
            items.append(suggestion(shot, longest, target, ['候选时长不足'], '高',
                                    '所有候选均未达到目标时长，请先复核区间限制',
                                    timeline='output', affected=range(1, len(candidates) + 1)))
    return sorted(items, key=lambda x: x['priority'] != '高')
