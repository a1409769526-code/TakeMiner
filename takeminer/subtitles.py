"""把同一份 SRT 按各 take 的源时间对齐到已评分时间片。"""
from bisect import bisect_right
from pathlib import Path
import re

from .assembly import SECOND, ticks

# 允许省略小时、毫秒，逗号和小数点均按十进制小数处理。
STAMP = r'(?:\d{1,4}:)?\d{1,2}:\d{1,2}(?:[.,]\d{1,6})?'
TIMING = re.compile(rf'({STAMP})\s*(?:--?>|→)\s*({STAMP})(?:\s+\w+:\S+)*')


def _time(stamp):
    clock, _, fraction = stamp.replace(',', '.').partition('.')
    parts = [int(n) for n in clock.split(':')]
    minutes, seconds = parts[-2:]
    hours = parts[0] if len(parts) == 3 else 0
    if minutes >= 60 or seconds >= 60:
        raise ValueError('分或秒超出范围')
    return (hours*3600 + minutes*60 + seconds)*SECOND + int(fraction.ljust(6, '0'))


def parse_srt(raw, name='subtitles.srt'):
    if Path(name).suffix.lower() != '.srt':
        raise ValueError('请选择 .srt 字幕文件')
    if isinstance(raw, bytes):
        encoding = 'utf-16' if raw.startswith((b'\xff\xfe', b'\xfe\xff')) else 'utf-8-sig'
        try:
            raw = raw.decode(encoding)
        except UnicodeError as exc:
            raise ValueError('字幕编码无法读取，请另存为 UTF-8') from exc
    text = raw.lstrip('\ufeff').replace('\r\n', '\n').replace('\r', '\n').strip()
    entries, errors = [], []
    for block, content in enumerate(re.split(r'\n(?:[ \t]*\n)+', text), 1):
        lines = content.strip().splitlines()
        number = lines.pop(0).strip() if lines and lines[0].strip().isdecimal() else None
        match = TIMING.fullmatch(lines[0].strip()) if lines else None
        try:
            if not match:
                raise ValueError('缺少有效的起止时间')
            start, end = map(_time, match.groups())
            if end <= start:
                raise ValueError('结束时间须晚于开始时间')
            body = '\n'.join(lines[1:]).strip()
            if not body:
                raise ValueError('缺少字幕正文')
        except ValueError as exc:
            errors.append(dict(block=block, error=str(exc)))
            continue
        entries.append(dict(block=block, number=number, start=start/SECOND, end=end/SECOND, text=body))
    return dict(source=Path(name).name, entries=entries, errors=errors)


def align_subtitles(parsed, takes):
    """以微秒计算半开区间交集。分母仅包括已评分的覆盖部分。"""
    entries = [dict(cue, takes={}) for cue in parsed['entries']]
    for take in takes:
        rows = take['timeline']
        ends = [ticks(r['end']) for r in rows]
        for cue in entries:
            start, end = ticks(cue['start']), ticks(cue['end'])
            durations = dict(usable=0, review=0, broken=0)
            segments = []
            for i in range(bisect_right(ends, start), len(rows)):
                row = rows[i]
                left = max(start, ticks(row['start']))
                if left >= end:
                    break
                right = min(end, ends[i])
                durations[row['state']] += right-left
                segments.append(dict(index=i, start=row['start'], end=row['end'],
                                     state=row['state'], score=row['score'],
                                     overlap_seconds=(right-left)/SECOND))
            covered = sum(durations.values())
            cue['takes'][take['id']] = dict(
                segments=segments, overlap_seconds=covered/SECOND,
                uncovered_seconds=(end-start-covered)/SECOND,
                ratios={k: round(v/covered, 6) if covered else 0 for k, v in durations.items()},
                needs_reshoot=durations['broken'] > 0)
    return dict(parsed, entries=entries)
