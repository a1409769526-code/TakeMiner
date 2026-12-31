"""CLI、Web 共用的剪辑交付文件与按整次生成计费的估算。"""
import csv
from decimal import Decimal, ROUND_CEILING, ROUND_HALF_UP
from fractions import Fraction
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import xml.etree.ElementTree as ET

from .reshoot import reshoot_suggestions
from .render import render

FORMATS = ('mp4', 'edl', 'fcpxml', 'json', 'csv')
FORMULA = ('估算：回收秒数 = 所选方案各段时长之和；避免重生成次数 = '
           '向上取整(回收秒数 ÷ 单次生成秒数)；节省 = 避免重生成次数 × 单次成本。')


def estimate(plan, cost=0, generation_seconds=5):
    price, seconds = Decimal(str(cost)), Decimal(str(generation_seconds))
    if not price.is_finite() or not 0 <= price <= 10**12 or not seconds.is_finite() or seconds <= 0:
        raise ValueError('单次成本须为非负数，单次生成时长须大于零')
    recovered = sum(Decimal(str(c['end'])) - Decimal(str(c['start'])) for c in plan['clips'])
    count = int((recovered / seconds).to_integral_value(rounding=ROUND_CEILING))
    return dict(label='估算', unit='积分', cost_per_generation=float(price),
                generation_seconds=float(seconds), recovered_seconds=float(recovered),
                avoided_generations=count, estimated_savings=float(price * count), formula=FORMULA)


def edl(plan, takes, fps):
    def frames(sec):
        return int((Decimal(str(sec)) * fps).to_integral_value(rounding=ROUND_HALF_UP))

    def tc(n):
        seconds, frame = divmod(n, fps)
        minutes, sec = divmod(seconds, 60)
        hours, minute = divmod(minutes, 60)
        return f'{hours:02}:{minute:02}:{sec:02}:{frame:02}'

    lines = ['TITLE: TakeMiner', 'FCM: NON-DROP FRAME', f'* FPS: {fps}', '']
    offset = 0
    for i, clip in enumerate(plan['clips'], 1):
        key = clip['take']
        take = takes[key]
        start, end = frames(clip['start']), frames(clip['end'])
        if end <= start:
            raise ValueError('片段短于 EDL 可表示的帧长，请提高帧率或调整切点')
        out = offset + end - start
        name = ' '.join(Path(take['path']).name.splitlines())
        lines += [f'{i:03}  {key:<8} V     C        {tc(start)} {tc(end)} {tc(offset)} {tc(out)}',
                  f'* FROM CLIP NAME: {name}', '']
        offset = out
    return '\n'.join(lines)


def fcpxml(plan, takes, fps, paths):
    def sec(value):
        return f'{value}s'

    root = ET.Element('fcpxml', version='1.10')
    resources = ET.SubElement(root, 'resources')
    ET.SubElement(resources, 'format', id='r1', frameDuration=f'1/{fps}s', width='1280', height='720')
    refs = {}
    for key in dict.fromkeys(c['take'] for c in plan['clips']):
        take = takes[key]
        meta = take['metadata']
        ref = f'r{len(refs)*2 + 2}'
        refs[key] = ref
        rate = Fraction(str(meta['fps'] or fps)).limit_denominator(1001)
        ET.SubElement(resources, 'format', id=ref+'f', frameDuration=sec(1/rate),
                      width=str(meta['width']), height=str(meta['height']))
        asset = ET.SubElement(resources, 'asset', id=ref, name=Path(take['path']).name, start='0s',
                              duration=sec(Fraction(str(meta['duration']))), format=ref+'f',
                              hasVideo='1', hasAudio=str(int(bool(meta['audio_tracks']))))
        ET.SubElement(asset, 'media-rep', kind='original-media', src=paths[key].resolve().as_uri())
    library = ET.SubElement(root, 'library')
    event = ET.SubElement(library, 'event', name='TakeMiner')
    project = ET.SubElement(event, 'project', name='废片回收')
    seq = ET.SubElement(project, 'sequence', format='r1', tcStart='0s', tcFormat='NDF')
    spine = ET.SubElement(seq, 'spine')
    offset = Fraction(0)
    for c in plan['clips']:
        start = Fraction(str(c['start']))
        duration = Fraction(str(c['end'])) - start
        ET.SubElement(spine, 'asset-clip', name=c['take'], ref=refs[c['take']],
                      offset=sec(offset), start=sec(start), duration=sec(duration))
        offset += duration
    seq.set('duration', sec(offset))
    ET.indent(root)
    return '<?xml version="1.0" encoding="UTF-8"?>\n<!DOCTYPE fcpxml>\n' + ET.tostring(root, encoding='unicode')


def export_candidate(report, plans, index, fmt, output, *, fps=25, cost=0, generation_seconds=5,
                     sources=None):
    """index 从零开始。Web 的 sources 仅由服务端清单提供。"""
    if fmt not in FORMATS or not 0 <= index < len(plans['candidates']):
        raise ValueError('导出格式或候选序号无效')
    if type(fps) is not int or not 1 <= fps <= 60:
        raise ValueError('请使用 1 至 60 之间的整数帧率')
    plan = plans['candidates'][index]
    stats = estimate(plan, cost, generation_seconds)
    takes = {t['id']: t for t in report['takes']}
    paths = {k: Path(sources[k] if sources else t['path']) for k, t in takes.items()}
    for clip in plan['clips']:
        t = takes.get(clip['take'])
        if not t or not 0 <= clip['start'] < clip['end'] <= t['metadata']['duration'] + 1e-6:
            raise ValueError('候选片段与分析报告不匹配')
    output = Path(output)
    if output.resolve() in {p.resolve() for p in paths.values()}:
        raise ValueError('禁止覆盖源视频')
    output.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=output.parent) as temp:
        dest = Path(temp) / ('take.'+fmt)
        if fmt == 'mp4':
            render({k: dict(t, path=paths[k].resolve()) for k, t in takes.items()},
                   plan, dest, fps=fps, size=(1280, 720))
        elif fmt == 'csv':
            with dest.open('w', encoding='utf-8-sig', newline='') as stream:
                writer = csv.writer(stream)
                writer.writerow(['take', '起始秒', '结束秒', '分数', '标签', '原因'])
                for t in takes.values():
                    for row in t['timeline']:
                        writer.writerow([t['id'], row['start'], row['end'], row['score'],
                                         ' / '.join(row['tags']), '。'.join(row['reasons'])])
        else:
            if fmt == 'json':
                # 字幕是源时间轴的共用结果，在导出报告顶层只写一次。
                analysis, options = report.copy(), plans.copy()
                subtitles = analysis.pop('subtitles', None) or options.get('subtitles')
                options.pop('subtitles', None)
                analysis.pop('reshoot_suggestions', None)
                options.pop('reshoot_suggestions', None)
                payload = dict(analysis=analysis, plans=options, candidate=index+1,
                               selected=plan, cost=stats, fps=fps)
                if subtitles is not None:
                    payload['subtitles'] = subtitles
                payload['reshoot_suggestions'] = reshoot_suggestions(
                    dict(analysis, subtitles=subtitles or {}), options)
                content = json.dumps(payload, ensure_ascii=False, indent=2, allow_nan=False)
            elif fmt == 'edl':
                content = edl(plan, takes, fps)
            else:
                content = fcpxml(plan, takes, fps, paths)
            dest.write_text(content+'\n', encoding='utf-8')
        dest.replace(output)
    return stats
