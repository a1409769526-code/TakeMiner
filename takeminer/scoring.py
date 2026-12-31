"""画面特征和可解释的启发式评分。检测器接收灰度图，返回像素坐标 xywh 列表。"""
from pathlib import Path
import math

import cv2
import numpy as np


def cascade_detector():
    folder = getattr(getattr(cv2, 'data', None), 'haarcascades', '')
    xml = Path(folder) / 'haarcascade_frontalface_default.xml'
    if not hasattr(cv2, 'CascadeClassifier') or not folder or not xml.is_file():
        return None
    try:
        cascade = cv2.CascadeClassifier(str(xml))
    except cv2.error:
        return None
    if cascade.empty():
        return None
    return lambda gray: cascade.detectMultiScale(gray, 1.1, 5, minSize=(20, 20))


def face_features(gray, detector):
    if detector is None:
        return None
    h, w = gray.shape
    boxes = list(detector(gray))
    result = dict(count=len(boxes), area=0, center=None)
    if boxes:
        x, y, fw, fh = map(float, max(boxes, key=lambda b: b[2] * b[3]))
        result.update(area=round(fw * fh / (w * h), 5),
                      center=[round((x + fw / 2) / w, 4), round((y + fh / 2) / h, 4)])
    return result


def measure(frames, previous, detector, cfg):
    """previous 只用于跨片比较，冻结仅检查片内，避免把上一片的动作算入。"""
    levels, sharpness, white, black, colors = [], [], [], [], []
    changes, shifts = [], []
    cut = brightness = chroma = 0.0
    face = None
    for i, image in enumerate(frames):
        gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
        if i == len(frames) // 2:
            face = face_features(gray, detector)
        level = float(gray.mean())
        color = image.mean(axis=(0, 1))
        levels.append(level)
        colors.append(color)
        white.append(np.mean(gray >= cfg.white_level))
        black.append(np.mean(gray <= cfg.black_level))
        sharpness.append(cv2.Laplacian(gray, cv2.CV_32F).var())
        hist = np.bincount((gray >> 4).ravel(), minlength=16) / gray.size
        if previous is not None:
            pg, pl, pc, ph = previous
            diff = float(cv2.absdiff(pg, gray).mean())
            distance = np.abs(hist - ph).sum() / 2
            brightness = max(brightness, abs(level - pl))
            # 纯黑、纯白缺少可靠色度，保留亮度和硬切信号，避免重复扣色彩分。
            if cfg.dark_level <= min(level, pl) and max(level, pl) <= cfg.bright_level:
                chroma = max(chroma, float(np.max(np.abs((color - level) - (pc - pl)))))
            if distance >= cfg.cut_histogram:
                cut = max(cut, diff)
            if i:
                changes.append(diff)
                shift, response = cv2.phaseCorrelate(pg.astype('f'), gray.astype('f'))
                if response >= cfg.phase_response:
                    shifts.append(np.array(shift) / gray.shape[::-1])
        previous = gray, level, color, hist
    reversal = max((min(np.linalg.norm(a), np.linalg.norm(b))
                    for a, b in zip(shifts, shifts[1:]) if np.dot(a, b) < 0), default=0)
    metrics = dict(luma=np.mean(levels), black_fraction=max(black), white_fraction=max(white),
                   sharpness=np.median(sharpness), diff=max(changes, default=0),
                   cut_diff=cut, brightness_delta=brightness, color_delta=chroma,
                   shift=max(map(np.linalg.norm, shifts), default=0), reversal=reversal)
    return dict({k: round(float(v), 4) for k, v in metrics.items()},
                samples=len(frames), bgr=np.mean(colors, axis=0).round(2).tolist(), face=face), previous


def score(m, prev, cfg):
    tags, reasons = [], []
    points = 100

    def flag(tag, reason, cost):
        nonlocal points
        tags.append(tag)
        reasons.append(reason)
        points -= cost

    flat = False
    if m['black_fraction'] >= cfg.clipped_area:
        flag('黑帧', f"单帧暗像素最高占 {m['black_fraction']:.0%}", 95)
        flat = True
    elif m['luma'] < cfg.dark_level:
        flag('欠曝', f"平均亮度仅 {m['luma']:.1f}/255", 36)
    if m['white_fraction'] >= cfg.clipped_area or m['luma'] >= cfg.bright_level:
        flag('过曝', f"平均亮度 {m['luma']:.1f}，高光溢出最高占 {m['white_fraction']:.0%}", 65)
        flat = True
    if not flat:
        if m['sharpness'] < cfg.blur_variance:
            flag('模糊', f"拉普拉斯方差中位数只有 {m['sharpness']:.1f}", 60)
        if m['samples'] < 2:
            flag('采样不足', '片内只有一帧，无法判断冻结或抖动', 0)
        elif m['diff'] <= cfg.frozen_diff:
            flag('疑似冻结', f"片内相邻帧最大平均差仅 {m['diff']:.2f}，也可能是静态构图", 60)
        elif m['diff'] < cfg.still_diff:
            flag('近静止', f"片内相邻帧最大平均差 {m['diff']:.2f}", 10)
        elif m['diff'] >= cfg.motion_diff or m['shift'] >= cfg.shift_ratio:
            flag('运动过强', f"帧差最高 {m['diff']:.1f}，全局位移最高 {m['shift']:.1%}", 35)
        if m['reversal'] >= cfg.shake_ratio:
            flag('疑似抖动', f"相邻反向位移均达到 {m['reversal']:.1%}", 35)
    if m['cut_diff'] >= cfg.cut_diff:
        flag('疑似硬切', f"亮度分布突变且帧差达 {m['cut_diff']:.1f}", 32)
    if m['brightness_delta'] >= cfg.brightness_jump:
        flag('亮度跳变', f"相邻画面亮度相差 {m['brightness_delta']:.1f}", 14)
    if m['color_delta'] >= cfg.color_jump:
        flag('色彩跳变', f"去亮度后通道均值变化达 {m['color_delta']:.1f}", 32)

    face, old = m['face'], prev.get('face')
    if face is None:
        flag('人脸检测不可用', '缺少级联接口或模型，跳过人脸评分', 0)
    elif not face['count']:
        if old and old['count']:
            flag('人脸消失', '上一片有人脸，本片未检出，可能漏检', 18)
        flag('未检出人脸', '跳过人脸大小和位置评分', 0)
    else:
        if face['area'] < cfg.face_min_area:
            flag('人脸偏小', f"最大人脸占画面 {face['area']:.1%}", 8)
        if old and old['count']:
            if face['count'] != old['count']:
                flag('人脸数量变化', f"检出数量从 {old['count']} 变为 {face['count']}", 8)
            offset = math.dist(face['center'], old['center'])
            if offset >= cfg.face_shift:
                flag('人脸位置跳变', f"最大人脸中心移动 {offset:.1%}（归一化坐标）", 18)
            if max(face['area'], old['area']) >= cfg.face_area_ratio * min(face['area'], old['area']):
                flag('人脸大小跳变', f"最大人脸占比从 {old['area']:.1%} 变为 {face['area']:.1%}", 10)

    audio, before = m['audio'], prev.get('audio')
    if audio:
        db = audio['rms_db']
        if db <= cfg.silence_db:
            flag('静音', f"均方根音量 {db} dBFS", 18)
        elif db <= cfg.quiet_db:
            flag('响度偏低', f"均方根音量 {db} dBFS", 12)
        elif db >= cfg.loud_db:
            flag('响度过高', f"均方根音量 {db} dBFS", 16)
        if audio['clipped'] >= cfg.clip_fraction:
            flag('疑似爆音', f"接近满幅的采样占 {audio['clipped']:.2%}", 36)
        if before and min(db, before['rms_db']) > cfg.silence_db:
            delta = abs(db - before['rms_db'])
            if delta >= cfg.level_jump_db:
                flag('响度跳变', f"相邻片音量变化 {delta:.1f} dB", 12)
    elif m.get('has_audio'):
        flag('音频缺段', '有音轨，本片没有音频样本', 18)
    if points == 100:
        reasons.insert(0, '已检测项目未见扣分问题')
    return max(0, points), tags, reasons
