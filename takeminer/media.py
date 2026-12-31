"""仅读取本地常用容器。子进程只向内存管道输出采样值。"""
from contextlib import contextmanager
from fractions import Fraction
import json
import math
from pathlib import Path
import subprocess
import tempfile

import numpy as np

_INPUT = ['-v', 'error', '-protocol_whitelist', 'file,pipe',
          '-format_whitelist', 'avi,mov,mp4,m4a,3gp,3g2,mj2,matroska,webm']
EXTENSIONS = {'.mp4', '.mov', '.m4v', '.webm', '.mkv', '.avi'}
RATE = 48000


def collect(inputs):
    paths = {}
    for arg in inputs:
        path = Path(arg).expanduser().resolve()
        if path.is_dir():
            for child in sorted(path.iterdir()):
                if child.is_file() and child.suffix.lower() in EXTENSIONS:
                    paths[child.resolve()] = None
        elif path.is_file():
            paths[path] = None
        else:
            raise ValueError(f"找不到本地文件或目录：{arg}")
    if not paths:
        raise ValueError("目录中没有支持的视频文件")
    return list(paths)


def number(value, default=0.0):
    try:
        result = float(Fraction(str(value)))
        return result if math.isfinite(result) else default
    except (ValueError, ZeroDivisionError, OverflowError):
        return default


def probe(path):
    path = Path(path).resolve()
    if not path.is_file():
        raise ValueError(f"找不到本地文件：{path}")
    proc = subprocess.run(['ffprobe', *_INPUT, '-show_streams', '-show_format', '-of', 'json',
                           str(path)], capture_output=True, text=True, errors='replace')
    if proc.returncode:
        raise ValueError(f"无法读取 {path.name}：{proc.stderr.strip()[:400]}")
    data = json.loads(proc.stdout)
    streams = data['streams']
    video = next((s for s in streams if s['codec_type'] == 'video'
                  and not s.get('disposition', {}).get('attached_pic')), None)
    if not video:
        raise ValueError(f"{path.name} 没有视频轨")
    start = number(video.get('start_time'))
    duration = number(video.get('duration'))
    if duration <= 0:
        duration = number(data['format'].get('duration')) - max(0, start)
    if duration <= 0 or not video.get('width') or not video.get('height'):
        raise ValueError(f"{path.name} 无法确定时长或尺寸")
    rotation = next((s['rotation'] for s in video.get('side_data_list', []) if 'rotation' in s), 0)
    audio = [dict(index=s['index'], codec=s.get('codec_name'), channels=s.get('channels'),
                  sample_rate=int(number(s.get('sample_rate'))),
                  duration=number(s.get('duration')) or None, offset=number(s.get('start_time')) - start)
             for s in streams if s['codec_type'] == 'audio']
    return dict(duration=duration, width=video['width'], height=video['height'],
                rotation=rotation, video_index=video['index'], codec=video.get('codec_name'),
                fps=number(video.get('avg_frame_rate')) or number(video.get('r_frame_rate')),
                audio_tracks=audio)


@contextmanager
def decode(path, options):
    with tempfile.TemporaryFile() as err:
        with subprocess.Popen(['ffmpeg', '-nostdin', *_INPUT, '-threads', '2', '-i', str(path),
                               '-filter_threads', '1', *options, 'pipe:1'],
                              stderr=err, stdout=subprocess.PIPE) as proc:
            try:
                yield proc.stdout
                # 读取完剩余管道，检查解码器退出状态。
                while proc.stdout.read(65536):
                    pass
                if proc.wait() or err.tell():
                    err.seek(0)
                    raise ValueError(f"解码失败 {path.name}：{err.read(500).decode(errors='replace')}")
            finally:
                if proc.poll() is None:
                    proc.kill()


@contextmanager
def video_reader(path, meta, cfg):
    w, h = meta['width'], meta['height']
    if meta['rotation'] % 180:
        w, h = h, w
    scale = min(1, cfg.long_edge / max(w, h))
    w, h = max(1, round(w * scale)), max(1, round(h * scale))
    rate = Fraction(cfg.samples) / Fraction(str(cfg.step))
    vf = f"setpts=PTS-STARTPTS,fps={rate}:start_time=0:round=up:eof_action=pass,scale={w}:{h}:flags=area"
    with decode(path, ['-map', f"0:{meta['video_index']}", '-vf', vf, '-pix_fmt', 'bgr24',
                       '-f', 'rawvideo']) as stream:
        def read():
            buf = stream.read(w * h * 3)
            if not buf:
                return None
            if len(buf) != w * h * 3:
                raise ValueError(f"{path.name} 包含不完整的帧")
            return np.frombuffer(buf, np.uint8).reshape(h, w, 3)
        yield read


@contextmanager
def audio_reader(path, meta, cfg):
    if not meta['audio_tracks']:
        yield None
        return
    track = meta['audio_tracks'][0]
    af = f"asetpts=PTS-STARTPTS+({track['offset']:.8f})/TB,aresample={RATE}:first_pts=0"
    with decode(path, ['-map', f"0:{track['index']}", '-af', af, '-ac', '1',
                       '-t', str(meta['duration']), '-f', 'f32le']) as stream:
        def read(start, end):
            n = round(end * RATE) - round(start * RATE)
            a = np.frombuffer(stream.read(n * 4), dtype='<f4')
            if a.size == 0:
                return None
            rms = float(np.sqrt(np.mean(a.astype(float)**2)))
            return dict(rms_db=round(20 * math.log10(max(rms, 1e-6)), 2),
                        peak=round(float(np.max(np.abs(a))), 5),
                        clipped=round(float(np.mean(np.abs(a) >= cfg.clip_peak)), 6),
                        coverage=round(a.size / max(1, n), 4))
        yield read
