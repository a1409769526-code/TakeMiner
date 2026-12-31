"""直接驱动 ASGI，兼容未安装 TestClient 可选依赖的离线环境。"""
import asyncio
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from urllib.parse import quote, urlsplit, unquote

from takeminer.media import probe
from takeminer.web import create_app


async def request(app, method, url, body=b'', headers=None):
    target = urlsplit(url)
    headers = {'host': '127.0.0.1', **(headers or {})}
    if not isinstance(body, bytes):
        body = json.dumps(body).encode()
        headers['content-type'] = 'application/json'
    scope = dict(type='http', asgi={'version': '3.0', 'spec_version': '2.4'},
                 method=method, scheme='http', http_version='1.1', path=unquote(target.path),
                 query_string=target.query.encode(), server=('127.0.0.1', 8765),
                 client=('127.0.0.1', 1), root_path='',
                 headers=[(k.lower().encode(), v.encode()) for k, v in headers.items()])
    sent = False
    messages = []

    async def receive():
        nonlocal sent
        if sent:
            await asyncio.Event().wait()
        sent = True
        return dict(type='http.request', body=body, more_body=False)

    async def send(message):
        messages.append(message)

    # 某些离线沙箱禁止线程向事件循环的唤醒套接字写入，定时检查线程结果。
    task = asyncio.create_task(app(scope, receive, send))
    async with asyncio.timeout(90):
        while not task.done():
            await asyncio.sleep(.01)
        await task
    start, *parts = messages
    return start['status'], dict(start['headers']), b''.join(p.get('body', b'') for p in parts)


class WebTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.root = Path(tmp.name)
        cls.app = create_app(cls.root)
        cls.demo = cls.post('/api/demo')['id']

    @classmethod
    def post(cls, url, **data):
        status, _, body = asyncio.run(request(cls.app, 'POST', url, data))
        if status != 200:
            raise AssertionError((status, body.decode()))
        return json.loads(body)

    def test_analysis_constraints_render(self):
        path = f'/api/projects/{self.demo}/'
        report = self.post(path + 'analyze')
        self.assertEqual(len(report['takes']), 3)
        for t in report['takes']:
            self.assertEqual(len(t['timeline']), 16)
            status, _, img = asyncio.run(request(self.app, 'GET', t['thumbnail']))
            self.assertEqual(status, 200)
            self.assertTrue(img.startswith(b'\xff\xd8'))
        plans = self.post(path + 'assemble', analysis_id=report['analysis_id'], target=6,
                          locks=[['T2', .2, 1.1]], excludes=[['T1', 6, 7]])
        self.assertEqual(len(plans['candidates']), 3)
        for plan in plans['candidates']:
            self.assertTrue(any(c['take'] == 'T2' and c['start'] <= .2 and c['end'] >= 1.1
                                for c in plan['clips']))
            self.assertFalse(any(c['take'] == 'T1' and c['start'] < 7 and c['end'] > 6 for c in plan['clips']))
        data = self.post(path + 'preview', plan_id=plans['plan_id'], index=0)
        meta = probe(self.root / self.demo / Path(data['url']).name)
        self.assertEqual(meta['codec'], 'h264')
        self.assertEqual(meta['audio_tracks'][0]['codec'], 'aac')
        self.assertAlmostEqual(meta['duration'], 6, places=1)
        status, headers, body = asyncio.run(request(self.app, 'GET', data['url'], headers={'Range': 'bytes=0-63'}))
        self.assertEqual((status, len(body)), (206, 64))
        self.assertEqual(headers[b'content-type'], b'video/mp4')
        with patch('takeminer.web.render', side_effect=ValueError('测试编码错误')):
            status, _, body = asyncio.run(request(self.app, 'POST', path+'preview',
                                                 dict(plan_id=plans['plan_id'], index=1)))
            self.assertEqual(status, 500)
            self.assertIn('渲染失败', json.loads(body)['detail'])

    def test_import_and_reanalysis(self):
        pid = self.post('/api/projects')['id']
        path = f'/api/projects/{pid}/'
        for f in ('01_coast.mp4', '03_coast.webm'):
            name = quote('镜头 ' + f)
            status, _, _ = asyncio.run(request(self.app, 'PUT', path+'takes?name='+name,
                                               (self.root / self.demo / f).read_bytes()))
            self.assertEqual(status, 200)
        a = self.post(path+'analyze', step=1, usable_score=90)
        self.assertEqual(len(a['takes']), 2)
        self.assertEqual(len(a['takes'][0]['timeline']), 8)
        b = self.post(path+'analyze', step=.5, usable_score=85)
        self.assertNotEqual(a['analysis_id'], b['analysis_id'])
        self.assertEqual(b['takes'][0]['timeline'][3]['state'], 'review')
        status, _, _ = asyncio.run(request(self.app, 'POST', path+'assemble', dict(analysis_id=a['analysis_id'])))
        self.assertEqual(status, 409)

    def test_input_boundaries(self):
        pid = self.post('/api/projects')['id']
        path = f'/api/projects/{pid}/'
        for name, status in [('../x.mp4', 400), ('a\\b.mov', 400), ('foo.exe', 415), ('fake.mp4', 415)]:
            actual, _, _ = asyncio.run(request(self.app, 'PUT', path+'takes?name='+quote(name), b'bad'))
            self.assertEqual(actual, status)
        with patch('takeminer.web.MAX_FILE', 3):
            self.assertEqual(asyncio.run(request(self.app, 'PUT', path+'takes?name=x.webm', b'1234'))[0], 413)
        for url in (path+'media/files.json', path+'media/..%2Ffiles.json', '/api/projects/../media/T1.jpg'):
            self.assertEqual(asyncio.run(request(self.app, 'GET', url))[0], 404)
        self.assertEqual(asyncio.run(request(self.app, 'POST', path+'analyze', {'step': 0}))[0], 422)
        self.assertEqual(asyncio.run(request(self.app, 'POST', '/api/demo', headers={'origin':'https://other.invalid'}))[0], 403)

    def test_static_and_same_origin(self):
        for url in ('/', '/static/app.js', '/static/style.css', '/static/mark.svg'):
            code, headers, body = asyncio.run(request(self.app, 'GET', url))
            self.assertEqual(code, 200)
            self.assertIn(b"default-src 'self'", headers[b'content-security-policy'])
            self.assertTrue(body)
        headers = {'origin': 'http://127.0.0.1:8765', 'host': '127.0.0.1:8765'}
        self.assertEqual(asyncio.run(request(self.app, 'POST', '/api/projects', {}, headers))[0], 200)

    def test_silent_fractional_preview(self):
        pid = self.post('/api/demo')['id']
        path = f'/api/projects/{pid}/'
        report = self.post(path+'analyze', step=1)
        result = self.post(path+'assemble', analysis_id=report['analysis_id'], target=1.15,
                           locks=[['T3', 2, 3.15]])
        preview = self.post(path+'preview', plan_id=result['plan_id'], index=0)
        meta = probe(self.root / pid / Path(preview['url']).name)
        self.assertLess(abs(meta['duration'] - 1.15), .04)
        self.assertEqual(meta['fps'], 30)
        self.assertEqual(meta['audio_tracks'][0]['channels'], 2)

    def test_storyboard_and_downloads(self):
        pid = self.post('/api/demo')['id']
        path = f'/api/projects/{pid}/'
        report = self.post(path+'analyze')
        raw = (Path(__file__).resolve().parents[1]/'examples/coast.json').read_bytes()
        code, _, body = asyncio.run(request(self.app, 'PUT', path+'storyboard?name=shots.json',raw))
        self.assertEqual(code,200)
        self.assertEqual(json.loads(body)['groups']['T3'],'S02')
        self.post(path+'assign', T2='S02')
        plans = self.post(path+'assemble', analysis_id=report['analysis_id'], shot='S02')
        self.assertEqual(plans['target'],2)
        self.assertEqual(set(plans['sources']),{'T2','T3'})
        params = dict(plan_id=plans['plan_id'],index=0,cost=3.5,generation_seconds=1)
        stats = self.post(path+'estimate', **params)
        self.assertEqual(stats['estimated_savings'],7)
        for fmt in ('mp4','json','edl','csv','fcpxml'):
            code, headers, body = asyncio.run(request(self.app,'POST',path+'export',dict(params,format=fmt)))
            self.assertEqual(code,200)
            self.assertIn(f'TakeMiner-A.{fmt}'.encode(), headers[b'content-disposition'])
            self.assertTrue(body)
            if fmt=='mp4':
                file = self.root/'output.mp4'
                file.write_bytes(body)
                meta=probe(file)
                self.assertEqual((meta['width'],meta['height'],meta['fps']), (1280,720,25))
                self.assertEqual(meta['audio_tracks'][0]['codec'],'aac')
            if fmt=='json':
                self.assertEqual(json.loads(body)['cost'],stats)
                self.assertEqual(len(json.loads(body)['analysis']['takes']),2)
        self.assertFalse(list((self.root/pid).glob('export-*')))

    def test_srt_import_realignment_and_download(self):
        pid = self.post('/api/demo')['id']
        path = f'/api/projects/{pid}/'
        report = self.post(path+'analyze')
        self.assertEqual(report['subtitles']['source'],'coast.srt')
        raw = '坏块\n\n00:00,250 --> 00:01.250\n第一行\n第二行'.encode()
        code, _, body = asyncio.run(request(self.app,'PUT',path+'subtitles?name=a.srt',raw))
        self.assertEqual(code,200)
        result = json.loads(body)
        self.assertEqual(len(result['errors']),1)
        self.assertEqual(len(result['entries'][0]['takes']['T1']['segments']),3)
        self.assertEqual(self.post(path+'analyze')['subtitles'],result)
        updated = self.post(path+'analyze',step=1)
        self.assertEqual(len(updated['subtitles']['entries'][0]['takes']['T1']['segments']),2)
        board = (Path(__file__).resolve().parents[1]/'examples/coast.json').read_bytes()
        asyncio.run(request(self.app,'PUT',path+'storyboard?name=coast.json',board))
        plans = self.post(path+'assemble',analysis_id=updated['analysis_id'],shot='S02')
        data = self.post(path+'export',plan_id=plans['plan_id'],index=0,format='json')
        self.assertEqual(set(data['subtitles']['entries'][0]['takes']),{'T3'})
        self.assertEqual(asyncio.run(request(self.app,'PUT',path+'subtitles?name=bad.txt',raw))[0],400)
        self.assertEqual(asyncio.run(request(self.app,'DELETE',path+'subtitles'))[0],200)
        self.assertNotIn('subtitles',self.post(path+'analyze'))

    def test_reference_match_reanalysis_and_clear(self):
        pid = self.post('/api/demo')['id']
        path = f'/api/projects/{pid}/'
        initial = self.post(path + 'analyze')
        image = (self.root / 'demo' / 'reference.png').read_bytes()
        url = path + 'reference?name=test.png'
        self.assertEqual(asyncio.run(request(self.app, 'PUT', url, image))[0], 200)
        report = self.post(path + 'analyze')
        self.assertNotEqual(initial['analysis_id'], report['analysis_id'])
        self.assertEqual(report['takes'][0]['reference']['best_time'], 5.25)
        self.assertEqual(report['reference']['source'], 'test.png')
        self.assertEqual(asyncio.run(request(self.app, 'GET', path + 'media/reference.png'))[0], 200)
        self.assertEqual(asyncio.run(request(self.app, 'PUT', url, b'bad'))[0], 400)
        self.assertEqual(asyncio.run(request(self.app, 'PUT', path+'reference?name=../x.png', image))[0], 400)
        self.assertEqual(asyncio.run(request(self.app, 'PUT', url, bytes(8 * 1024**2 + 1)))[0], 413)
        plans = self.post(path + 'assemble', analysis_id=report['analysis_id'], target=.5,
                          reference_weight=.35)
        data = self.post(path + 'export', plan_id=plans['plan_id'], index=0, format='json')
        self.assertEqual(data['plans']['reference_weight'], .35)
        self.assertGreater(data['selected']['reference_score'], 99)
        self.assertEqual(data['analysis']['takes'][0]['reference'], report['takes'][0]['reference'])
        updated = self.post(path + 'analyze', step=1)
        self.assertEqual(updated['reference'], report['reference'])
        self.assertEqual(updated['takes'][0]['timeline'][0]['reference_time'], .5)
        self.assertEqual(asyncio.run(request(self.app, 'DELETE', path + 'reference'))[0], 200)
        cleared = self.post(path + 'analyze', step=1)
        self.assertNotIn('reference', cleared)
        self.assertNotIn('reference_score', cleared['takes'][0]['timeline'][0])
        self.assertFalse((self.root / pid / 'reference.png').exists())

    def test_reshoot_updates_with_cached_plans(self):
        pid = self.post('/api/demo')['id']
        path = f'/api/projects/{pid}/'
        report = self.post(path + 'analyze')
        rules = dict(analysis_id=report['analysis_id'], target=6)
        first = self.post(path + 'assemble', **rules)
        cue = '00:03,600 --> 00:03,900\n补拍测试'.encode()
        code, _, _ = asyncio.run(request(self.app, 'PUT', path+'subtitles?name=line.srt', cue))
        self.assertEqual(code, 200)
        second = self.post(path + 'assemble', **rules)
        self.assertEqual(first['plan_id'], second['plan_id'])
        self.assertNotEqual(first['reshoot_suggestions'], second['reshoot_suggestions'])
        items = second['reshoot_suggestions']
        self.assertEqual(items[0]['subtitle_blocks'], [1])
        data = self.post(path + 'export', plan_id=first['plan_id'], index=0, format='json')
        self.assertEqual(items, data['reshoot_suggestions'])
