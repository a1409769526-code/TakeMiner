import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

import cv2
import numpy as np

from takeminer.analysis import analyze
from takeminer.demo import generate


def cli(*args, stdin=None, check=True):
    return subprocess.run([sys.executable, '-m', 'takeminer', *args], input=stdin,
                          capture_output=True, text=True, check=check, timeout=60)


class PipelineTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(temp.cleanup)
        cls.folder = Path(temp.name) / '样片 01'
        generate(cls.folder)
        cls.truth = json.loads((cls.folder / 'ground-truth.json').read_text())
        cls.result = cli('analyze', cls.folder, '--json')
        cls.report = json.loads(cls.result.stdout)

    def test_metadata_timeline(self):
        takes = self.report['takes']
        self.assertEqual(len(takes), 3)
        for t in takes:
            meta = t['metadata']
            self.assertEqual((meta['width'], meta['height'], meta['fps']), (320, 180, 16))
            self.assertAlmostEqual(meta['duration'], 8, places=2)
            self.assertEqual(len(t['timeline']), 16)
            self.assertEqual(t['timeline'][-1]['end'], meta['duration'])
            self.assertTrue(t['intervals']['usable'])
            self.assertTrue(t['intervals']['broken'])
            for row in t['timeline']:
                self.assertTrue(0 <= row['score'] <= 100)
                self.assertTrue(row['reasons'])
        self.assertEqual(takes[0]['metadata']['audio_tracks'][0]['sample_rate'], 48000)
        self.assertFalse(takes[2]['metadata']['audio_tracks'])
        self.assertTrue(any('无音轨' in w for w in takes[2]['warnings']))

    def test_planted_events(self):
        for take in self.report['takes']:
            for event in self.truth['takes'][Path(take['path']).name]:
                if event['issue'] == '人物消失':
                    continue
                with self.subTest(event=event):
                    rows = [row for row in take['timeline'] if event['start'] <= row['start'] < event['end']]
                    self.assertTrue(any(event['issue'] in r['tags'] for r in rows))
                    if event['issue'] in ('黑帧', '疑似冻结'):
                        self.assertTrue(all(event['issue'] in r['tags'] and r['state'] == 'broken' for r in rows))

    def test_pipeline_json(self):
        out = cli('assemble', '-', '--target', '6', '--json', stdin=self.result.stdout)
        plans = json.loads(out.stdout)['candidates']
        self.assertEqual(len(plans), 3)
        self.assertEqual({p['duration'] for p in plans}, {6})
        self.assertTrue({'single_take', 'multi_take'} <= {p['kind'] for p in plans})

    def test_files_config_and_options(self):
        cfg = self.folder / 'cfg.json'
        cfg.write_text('{"blur_variance": 32}')
        report = self.folder / 'result.json'
        cli('analyze', self.folder / '01_coast.mp4', self.folder / '03_coast.webm',
            '--step', '1', '--config', cfg, '-o', report)
        data = json.loads(report.read_text())
        self.assertEqual(len(data['takes']), 2)
        self.assertEqual(len(data['takes'][0]['timeline']), 8)
        self.assertEqual(data['settings']['blur_variance'], 32)
        plans = json.loads(cli('assemble', report, '--target', '3', '--lock', 'T1:2:2.5',
                               '--exclude', 'T2:0:1').stdout)['candidates']
        self.assertTrue(plans)
        for plan in plans:
            self.assertTrue(any(c['take'] == 'T1' and c['start'] <= 2 and c['end'] >= 2.5 for c in plan['clips']))
            self.assertTrue(all(c['start'] >= 1 for c in plan['clips'] if c['take'] == 'T2'))

    def test_partial_tail_and_injected_detector(self):
        from takeminer.config import Settings
        take = analyze([self.folder / '01_coast.mp4'], Settings(step=.7),
                       detector=lambda _: [(70, 50, 25, 30)])['takes'][0]
        self.assertEqual(take['face_status'], 'detected')
        self.assertEqual(take['timeline'][-1]['start'], 7.7)
        self.assertEqual(take['timeline'][-1]['end'], 8)
        self.assertEqual(take['timeline'][-1]['metrics']['face']['count'], 1)
        self.assertNotIn('色彩跳变', take['timeline'][1]['tags'])

    def test_no_faces(self):
        take = analyze([self.folder / '03_coast.webm'], detector=lambda _: [])['takes'][0]
        self.assertEqual(take['face_status'], 'no_faces')
        self.assertIn('未检出人脸', take['timeline'][0]['tags'])

    def test_cli_errors(self):
        for args in [('analyze', self.folder / 'missing.mp4', '--json'),
                     ('assemble', '-', '--target', '0'), ('analyze', self.folder, '--step', '-1')]:
            out = cli(*args, check=False, stdin=self.result.stdout)
            self.assertEqual(out.returncode, 2)
            self.assertEqual(out.stdout, '')
            self.assertIn('废片回收', out.stderr)
            self.assertNotIn('Traceback', out.stderr)

    def test_recursive_batch_cli(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            nested = root/'takes'/'more'
            nested.mkdir(parents=True)
            data = (self.folder/'01_coast.mp4').read_bytes()
            (root/'takes'/'a.mp4').write_bytes(data)
            (root/'takes'/'broken.mov').write_bytes(b'broken file')
            (nested/'copy.mp4').write_bytes(data)
            args = ('analyze', root/'takes', '--json', '--cache-dir', root/'cache')
            output = root/'reports'/'batch.json'
            proc = cli(*args,'--recursive','--target-seconds','3','--output',output)
            self.assertEqual(proc.stdout, '')
            report = json.loads(output.read_text())
            self.assertEqual(report['summary'],dict(total=3,succeeded=2,failed=1,cache_hits=1))
            self.assertEqual([f['status'] for f in report['files']], ['ok','error','ok'])
            self.assertEqual(report['files'][0]['problem_intervals']['黑帧'],[dict(start=0,end=1)])
            self.assertEqual(report['files'][2]['best_candidate']['duration'],3)
            self.assertEqual(report['takes'][1]['id'],'T2')
            self.assertEqual(len(report['errors']),1)
            again = json.loads(cli(*args, '-r').stdout)
            self.assertEqual(again['summary']['cache_hits'],2)
            fresh = json.loads(cli(*args,'--no-cache').stdout)
            self.assertEqual(fresh['summary']['cache_hits'],0)
            self.assertEqual(fresh['summary']['total'],2)

    def test_srt_analysis_assemble_and_export(self):
        srt = self.folder/'coast.srt'
        self.assertTrue(srt.exists())
        report = self.folder/'aligned.json'
        cli('analyze',self.folder,'--srt',srt,'--json','-o',report)
        analysis = json.loads(report.read_text())
        self.assertTrue(analysis['reshoot_suggestions'])
        aligned = analysis['subtitles']
        self.assertEqual(len(aligned['entries']),4)
        self.assertEqual(aligned['entries'][0]['takes']['T1']['ratios']['broken'],.5)
        plans = self.folder/'aligned-plans.json'
        cli('assemble',report,'--target','6','-o',plans)
        self.assertEqual(json.loads(plans.read_text())['subtitles'],aligned)
        out = self.folder/'export.json'
        cli('export',report,'--plans',plans,'--format','json','-o',out)
        exported = json.loads(out.read_text())
        self.assertEqual(exported['subtitles'],aligned)
        self.assertEqual(exported['reshoot_suggestions'], json.loads(plans.read_text())['reshoot_suggestions'])
        self.assertNotIn('reshoot_suggestions', exported['analysis'])
        damaged = self.folder/'incomplete.srt'
        damaged.write_text('broken\n\n00:01 --> 00:02\n新台词',encoding='utf8')
        cli('export',report,'--target','6','--srt',damaged,'--format','json','-o',out)
        changed = json.loads(out.read_text())['subtitles']
        self.assertEqual(changed['errors'][0]['block'],1)
        self.assertEqual(changed['entries'][0]['text'],'新台词')

    def test_cli_reference_and_cache(self):
        image = self.folder / 'reference.png'
        args = ('analyze', self.folder, '--json', '--cache-dir', self.folder / 'ref-cache')
        data = json.loads(cli(*args, '--reference', image).stdout)
        self.assertEqual(data['summary']['succeeded'], 3)
        for take, summary in zip(data['takes'], data['files']):
            ref = take['reference']
            self.assertEqual(summary['reference'], ref)
            self.assertIn('reference_score', summary['best_candidate'])
            self.assertTrue(all(r['start'] <= r['reference_time'] < r['end'] and
                                0 <= r['reference_score'] <= 100 for r in take['timeline']))
        match = data['takes'][0]['reference']
        self.assertEqual(match['best_time'], 5.25)
        self.assertGreater(match['best_score'], 99)
        self.assertLess(match['first_frame_score'], 10)
        self.assertTrue(all(t['reference']['best_score'] < match['best_score'] for t in data['takes'][1:]))
        cached = json.loads(cli(*args).stdout)
        self.assertEqual(cached['summary']['cache_hits'], 3)
        self.assertNotIn('reference', cached['takes'][0])
        self.assertNotIn('reference_score', cached['takes'][0]['timeline'][0])
        black = self.folder / 'black.png'
        black.write_bytes(cv2.imencode('.png', np.zeros((32, 32, 3), np.uint8))[1].tobytes())
        changed = json.loads(cli('analyze', self.folder / '01_coast.mp4', '--cache-dir',
                                 self.folder / 'ref-cache', '--json', '--reference', black).stdout)
        self.assertTrue(changed['files'][0]['cache_hit'])
        self.assertEqual(changed['files'][0]['reference']['first_frame_score'], 100)
        self.assertEqual(changed['takes'][0]['reference']['best_time'], 0)
        plans = json.loads(cli('assemble', '-', '--target', '.5', '--reference-weight', '.35',
                               stdin=json.dumps(data)).stdout)
        self.assertEqual(plans['candidates'][0]['clips'], [dict(take='T1', start=5, end=5.5)])

    def test_invalid_reference_cli(self):
        bad = self.folder / 'bad.png'
        bad.write_bytes(b'broken')
        proc = cli('analyze', self.folder, '--reference', bad, '--json', check=False)
        self.assertEqual(proc.returncode, 2)
        self.assertIn('参考图', proc.stderr)
        self.assertNotIn('Traceback', proc.stderr)
