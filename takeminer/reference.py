"""只比较画面外观。匹配结果独立于质量评分和持久化评分缓存。"""
from pathlib import Path
import subprocess

import cv2
import numpy as np

from .media import video_reader

MAX_BYTES = 8 * 1024 * 1024
SIZE = (96, 54)
METHOD = '颜色直方图、灰度结构与边缘的启发式匹配，非语义识别'


def decode_image(data, name):
    if len(data) > MAX_BYTES:
        raise ValueError('参考图不能超过 8 MiB')
    suffix = Path(name).suffix.lower()
    valid = ((suffix in ('.jpg', '.jpeg') and data.startswith(b'\xff\xd8\xff')) or
             (suffix == '.png' and data.startswith(b'\x89PNG\r\n\x1a\n')) or
             (suffix == '.webp' and data.startswith(b'RIFF') and data[8:12] == b'WEBP'))
    if not valid:
        raise ValueError('参考图格式不符，请选择 PNG、JPEG 或 WebP 图片')
    # 压缩文件很小也可能声明巨幅画面，在 OpenCV 分配整图内存前读取尺寸。
    fmt = 'jpeg' if suffix in ('.jpg', '.jpeg') else suffix[1:]
    try:
        probe = subprocess.run(['ffprobe', '-v', 'error', '-f', fmt + '_pipe', '-i', 'pipe:0',
                                '-show_entries', 'stream=width,height', '-of', 'csv=p=0'],
                               input=data, capture_output=True, timeout=5, check=True)
        width, height = map(int, probe.stdout.strip().split(b','))
    except (ValueError, subprocess.SubprocessError) as exc:
        raise ValueError('参考图文件头无效或损坏') from exc
    if not (width > 0 and height > 0 and width * height <= 24_000_000):
        raise ValueError('参考图尺寸无效或超过 2400 万像素')
    try:
        image = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR)
        if image is not None and image.size:
            return cv2.resize(image, SIZE, interpolation=cv2.INTER_AREA)
    except cv2.error:
        pass
    raise ValueError('参考图解码失败，请检查图片是否完整')


def features(frame):
    small = cv2.resize(frame, SIZE, interpolation=cv2.INTER_AREA)
    b, g, r = (small.astype(np.int32) // 32).transpose(2, 0, 1)
    hist = np.bincount((b * 64 + g * 8 + r).ravel(), minlength=512) / b.size
    gray = cv2.cvtColor(small, cv2.COLOR_BGR2GRAY).astype(np.float32)
    edges = np.stack(np.gradient(gray))
    return hist, gray, edges


def similarity(left, right):
    hist, gray, edges = left
    other, image, gradients = right
    color = np.minimum(hist, other).sum()
    # 局部亮度误差对纯色画面也有定义，梯度内积同时比较边缘位置和方向。
    structure = max(0., 1 - float(np.abs(gray - image).mean()) / 100)
    energy = np.sum(edges ** 2 + gradients ** 2, dtype=np.float64)
    contour = max(0., 2 * np.sum(edges * gradients, dtype=np.float64) / energy) if energy else structure
    return round(float(50 * color + 30 * structure + 20 * contour), 3)


class Reference:
    def __init__(self, name, image):
        self.info = dict(source=Path(name).name, method=METHOD)
        self.image = image
        self.features = features(image)

    @classmethod
    def from_path(cls, path):
        with path.open('rb') as stream:
            return cls(path.name, decode_image(stream.read(MAX_BYTES + 1), path.name))

    def match(self, path, take, cfg):
        """按原评分的采样网格复读视频，不更改缓存中的行或质量分。"""
        rows = []
        with video_reader(path, take['metadata'], cfg) as read:
            for i, row in enumerate(take['timeline']):
                count = row['metrics']['samples']
                middle = count // 2
                for j in range(count):
                    frame = read()
                    if frame is None:
                        raise ValueError('匹配参考图时视频提前结束，请重新分析')
                    if i == 0 and j == 0:
                        first = similarity(self.features, features(frame))
                        best = dict(first_frame_score=first, best_score=first, best_time=0., best_index=0)
                    if j == middle:
                        score = similarity(self.features, features(frame))
                        time = round(row['start'] + j * cfg.step / cfg.samples, 8)
                        rows.append(dict(row, reference_score=score, reference_time=time))
                        if score > best['best_score']:
                            best.update(best_score=score, best_time=time, best_index=i)
        return dict(take, timeline=rows, reference=best)


def check_weight(weight, available):
    if not 0 <= weight <= 1:
        raise ValueError('参考匹配权重应在 0 到 1 之间')
    if weight and not available:
        raise ValueError('加权前请先导入参考图，或用 analyze --reference 生成匹配结果')
