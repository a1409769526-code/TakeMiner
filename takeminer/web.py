"""本地 Web 工作台。浏览器只传项目编号、分析参数和候选序号。"""
from contextlib import contextmanager
import json
from pathlib import Path
import re
import shutil
import tempfile
from threading import Lock
from uuid import uuid4

import cv2
from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field
from starlette.background import BackgroundTask
from starlette.concurrency import run_in_threadpool
from starlette.middleware.trustedhost import TrustedHostMiddleware

from .reshoot import reshoot_suggestions
from . import demo
from .analysis import analyze
from .assembly import assemble
from .config import Settings
from .media import probe
from .reference import MAX_BYTES, Reference, decode_image
from .export import FORMATS as EXPORT_FORMATS, estimate, export_candidate
from .subtitles import align_subtitles, parse_srt
from .storyboard import parse_board, group_takes, for_shot
from .render import render, thumbnail

STATIC = Path(__file__).with_name('static')
MIB = 1024 * 1024
MAX_FILE = 256 * MIB
MAX_TOTAL = 1024 * MIB
MAX_FILES = 12
FORMATS = {'.mp4', '.webm', '.mov'}
ID = r'[0-9a-f]{32}'


class Params(BaseModel):
    model_config = ConfigDict(extra='forbid', allow_inf_nan=False)
    step: float = Field(default=.5, ge=.1, le=5)
    usable_score: int = Field(default=70, ge=46, le=100)


class Rules(BaseModel):
    model_config = ConfigDict(extra='forbid', allow_inf_nan=False)
    analysis_id: str = Field(pattern=f'^{ID}$')
    target: float | None = Field(default=None, ge=.1, le=180)
    reference_weight: float = Field(default=0, ge=0, le=1)
    shot: str = ""
    locks: list[tuple[str, float, float]] = Field(default_factory=list, max_length=512)
    excludes: list[tuple[str, float, float]] = Field(default_factory=list, max_length=512)


class Choice(BaseModel):
    model_config = ConfigDict(extra='forbid')
    plan_id: str = Field(pattern=f'^{ID}$')
    index: int = Field(ge=0, le=2)


class Pricing(Choice):
    cost: float = Field(default=0, ge=0, le=10**12, allow_inf_nan=False)
    generation_seconds: float = Field(default=5, ge=.001, le=86400, allow_inf_nan=False)


class Delivery(Pricing):
    format: str
    fps: int = Field(default=25, ge=1, le=60)


def save(path, data):
    tmp = path.with_suffix('.tmp')
    tmp.write_text(json.dumps(data, ensure_ascii=False, allow_nan=False), encoding='utf8')
    tmp.replace(path)


def load(path):
    if not path.is_file():
        raise HTTPException(409, '当前结果已失效，请重新载入素材或生成方案')
    return json.loads(path.read_text(encoding='utf8'))


def validate_video(path, suffix):
    with path.open('rb') as f:
        header = f.read(256)
    is_movie = header[4:8] in (b'ftyp', b'moov', b'wide', b'mdat', b'free', b'skip')
    is_webm = header.startswith(b'\x1aE\xdf\xa3') and b'webm' in header
    if not (is_webm if suffix == '.webm' else is_movie):
        raise HTTPException(415, '文件内容与视频格式不符，请选择 MP4、MOV 或 WebM')
    try:
        meta = probe(path)
    except ValueError as exc:
        raise HTTPException(415, '无法读取视频轨，文件可能损坏或不含画面') from exc
    if meta['duration'] > 600:
        raise HTTPException(413, '单条素材最长 10 分钟，请先截取所需镜头')


def create_app(root=None):
    root = Path(root or Path.cwd() / '.takeminer').resolve()
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None,
                  telemetry=dict(tracing=False, metrics=False, logs=False, auto_configure=False))
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=['127.0.0.1', 'localhost'])
    # 工作台单进程运行，同一项目串行写入，避免不同页签相互覆盖中间结果。
    locks = [Lock() for _ in range(64)]
    demo_lock = Lock()

    @app.middleware('http')
    async def local_only(request: Request, call_next):
        origin = request.headers.get('origin')
        if request.method not in ('GET', 'HEAD') and origin and origin != f'http://{request.headers["host"]}':
            return JSONResponse({'detail': '仅接受当前本地工作台的请求'}, 403)
        response = await call_next(request)
        response.headers['Content-Security-Policy'] = (
            "default-src 'self'; style-src 'self' 'unsafe-inline'; frame-ancestors 'none'; "
            "base-uri 'none'; form-action 'self'; object-src 'none'")
        response.headers['X-Content-Type-Options'] = 'nosniff'
        response.headers['Cache-Control'] = 'no-store'
        return response

    @app.exception_handler(RequestValidationError)
    async def validation_error(request, exc):
        return JSONResponse({'detail': '参数无效，请检查时间片、阈值、时长和所选区间'}, 422)

    @app.exception_handler(ValueError)
    async def bad_value(request, exc):
        return JSONResponse({'detail': str(exc)}, 400)

    @app.exception_handler(OSError)
    async def io_error(request, exc):
        return JSONResponse({'detail': '本地读写失败，请检查剩余空间和 FFmpeg 环境'}, 500)

    def project(pid):
        folder = root / pid
        if not re.fullmatch(ID, pid) or folder.is_symlink() or not folder.is_dir():
            raise HTTPException(404, '项目不存在，请重新导入')
        return folder

    @contextmanager
    def editing(pid):
        folder = project(pid)
        lock = locks[int(pid[:4], 16) % len(locks)]
        if not lock.acquire(blocking=False):
            raise HTTPException(409, '工作台正在处理素材，请稍后重试')
        try:
            yield folder
        finally:
            lock.release()

    def new_project():
        folder = root / uuid4().hex
        folder.mkdir(parents=True, mode=0o700)
        save(folder / 'files.json', [])
        return folder

    @app.get('/')
    def index():
        return FileResponse(STATIC / 'index.html')

    @app.post('/api/projects')
    def start_project():
        return {'id': new_project().name}

    @app.post('/api/demo')
    def start_demo():
        # 演示源只生成一次，使用独立工作目录和硬链接，各页签可单独调参。
        cache = root / 'demo'
        with demo_lock:
            if not all((cache / n).is_file() for n in demo.CASES):
                try:
                    demo.generate(cache)
                except (RuntimeError, OSError) as exc:
                    raise HTTPException(500, '生成演示素材失败，请检查编码器和磁盘空间') from exc
            folder = new_project()
            files = []
            for name in demo.CASES:
                (folder / name).hardlink_to(cache / name)
                files.append({'file': name, 'name': name})
            save(folder / 'files.json', files)
            save(folder / 'subtitles.json', parse_srt(demo.DEMO_SRT, 'coast.srt'))
        return {'id': folder.name}

    @app.put('/api/projects/{pid}/takes')
    async def upload(pid: str, name: str, request: Request):
        if not name or len(name) > 200 or re.search(r'[/\\\x00-\x1f]', name) or '..' in name:
            raise HTTPException(400, '文件名无效，请去掉路径或特殊字符')
        suffix = Path(name).suffix.lower()
        if suffix not in FORMATS:
            raise HTTPException(415, '只支持 MP4、MOV 和 WebM')
        with editing(pid) as folder:
            files = load(folder / 'files.json')
            if len(files) >= MAX_FILES:
                raise HTTPException(413, '一次最多导入 12 条素材')
            used = sum((folder / f['file']).stat().st_size for f in files)
            limit = min(MAX_FILE, MAX_TOTAL - used, shutil.disk_usage(folder).free - 256 * MIB)
            size = 0
            length = request.headers.get('content-length', '0')
            if not length.isdecimal() or int(length) > limit:
                raise HTTPException(413, '文件过大或空间不足，单条上限 256 MiB，单组上限 1 GiB')
            with tempfile.TemporaryDirectory(dir=folder) as temp:
                path = Path(temp) / (uuid4().hex + suffix)
                with path.open('xb') as f:
                    async for chunk in request.stream():
                        size += len(chunk)
                        if size > limit:
                            raise HTTPException(413, '超出上传大小限制或本地空间不足')
                        f.write(chunk)
                await run_in_threadpool(validate_video, path, suffix)
                path.replace(folder / path.name)
            files.append({'file': path.name, 'name': name})
            save(folder / 'files.json', files)
            (folder / 'board.json').unlink(missing_ok=True)
            (folder / 'analysis.json').unlink(missing_ok=True)
            (folder / 'reference.png').unlink(missing_ok=True)
            (folder / 'plans.json').unlink(missing_ok=True)
            return {'count': len(files), 'name': name}

    def with_board(folder, data):
        path = folder / 'board.json'
        return dict(data, board=load(path)) if path.exists() else data

    def with_subtitles(folder, report):
        path = folder / 'subtitles.json'
        if path.is_file():
            report['subtitles'] = align_subtitles(load(path), report['takes'])
        return report

    def match_project(folder, report, ref):
        files = load(folder / 'files.json')
        cfg = Settings(**report['params'])
        report['takes'] = [ref.match(folder / f['file'], take, cfg)
                           for take, f in zip(report['takes'], files, strict=True)]
        report.update(reference=ref.info, analysis_id=uuid4().hex)

    def set_reference(folder, name, raw):
        report = load(folder / 'analysis.json')
        ref = Reference(name, decode_image(raw, name))
        match_project(folder, report, ref)
        # 只保留匹配所需的缩略图，原图和 EXIF 不写入项目。
        tmp = folder / 'reference.tmp'
        tmp.write_bytes(cv2.imencode('.png', ref.image)[1].tobytes())
        tmp.replace(folder / 'reference.png')
        save(folder / 'analysis.json', report)
        (folder / 'plans.json').unlink(missing_ok=True)
        return ref.info

    @app.put('/api/projects/{pid}/reference')
    async def upload_reference(pid: str, name: str, request: Request):
        if not name or len(name) > 255 or any(c in name for c in ('/', '\\', '\x00')):
            raise HTTPException(400, '请提供参考图文件名，不含路径')
        with editing(pid) as folder:
            raw = bytearray()
            async for chunk in request.stream():
                if len(raw) + len(chunk) > MAX_BYTES:
                    raise HTTPException(413, '参考图不能超过 8 MiB')
                raw.extend(chunk)
            return await run_in_threadpool(set_reference, folder, name, raw)

    @app.delete('/api/projects/{pid}/reference')
    def clear_reference(pid: str):
        with editing(pid) as folder:
            report = load(folder / 'analysis.json')
            report.pop('reference', None)
            for take in report['takes']:
                take.pop('reference', None)
                for row in take['timeline']:
                    row.pop('reference_time', None)
                    row.pop('reference_score', None)
            report['analysis_id'] = uuid4().hex
            save(folder / 'analysis.json', report)
            (folder / 'reference.png').unlink(missing_ok=True)
            (folder / 'plans.json').unlink(missing_ok=True)
            return {'cleared': True}

    @app.put('/api/projects/{pid}/subtitles')
    async def upload_subtitles(pid: str, name: str, request: Request):
        with editing(pid) as folder:
            report = load(folder / 'analysis.json')
            raw = bytearray()
            async for chunk in request.stream():
                if len(raw) + len(chunk) > MIB:
                    raise HTTPException(413, '字幕文件不能超过 1 MiB')
                raw.extend(chunk)
            parsed = parse_srt(bytes(raw), name)
            aligned = await run_in_threadpool(align_subtitles, parsed, report['takes'])
            save(folder / 'subtitles.json', parsed)
            return aligned

    @app.delete('/api/projects/{pid}/subtitles')
    def clear_subtitles(pid: str):
        with editing(pid) as folder:
            (folder / 'subtitles.json').unlink(missing_ok=True)
            return {'cleared': True}

    def change_board(folder, shots, overrides=None):
        takes = load(folder / 'analysis.json')['takes']
        if any(not .1 <= shot['target'] <= 180 for shot in shots):
            raise HTTPException(400, 'Web 分镜目标时长范围为 0.1–180 秒')
        board = group_takes(shots, takes, overrides)
        save(folder / 'board.json', board)
        (folder / 'plans.json').unlink(missing_ok=True)
        return board

    @app.put('/api/projects/{pid}/storyboard')
    async def storyboard(pid: str, name: str, request: Request):
        with editing(pid) as folder:
            data = bytearray()
            async for chunk in request.stream():
                if len(data) + len(chunk) > MIB:
                    raise HTTPException(413, '分镜表不能超过 1 MiB')
                data.extend(chunk)
            try:
                shots = parse_board(data, Path(name).suffix)
            except (UnicodeError, json.JSONDecodeError) as exc:
                raise HTTPException(400, '请检查分镜表的 UTF-8 编码及 JSON 格式') from exc
            return change_board(folder, shots)

    @app.post('/api/projects/{pid}/assign')
    def assign(pid: str, groups: dict[str, str]):
        with editing(pid) as folder:
            board = load(folder / 'board.json')
            return change_board(folder, board['shots'], {**board['groups'], **groups})

    @app.post('/api/projects/{pid}/analyze')
    def analyze_project(pid: str, params: Params):
        with editing(pid) as folder:
            files = load(folder / 'files.json')
            if not files:
                raise HTTPException(400, '请先导入至少一条视频')
            path = folder / 'analysis.json'
            existing = load(path) if path.exists() else {}
            if existing.get('params') == params.model_dump():
                return with_subtitles(folder, with_board(folder, existing))
            try:
                report = analyze([folder / f['file'] for f in files], Settings(**params.model_dump()))
            except ValueError as exc:
                raise HTTPException(400, '分析失败，请检查素材的视频轨和音频轨是否可解码') from exc
            for take, source in zip(report['takes'], files):
                thumb = f"{take['id']}.jpg"
                thumbnail(folder / source['file'], take, folder / thumb)
                take.update(path=source['name'], thumbnail=f'/api/projects/{pid}/media/{thumb}')
            result = dict(analysis_id=uuid4().hex, params=params.model_dump(), takes=report['takes'])
            if 'reference' in existing:
                ref = Reference.from_path(folder / 'reference.png')
                ref.info['source'] = existing['reference']['source']
                match_project(folder, result, ref)
            save(path, result)
            (folder / 'plans.json').unlink(missing_ok=True)
            return with_subtitles(folder, with_board(folder, result))

    @app.post('/api/projects/{pid}/assemble')
    def plan_project(pid: str, rules: Rules):
        with editing(pid) as folder:
            report = load(folder / 'analysis.json')
            if report['analysis_id'] != rules.analysis_id:
                raise HTTPException(409, '分析结果已更新，请刷新页面')
            # 字幕可独立替换，命中方案缓存时也要按当前字幕生成建议。
            report = for_shot(with_board(folder, report), rules.shot)
            with_subtitles(folder, report)
            path = folder / 'plans.json'
            if path.exists():
                existing = load(path)
                if existing['rules'] == rules.model_dump(mode='json'):
                    return dict(existing, reshoot_suggestions=reshoot_suggestions(report, existing))
            target = rules.target or report.get('shot', {}).get('target', 6)
            result = assemble(report, target, rules.locks, rules.excludes,
                              Settings(**report['params']), reference_weight=rules.reference_weight)
            result.update(plan_id=uuid4().hex, rules=rules.model_dump(mode='json'))
            save(path, result)
            return dict(result, reshoot_suggestions=reshoot_suggestions(report, result))

    def current_plans(folder, choice):
        plans = load(folder / 'plans.json')
        if choice.plan_id != plans['plan_id'] or choice.index >= len(plans['candidates']):
            raise HTTPException(409, '方案不存在或已更新，请重新生成')
        return plans

    @app.post('/api/projects/{pid}/estimate')
    def pricing(pid: str, choice: Pricing):
        plans = current_plans(project(pid), choice)
        return estimate(plans['candidates'][choice.index], choice.cost, choice.generation_seconds)

    @app.post('/api/projects/{pid}/export')
    def download(pid: str, choice: Delivery):
        if choice.format not in EXPORT_FORMATS:
            raise HTTPException(400, '未知的导出格式')
        with editing(pid) as folder:
            plans = current_plans(folder, choice)
            report = with_board(folder, load(folder / 'analysis.json'))
            sources = {t['id']: folder / f['file']
                       for t, f in zip(report['takes'], load(folder / 'files.json'), strict=True)}
            report = for_shot(report, plans['rules'].get('shot'))
            if choice.format == 'json':
                with_subtitles(folder, report)
            dest = folder / f'export-{uuid4().hex}.{choice.format}'
            export_candidate(report, plans, choice.index, choice.format, dest, fps=choice.fps,
                             cost=choice.cost, generation_seconds=choice.generation_seconds, sources=sources)
            return FileResponse(dest, filename=f'TakeMiner-{"ABC"[choice.index]}.{choice.format}',
                                background=BackgroundTask(dest.unlink, missing_ok=True))

    @app.post('/api/projects/{pid}/preview')
    def preview(pid: str, choice: Choice):
        with editing(pid) as folder:
            plans = current_plans(folder, choice)
            dest = folder / f'{choice.plan_id}-{choice.index}.mp4'
            if not dest.is_file():
                report = load(folder / 'analysis.json')
                sources = load(folder / 'files.json')
                takes = {t['id']: dict(t, path=folder / f['file'])
                         for t, f in zip(report['takes'], sources)}
                try:
                    render(takes, plans['candidates'][choice.index], dest)
                except (ValueError, OSError) as exc:
                    raise HTTPException(500, f'预览渲染失败。{exc}') from exc
                for old in folder.glob('*-?.mp4'):
                    if not old.name.startswith(choice.plan_id):
                        old.unlink(missing_ok=True)
            return {'url': f'/api/projects/{pid}/media/{dest.name}'}

    @app.get('/api/projects/{pid}/media/{name}')
    def media(pid: str, name: str):
        folder = project(pid)
        path = folder / name
        if not re.fullmatch(rf'reference\.png|T[0-9]+\.jpg|{ID}-[012]\.mp4', name) or path.is_symlink() or not path.is_file():
            raise HTTPException(404, '未找到缩略图或预览')
        return FileResponse(path)

    app.mount('/static', StaticFiles(directory=STATIC), name='static')
    return app


app = create_app()
