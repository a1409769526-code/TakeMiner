"""只接受服务端确认的源路径和拼镜结果。"""
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory

from .media import probe

INPUT = ['-protocol_whitelist', 'file,pipe', '-threads', '2']
BASE = ['ffmpeg', '-nostdin', '-v', 'error', '-y']


def run(args, timeout):
    try:
        subprocess.run(BASE + args, check=True, capture_output=True, timeout=timeout)
    except subprocess.TimeoutExpired as exc:
        raise ValueError('视频处理超时，请缩短目标时长或换用较小的素材') from exc
    except (OSError, subprocess.CalledProcessError) as exc:
        raise ValueError('FFmpeg 处理失败，请检查素材能否解码及磁盘剩余空间') from exc


def thumbnail(source, take, dest):
    meta = take['metadata']
    preferred = meta['duration'] * (0.25 + 0.125 * (int(take['id'][1:]) % 4))
    row = max(take['timeline'], key=lambda r: (r['score'], -abs(preferred - r['start'])))
    with TemporaryDirectory(dir=dest.parent) as temp:
        out = Path(temp) / 'frame.jpg'
        for at in (row['start'], 0):
            run([*INPUT, '-ss', str(at), '-i', str(source), '-map', f"0:{meta['video_index']}",
                 '-frames:v', '1', '-vf', 'scale=256:144:force_original_aspect_ratio=decrease,'
                 'pad=256:144:(ow-iw)/2:(oh-ih)/2', '-q:v', '3', str(out)], 30)
            if out.exists():
                out.replace(dest)
                return
    raise ValueError('未能提取视频缩略图')


def render(takes, plan, dest, *, fps=30, size=(960, 540)):
    """每段对齐时间戳、画幅及采样率，再拼接。无声片段用静音补齐。"""
    width, height = size
    clips = plan['clips']
    if len(clips) > 48:
        raise ValueError('渲染最多支持 48 段，请减少锁定区间或缩短目标时长')
    inputs, filters, pairs = [], [], []
    for i, clip in enumerate(clips):
        take = takes[clip['take']]
        meta = take['metadata']
        duration = round(clip['end'] - clip['start'], 6)
        # 保留一小段解码余量，避免帧间切点的尾部少一帧。
        inputs.extend([*INPUT, '-ss', str(clip['start']), '-t', str(duration + 0.25),
                       '-i', str(take['path'])])
        filters.append(
            f"[{i}:{meta['video_index']}]setpts=PTS-STARTPTS,"
            f"scale={width}:{height}:force_original_aspect_ratio=decrease:force_divisible_by=2,"
            f"pad={width}:{height}:(ow-iw)/2:(oh-ih)/2,setsar=1,format=yuv420p,fps={fps},"
            f"tpad=stop_mode=clone:stop_duration=0.25,trim=duration={duration},setpts=PTS-STARTPTS[v{i}]")
        tracks = meta['audio_tracks']
        audio = (f"[{i}:{tracks[0]['index']}]aresample=48000:first_pts=0,"
                 "aformat=sample_fmts=fltp:channel_layouts=stereo,apad"
                 if tracks else "anullsrc=r=48000:cl=stereo")
        filters.append(f"{audio},atrim=duration={duration},asetpts=PTS-STARTPTS[a{i}]")
        pairs.append(f'[v{i}][a{i}]')
    filters.append(''.join(pairs) + f'concat=n={len(clips)}:v=1:a=1[v][a]')
    with TemporaryDirectory(dir=dest.parent) as temp:
        out = Path(temp) / 'output.mp4'
        run([*inputs, '-filter_complex_threads', '2', '-filter_complex', ';'.join(filters),
             '-map', '[v]', '-map', '[a]', '-r', str(fps), '-fps_mode', 'cfr', '-c:v', 'libx264', '-threads', '2', '-crf', '20',
             '-preset', 'veryfast', '-c:a', 'aac', '-b:a', '128k', '-movflags', '+faststart',
             '-t', str(plan['duration']), str(out)], 240)
        meta = probe(out)
        if abs(meta['duration'] - plan['duration']) > .1:
            raise ValueError('视频时长校验未通过，请调整切点或更换素材')
        out.replace(dest)
