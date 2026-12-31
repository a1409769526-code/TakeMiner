"""CSV / JSON 分镜表及按源文件名、显式指定进行的归组。"""
import csv
import io
import json
import math
from pathlib import Path
import re

ALIASES = {
    'id': ('镜号', '镜头号', 'shot', 'shot_id', 'shot_number', 'id'),
    'target': ('目标时长', '时长', 'target_duration', 'duration', 'target', 'duration_seconds'),
    'dialogue': ('台词', 'dialogue', 'dialog', 'lines'),
    'characters': ('人物', 'characters', 'character', 'cast'),
    'notes': ('备注', 'notes', 'note', 'remarks'),
    'files': ('素材', '文件', 'files', 'takes'),
}


def parse_board(raw, suffix):
    text = raw.decode('utf-8-sig')
    if suffix.lower() == '.csv':
        try:
            rows = list(csv.DictReader(io.StringIO(text), strict=True))
        except csv.Error as exc:
            raise ValueError('CSV 引号或列格式有误') from exc
    elif suffix.lower() == '.json':
        rows = json.loads(text)
        if isinstance(rows, dict):
            rows = rows.get('shots')
    else:
        raise ValueError('分镜表只支持 CSV 或 JSON')
    if not isinstance(rows, list) or not rows:
        raise ValueError('分镜表需要至少一行数据')
    shots, seen = [], set()
    for i, row in enumerate(rows, 1):
        if not isinstance(row, dict) or None in row:
            raise ValueError(f'分镜第 {i} 行格式无效')
        fields = {k.strip().lower().replace(' ', '_'): v for k, v in row.items()}
        shot = {k: next((fields[n] for n in names if n in fields), '') for k, names in ALIASES.items()}
        for k in ('id', 'dialogue', 'characters', 'notes'):
            value = shot[k]
            if isinstance(value, list):
                value = '、'.join(map(str, value))
            shot[k] = '' if value is None else str(value).strip()
        key = shot['id'].casefold()
        if not key or key in seen:
            raise ValueError(f'分镜第 {i} 行缺少镜号或镜号重复')
        seen.add(key)
        try:
            duration = float(shot['target'])
            if not math.isfinite(duration) or duration <= 0:
                raise ValueError
        except (ValueError, TypeError):
            raise ValueError(f'镜号 {key} 的目标时长须为正数（秒）') from None
        shot['target'] = duration
        files = shot['files'] or []
        if isinstance(files, str):
            files = [s.strip() for s in files.split('|') if s.strip()]
        if not isinstance(files, list) or not all(isinstance(s, str) for s in files):
            raise ValueError('素材列应为文件名列表或用 | 分隔的文件名')
        shot['files'] = files
        shots.append(shot)
    return shots


def group_takes(shots, takes, overrides=None):
    """显式覆盖优先，表内文件名次之。多镜号冲突时留待手工指定。"""
    ids = {s['id'] for s in shots}
    groups = {}
    for t in takes:
        name = Path(t['path']).name
        explicit = [s['id'] for s in shots if name in s['files']]
        matches = explicit or [s['id'] for s in shots if re.search(
            r'(?<![A-Za-z0-9])' + re.escape(s['id']) + r'(?![A-Za-z0-9])', Path(name).stem, re.I)]
        groups[t['id']] = matches[0] if len(matches) == 1 else ''
    for key, shot in (overrides or {}).items():
        if key not in groups or (shot and shot not in ids):
            raise ValueError(f'未知素材或镜号：{key} → {shot}')
        groups[key] = shot
    return {'shots': shots, 'groups': groups}


def for_shot(report, shot_id):
    if not shot_id:
        return report
    board = report.get('board', {})
    shot = next((s for s in board.get('shots', []) if s['id'] == shot_id), None)
    if not shot:
        raise ValueError(f'找不到镜号 {shot_id}')
    takes = [t for t in report['takes'] if board['groups'][t['id']] == shot_id]
    if not takes:
        raise ValueError(f'镜号 {shot_id} 没有素材，请先指定归组')
    return dict(report, takes=takes, shot=shot)
