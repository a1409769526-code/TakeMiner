import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from takeminer.batch import analyze_batch
from takeminer.config import Settings
from tests.test_integration import cli


def fake_take(path, cfg, detector, name):
    return dict(id=name, path=str(path), metadata=dict(duration=2, width=64, height=48),
                score=50, warnings=[], face_status='unavailable',
                intervals=dict(usable=[dict(start=1, end=2)], broken=[dict(start=0, end=1)], review=[]),
                timeline=[dict(start=i/2, end=(i+1)/2, score=0 if i<2 else 100,
                               tags=['黑帧'] if i<2 else [], metrics={}) for i in range(4)])


class BatchTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.cache = self.root/'cache'
        self.first = self.root/'A.MP4'
        self.first.write_bytes(b'original')
        sub = self.root/'nested'
        sub.mkdir()
        self.copy = sub/'duplicate.mov'
        self.copy.write_bytes(self.first.read_bytes())
        (sub/'ignore.txt').write_text('not a video')

    @patch('takeminer.batch.analyze_take', side_effect=fake_take)
    def test_duplicate_and_disk_hits(self, analyze):
        first = analyze_batch([self.root], recursive=True, cache_dir=self.cache)
        self.assertEqual(analyze.call_count, 1)
        self.assertEqual([f['cache_hit'] for f in first['files']], [False, True])
        self.assertEqual(first['files'][0]['hash'], hashlib.sha256(b'original').hexdigest())
        self.assertEqual(first['files'][0]['hash'], first['files'][1]['hash'])
        self.assertEqual(first['files'][0]['problem_intervals'], {'黑帧':[dict(start=0,end=1)]})
        self.assertEqual(first['files'][0]['usable_seconds'], 1)
        self.assertEqual(first['files'][0]['resolution'], dict(width=64,height=48))
        self.assertEqual(first['files'][1]['best_candidate']['clips'][0]['take'], 'T2')
        self.assertEqual(first['takes'][1]['path'], str(self.copy))
        second = analyze_batch([self.copy], cache_dir=self.cache, target_seconds=.75)
        self.assertEqual(analyze.call_count, 1)
        self.assertEqual(second['summary']['cache_hits'], 1)
        self.assertEqual(second['files'][0]['best_candidate']['duration'], .75)
        self.assertEqual(second['takes'][0]['id'], 'T1')

    @patch('takeminer.batch.analyze_take', side_effect=fake_take)
    def test_content_settings_and_corrupt_cache(self, analyze):
        def run(cfg=Settings()):
            return analyze_batch([self.root], cfg, cache_dir=self.cache)['files']
        self.assertEqual(len(run()), 1)
        self.assertTrue(run()[0]['cache_hit'])
        next(self.cache.rglob('*.json')).write_text('{')
        self.assertFalse(run()[0]['cache_hit'])
        self.first.write_bytes(b'modified')
        self.assertFalse(run()[0]['cache_hit'])
        self.assertFalse(run(Settings(step=1))[0]['cache_hit'])
        self.assertEqual(analyze.call_count, 4)

    @patch('takeminer.batch.analyze_take', side_effect=fake_take)
    def test_no_cache(self, analyze):
        result = analyze_batch([self.root], recursive=True, cache_dir=None)
        self.assertEqual(analyze.call_count, 2)
        self.assertEqual(result['summary']['cache_hits'], 0)
        self.assertFalse(self.cache.exists())

    def test_bad_files_still_emit_json(self):
        proc = cli('analyze',self.root,'--json','--no-cache','--no-recursive',check=False)
        self.assertEqual(proc.returncode, 2)
        report = json.loads(proc.stdout)
        self.assertEqual(report['summary']['failed'], 1)
        self.assertEqual(report['files'], report['errors'])
        self.assertTrue(report['errors'][0]['error'])
        self.assertEqual(report['takes'], [])
