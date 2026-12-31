"""生成原创的海边缆车测试图、音频测试信号与预埋时段。"""
import argparse
import json
from pathlib import Path
import subprocess
import tempfile
import wave

import cv2
import numpy as np

W, H, FPS, SECONDS = 320, 180, 16, 8
DEMO_SRT = """1
00:00:00,250 --> 00:00:01,750
快看，缆车来了！
靠窗还有位置。

2
00:00:02,200 --> 00:00:03,250
海面像铺了层碎银。

3
00:00:04,250 --> 00:00:05,750
下一站就到灯塔了。

4
00:00:06,000 --> 00:00:07,500
等会儿沿着岸边走吧。
"""
CASES = {
    '01_coast.mp4': [(0, 1, '黑帧'), (1.5, 2.5, '静音'), (3, 4.5, '模糊'), (6, 7, '人物消失')],
    '02_coast.mov': [(1.5, 3, '疑似冻结'), (3.5, 4, '疑似爆音'), (4.5, 5.5, '过曝'),
                     (6, 6.5, '响度偏低'), (6.5, 7.5, '色彩跳变')],
    '03_coast.webm': [(0.5, 1.5, '欠曝'), (3, 4, '疑似抖动'), (5, 6, '疑似硬切'), (7, 8, '疑似冻结')],
}


def draw(t, variant, person):
    image = np.full((H, W, 3), (204, 198, 117), np.uint8)
    ink, cream = (68, 51, 25), (178, 241, 252)
    cv2.circle(image, (250, 48), 25, (94, 210, 253), -1)
    for x in range(-60, W + 80, 95):
        x += int(t * 7) + variant * 3
        cv2.ellipse(image, (x, 35), (32, 4), 0, 0, 360, cream, -1)
        cv2.circle(image, (x + 7, 31), 8, cream, -1)
    for i in range(-1, 6):
        x = i * 75 - int(6 * t)
        cv2.fillConvexPoly(image, np.array([(x-68, 122), (x, 67 + i % 3 * 12), (x+72, 122)]),
                           (135, 125 + 6 * i, 51))
    image[121:] = (162, 141, 37)
    for i in range(75):
        x, y = (73 * i + int(22 * t)) % 340 - 15, 123 + (i * 13) % 55
        cv2.line(image, (x, y), (x + 5 + i % 14, y), (167, 193, 109), 1)
    cv2.line(image, (0, 13), (320, 45), ink, 3)
    x = int(52 + 27 * t) + variant * 2
    y = 55 + x // 10
    cv2.line(image, (x, y - 41), (x, y), ink, 5)
    cv2.circle(image, (x, y - 41), 6, ink, -1)
    cv2.rectangle(image, (x-42, y), (x+42, y+64), ink, -1)
    cv2.rectangle(image, (x-38, y+4), (x+38, y+60), (54, 91, 233), -1)
    cv2.rectangle(image, (x-34, y+9), (x+34, y+43), cream, -1)
    if person:
        cv2.circle(image, (x, y+42), 14, ink, -1)
        cv2.circle(image, (x, y+25), 11, (88, 161, 213), -1)
        cv2.ellipse(image, (x, y+20), (12, 8), 0, 180, 360, ink, -1)
        cv2.line(image, (x-10, y+20), (x+16, y+20), ink, 2)
        for dx in (-3, 5):
            cv2.circle(image, (x+dx, y+25), 1, ink, -1)
    cv2.line(image, (x-36, y+45), (x+36, y+45), (54, 91, 233), 5)
    cv2.putText(image, f'BAY 0{variant}', (x-25, y+57), cv2.FONT_HERSHEY_SIMPLEX, .38, cream, 1)
    return image


def frame(t, variant, events):
    active = {label: start for start, end, label in events if start <= t < end}
    image = draw(active.get('疑似冻结', t), variant, '人物消失' not in active)
    if '黑帧' in active:
        image[:] = 0
    if '过曝' in active:
        image[:] = 255
    if '欠曝' in active:
        image = (image * 0.24).astype(np.uint8)
    if '模糊' in active:
        image = cv2.GaussianBlur(image, (31, 31), 7)
    if '色彩跳变' in active:
        image[:, :, 0] //= 4
    if '疑似抖动' in active:
        image = np.roll(image, 19 if int(t * 8) % 2 else -19, axis=1)
    if '疑似硬切' in active:
        image = 255 - image[::-1, ::-1]
    return image


def signal(path, events):
    rate = 48000
    t = np.arange(SECONDS * rate) / rate
    volume = np.full_like(t, 0.17)
    for start, end, label in events:
        volume[(t >= start) & (t < end)] = {'静音': 0, '疑似爆音': 1.6, '响度偏低': .009}.get(label, .17)
    values = np.clip(np.sin(2 * np.pi * 440 * t) * volume, -1, 1)
    with wave.open(str(path), 'wb') as out:
        out.setparams((1, 2, rate, 0, 'NONE', ''))
        out.writeframes((values * 32767).astype('<i2').tobytes())


def generate(folder):
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    truth = dict(duration=SECONDS, fps=FPS, note='半开区间，时间单位为秒。跳变在边界；几何乘客仅作人物占位，'
                 '不要求级联识别。音频含故意削波的测试信号，请调低播放音量。', takes={})
    with tempfile.TemporaryDirectory(dir=folder) as tmp:
        audio = Path(tmp) / 'tone.wav'
        for i, (name, events) in enumerate(CASES.items(), 1):
            cmd = ['ffmpeg', '-v', 'error', '-f', 'rawvideo', '-pix_fmt', 'bgr24', '-s', f'{W}x{H}',
                   '-r', str(FPS), '-i', 'pipe:0']
            if i != 3:
                signal(audio, events)
                cmd += ['-i', str(audio), '-c:a', 'aac' if i == 1 else 'pcm_s16le',
                        '-c:v', 'libx264', '-crf', '17', '-preset', 'veryfast']
            else:
                cmd += ['-c:v', 'libvpx-vp9', '-deadline', 'realtime', '-cpu-used', '6', '-b:v', '480k']
            dest = Path(tmp) / name
            cmd += ['-threads', '2', '-pix_fmt', 'yuv420p', str(dest)]
            with subprocess.Popen(cmd, stdin=subprocess.PIPE) as proc:
                for n in range(SECONDS * FPS):
                    proc.stdin.write(frame(n / FPS, i, events).tobytes())
                proc.stdin.close()
                if proc.wait():
                    raise RuntimeError(f"编码失败：{name}")
            dest.replace(folder / name)
            truth['takes'][name] = [dict(start=a, end=b, issue=tag) for a, b, tag in events]
    # 取已编码视频中的真实采样帧，默认网格第 11 片的中点。
    subprocess.run(['ffmpeg', '-v', 'error', '-y', '-ss', '5.25', '-i', str(folder / '01_coast.mp4'),
                    '-frames:v', '1', '-threads', '1', str(folder / 'reference.png')], check=True)
    truth['reference'] = dict(source='01_coast.mp4', time=5.25, file='reference.png')
    (folder / 'coast.srt').write_text(DEMO_SRT, encoding='utf-8')
    (folder / 'ground-truth.json').write_text(json.dumps(truth, ensure_ascii=False, indent=2) + '\n', encoding='utf8')
    return truth


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description='生成三个测试 take 和预埋清单。会替换目录下同名演示文件。')
    parser.add_argument('folder', nargs='?', default='demo/takes')
    print('已生成', len(generate(parser.parse_args().folder)['takes']), '条演示视频、reference.png、coast.srt 和 ground-truth.json')
