"""CLI 文件扫描和按内容复用的本地评分缓存。"""
from dataclasses import asdict
import hashlib
import json
import os
from pathlib import Path
import tempfile

import cv2

from .analysis import analyze_take
from .assembly import assemble, ticks
from .config import Settings
from .media import EXTENSIONS
from .reference import check_weight
from .scoring import cascade_detector

# 评分规则或缓存结构变化时递增。候选与源文件名始终按本次请求生成。
CACHE_VERSION = 1
DEFAULT_CACHE = Path('.takeminer-cache')


def scan(inputs, recursive):
    paths = {}
    errors = []

    def failed(exc):
        errors.append((exc.filename, str(exc)))

    for arg in inputs:
        path = Path(arg).expanduser().absolute()
        if path.is_file():
            paths[path] = None
        elif path.is_dir():
            for base, dirs, names in os.walk(path, onerror=failed):
                dirs.sort()
                for name in sorted(names):
                    child = Path(base) / name
                    if child.suffix.lower() in EXTENSIONS:
                        paths[child] = None
                if not recursive:
                    break
        else:
            errors.append((str(path), f'找不到本地文件或目录：{arg}'))
    if not paths:
        raise ValueError(errors[0][1] if errors else '目录中没有支持的视频文件')
    return paths, errors


def read_cache(path, digest):
    try:
        record = json.loads(path.read_text(encoding='utf-8'))
        if record['hash'] != digest:
            return None
        data = record['analysis']
        if not data['timeline'] or not data['metadata']['duration']:
            return None
        return data
    except (OSError, ValueError, KeyError, TypeError):
        return None


def write_cache(path, digest, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=path.parent) as tmp:
        pending = Path(tmp) / 'entry.json'
        with pending.open('w', encoding='utf-8') as stream:
            json.dump(dict(hash=digest, analysis=data), stream, ensure_ascii=False, allow_nan=False)
        pending.replace(path)


def problems(rows):
    by_tag = {}
    for row in rows:
        for tag in row['tags']:
            if tag in ('人脸检测不可用', '未检出人脸', '采样不足'):
                continue
            spans = by_tag.setdefault(tag, [])
            if spans and spans[-1]['end'] == row['start']:
                spans[-1]['end'] = row['end']
            else:
                spans.append(dict(start=row['start'], end=row['end']))
    return by_tag


def summarize(take, target, cfg, reference=None, reference_weight=0):
    meta = take['metadata']
    best = assemble({'takes': [take], 'reference': reference}, target, cfg=cfg,
                    reference_weight=reference_weight)['candidates'][0]
    usable = sum(s['end'] - s['start'] for s in take['intervals']['usable'])
    return dict(status='ok', id=take['id'], path=take['path'], hash=take['hash'],
                cache_hit=take['cache_hit'], duration=meta['duration'],
                resolution=dict(width=meta['width'], height=meta['height']),
                usable_seconds=round(usable, 6), problem_intervals=problems(take['timeline']),
                best_candidate=best)


def analyze_batch(inputs, cfg=Settings(), *, recursive=False, target_seconds=6,
                  cache_dir=DEFAULT_CACHE, reference=None, reference_weight=0):
    check_weight(reference_weight, reference)
    info = reference.info if reference else None
    if not ticks(target_seconds):
        raise ValueError('目标时长必须大于 0')
    paths, failures = scan(inputs, recursive)
    detector = cascade_detector()
    settings = asdict(cfg)
    signature = json.dumps([CACHE_VERSION, settings, cv2.__version__, detector is not None],
                           sort_keys=True).encode()
    cache = (Path(cache_dir).expanduser() / hashlib.sha256(signature).hexdigest()
             if cache_dir is not None else None)
    memory = {}
    takes, files, errors, warnings = [], [], [], []

    def failed(path, message, digest=None):
        entry = dict(status='error', path=str(path), error=message, hash=digest, cache_hit=False)
        files.append(entry)
        errors.append(entry)

    for path, message in failures:
        failed(path, message)
    for path in paths:
        digest = None
        try:
            if not path.is_file():
                raise ValueError('不是可读取的普通文件')
            before = path.stat()
            with path.open('rb') as stream:
                digest = hashlib.file_digest(stream, 'sha256').hexdigest()
            name = f'T{len(takes)+1}'
            entry = cache / f'{digest}.json' if cache else None
            raw = memory.get(digest)
            if raw is None and entry:
                raw = read_cache(entry, digest)
            hit = raw is not None
            if not hit:
                data = analyze_take(path, cfg, detector, name)
                raw = {k: v for k, v in data.items() if k not in ('path', 'id')}
            take = dict(raw, id=name, path=str(path), hash=digest, cache_hit=hit)
            if reference and 'reference' not in take:
                take = reference.match(path, take, cfg)
            after = path.stat()
            if (before.st_size, before.st_mtime_ns, before.st_ino) != (
                    after.st_size, after.st_mtime_ns, after.st_ino):
                raise ValueError('分析期间源文件发生变化，请重新运行')
            summary = summarize(take, target_seconds, cfg, info, reference_weight)
            if reference:
                summary['reference'] = take['reference']
            if entry:
                # 批内可复用同一参考图的匹配，磁盘只缓存原始质量数据。
                memory[digest] = take
                if not hit:
                    try:
                        write_cache(entry, digest, raw)
                    except OSError as exc:
                        warnings.append(f'缓存写入失败，仍返回评分：{exc}')
            takes.append(take)
            files.append(summary)
        except Exception as exc:
            # 文件是批处理的故障边界，保留其余素材及可读错误。
            failed(path, str(exc), digest)
    result = dict(version=1, settings=settings, takes=takes, files=files, errors=errors,
                warnings=warnings, target_seconds=target_seconds, hash_algorithm='sha256',
                summary=dict(total=len(files), succeeded=len(takes), failed=len(errors),
                             cache_hits=sum(t['cache_hit'] for t in takes)))
    if reference:
        result.update(reference=info, reference_weight=reference_weight)
    return result
