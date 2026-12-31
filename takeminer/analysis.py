"""CLI 和后续 Web 端共用的本地接口。"""
from dataclasses import asdict
from pathlib import Path
from .config import Settings
from .media import probe, collect, audio_reader, video_reader
from .scoring import cascade_detector, measure, score


def intervals(timeline, state):
    merged = []
    for row in timeline:
        if row['state'] != state:
            continue
        if merged and merged[-1]['end'] == row['start']:
            merged[-1]['end'] = row['end']
        else:
            merged.append(dict(start=row['start'], end=row['end']))
    return merged


def analyze_take(path, cfg, detector, name):
    path = Path(path).resolve()
    meta = probe(path)
    warnings = []
    if not meta['audio_tracks']:
        warnings.append('无音轨，跳过声音评分')
    elif len(meta['audio_tracks']) > 1:
        warnings.append('仅分析第一条音轨')
    if meta['fps'] and meta['fps'] * cfg.step < cfg.samples:
        warnings.append('源帧率低于采样率，重复采样可能误判冻结')
    rows = []
    previous, prev = None, {}
    with video_reader(path, meta, cfg) as read, audio_reader(path, meta, cfg) as sound:
        i = 0
        while True:
            frames = []
            for _ in range(cfg.samples):
                frame = read()
                if frame is None:
                    break
                frames.append(frame)
            if not frames:
                break
            start = round(i * cfg.step, 8)
            end = min(round((i + 1) * cfg.step, 8), meta['duration'])
            if end <= start:
                break
            m, previous = measure(frames, previous, detector, cfg)
            m.update(audio=sound(start, end) if sound else None, has_audio=bool(sound))
            points, tags, reasons = score(m, prev, cfg)
            state = 'usable' if points >= cfg.usable_score else 'broken' if points < cfg.broken_score else 'review'
            rows.append(dict(start=start, end=end, score=points, state=state,
                             tags=tags, reasons=reasons, metrics=m))
            prev = m
            i += 1
    if not rows:
        raise ValueError(f"{path.name} 未解出任何视频帧")
    # WebM 的毫秒时基可能使容器终点多出 1 ms。
    if meta['duration'] - rows[-1]['end'] <= 0.00101:
        rows[-1]['end'] = meta['duration']
    else:
        warnings.append('视频解码提前结束，未评分的尾部不参与拼镜')
    if detector is None:
        status = 'unavailable'
        warnings.append('OpenCV 级联接口或 XML 不可用，未做人脸检测')
    elif not any(r['metrics']['face']['count'] for r in rows):
        status = 'no_faces'
        warnings.append('全片未检出人脸，未评价人脸稳定性')
    else:
        status = 'detected'
    mean = sum((r['end'] - r['start']) * r['score'] for r in rows) / rows[-1]['end']
    return dict(id=name, path=str(path), metadata=meta, warnings=warnings, face_status=status,
                score=round(mean, 2), timeline=rows,
                intervals={s: intervals(rows, s) for s in ('usable', 'review', 'broken')})


def analyze(inputs, cfg=Settings(), detector=None):
    if detector is None:
        detector = cascade_detector()
    takes = [analyze_take(p, cfg, detector, f'T{i}') for i, p in enumerate(collect(inputs), 1)]
    return dict(version=1, settings=asdict(cfg), takes=takes)
