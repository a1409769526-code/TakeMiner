import unittest
from unittest.mock import patch

import numpy as np

from takeminer.analysis import intervals
from takeminer.assembly import assemble, continuity
from takeminer.config import Settings
from takeminer.scoring import cascade_detector, measure, score


class ScoringTests(unittest.TestCase):
    def setUp(self):
        self.cfg = Settings()
        rng = np.random.default_rng(42)
        self.frames = [rng.integers(30, 200, (80, 120, 3), dtype=np.uint8) for _ in range(4)]

    def evaluate(self, images, detector=None, previous=None, cfg=None):
        cfg = cfg or self.cfg
        m, _ = measure(images, None, detector, cfg)
        m['audio'] = None
        points, tags, reasons = score(m, previous or {}, cfg)
        self.assertTrue(reasons)
        return points, tags, m

    def test_exposure(self):
        for level, label in [(0, '黑帧'), (30, '欠曝'), (255, '过曝'), (128, '模糊')]:
            with self.subTest(level=level):
                points, tags, _ = self.evaluate([np.full_like(self.frames[0], level)] * 4)
                self.assertIn(label, tags)
                self.assertLess(points, self.cfg.usable_score)

    def test_stillness_and_config(self):
        image = self.frames[0]
        self.assertIn('疑似冻结', self.evaluate([image] * 4)[1])
        images = [image, image + 1] * 2
        self.assertIn('近静止', self.evaluate(images)[1])
        self.assertIn('疑似冻结', self.evaluate(images, cfg=Settings(frozen_diff=1.1))[1])
        self.assertIn('采样不足', self.evaluate([image])[1])

    def test_audio(self):
        _, _, m = self.evaluate(self.frames)
        for db, clip, label in [(-70, 0, '静音'), (-42, 0, '响度偏低'), (-2, .08, '疑似爆音')]:
            m['audio'] = dict(rms_db=db, clipped=clip)
            self.assertIn(label, score(m, {}, self.cfg)[1])

    def test_face_measurements_and_fallbacks(self):
        with patch('takeminer.scoring.cv2.data.haarcascades', ''):
            self.assertIsNone(cascade_detector())
        _, tags, m = self.evaluate(self.frames)
        self.assertIsNone(m['face'])
        self.assertIn('人脸检测不可用', tags)
        _, _, old = self.evaluate(self.frames, lambda _: [(0, 0, 10, 10)])
        _, tags, m = self.evaluate(self.frames, lambda _: [(70, 20, 40, 40), (1, 1, 10, 10)], old)
        self.assertEqual(m['face']['count'], 2)
        self.assertEqual(m['face']['center'], [.75, .5])
        self.assertAlmostEqual(m['face']['area'], 1/6, places=4)
        self.assertTrue({'人脸数量变化', '人脸大小跳变', '人脸位置跳变'} <= set(tags))
        _, tags, _ = self.evaluate(self.frames, lambda _: [], m)
        self.assertTrue({'未检出人脸', '人脸消失'} <= set(tags))

    def test_merge_requires_adjacency(self):
        rows = [dict(start=i, end=i+1, state='usable' if i != 2 else 'broken') for i in [0, 1, 2, 3, 5]]
        self.assertEqual(intervals(rows, 'usable'), [dict(start=0, end=2), dict(start=3, end=4),
                                                      dict(start=5, end=6)])
        self.assertEqual(intervals(rows, 'review'), [])

    def test_config_error(self):
        for kwargs in (dict(step=0), dict(samples=2.2), dict(step=float('nan')), dict(usable_score=30)):
            with self.assertRaises(ValueError):
                Settings(**kwargs)


def report(*takes):
    return {'takes': [dict(id=f'T{n}', path=f'{n}.mp4',
                           timeline=[dict(start=i, end=i+1, score=s) for i, s in enumerate(scores)])
                      for n, scores in enumerate(takes, 1)]}


class AssemblyTests(unittest.TestCase):
    def test_candidate_quality_and_cuts(self):
        data = report([100, 100, 10, 10], [0, 0, 99, 99])
        plans = assemble(data, 4)['candidates']
        self.assertEqual(len(plans), 3)
        self.assertEqual(len({str(p['clips']) for p in plans}), 3)
        self.assertEqual(plans[0]['kind'], 'multi_take')
        self.assertEqual(plans[0]['quality'], 99.5)
        self.assertEqual(plans[0]['score'], 94.5)
        self.assertEqual(plans[0]['clips'], [dict(take='T1', start=0, end=2), dict(take='T2', start=2, end=4)])
        self.assertIn('single_take', [p['kind'] for p in plans])
        self.assertEqual(assemble(data, 4, cfg=Settings(join_penalty=60))['candidates'][0]['kind'], 'single_take')

    def test_continuity_cost(self):
        dark = dict(bgr=[20]*3, luma=20)
        light = dict(bgr=[200]*3, luma=200)
        self.assertEqual(continuity(dark, dark), 0)
        data = report([100], [100], [100])
        for t, m in zip(data['takes'], [dark, light, dark]):
            t['timeline'][0]['metrics'] = m
        plan = assemble(data, 2)['candidates'][0]
        self.assertEqual([x['take'] for x in plan['clips']], ['T1', 'T3'])
        self.assertEqual(plan['continuity_cost'], 0)

    def test_best_continuous_fractional(self):
        plans = assemble(report([0, 80, 100, 5]), 1.3)['candidates']
        single = next(p for p in plans if p['kind'] == 'single_take')
        self.assertEqual(single['clips'], [dict(take='T1', start=1.7, end=3)])
        self.assertAlmostEqual(single['quality'], 124 / 1.3, places=3)

    def test_fractional_constraints(self):
        data = report([80, 0, 90], [100, 50, 90])
        locks = [('T1', .25, 1.1), ('T1', 1, 1.25), ('T2', 2, 2.4)]
        plans = assemble(data, 2.45, locks, [('T2', .2, 1.5)])['candidates']
        self.assertTrue(plans)
        for plan in plans:
            self.assertLessEqual(plan['duration'], 2.45)
            for k, a, b in locks:
                self.assertTrue(any(c['take'] == k and c['start'] <= a and c['end'] >= b for c in plan['clips']))
            self.assertFalse(any(c['take'] == 'T2' and c['start'] < 1.5 and c['end'] > .2
                                 for c in plan['clips']))

    def test_impossible_constraints(self):
        data = report([100, 70])
        for locks, excludes in [([('T1', 0, .7)], [('T1', .5, 1)]), ([('T1', 0, 2)], []),
                                ([], [('T1', 0, 2)]), ([('T2', 0, 1)], []), ([('T1', 1, 3)], [])]:
            with self.assertRaises(ValueError):
                assemble(data, 1, locks, excludes)

    def test_subslice_multi_take(self):
        plans = assemble(report([90], [80]), .4)['candidates']
        multi = next(p for p in plans if p['kind'] == 'multi_take')
        self.assertEqual(multi['duration'], .4)
        self.assertEqual([x['take'] for x in multi['clips']], ['T1', 'T2'])

    def test_short_source(self):
        plans = assemble(report([90]), 3)['candidates']
        self.assertEqual(len(plans), 1)
        self.assertEqual(plans[0]['shortfall'], 2)
