import unittest

import cv2
import numpy as np

from takeminer.assembly import assemble
from takeminer.reference import decode_image, features, similarity
from tests.test_core import report


class ReferenceTests(unittest.TestCase):
    def test_same_and_different(self):
        image = np.zeros((90, 160, 3), np.uint8)
        image[20:40, 50:90] = (20, 200, 80)
        ref = features(image)
        self.assertEqual(similarity(ref, features(image.copy())), 100)
        self.assertLess(similarity(ref, features(255 - image)), 15)
        self.assertLess(similarity(ref, features(np.fliplr(image))), 95)

    def test_images_and_corruption(self):
        image = np.full((30, 60, 3), 195, np.uint8)
        for ext in ('.png', '.jpg', '.webp'):
            raw = cv2.imencode(ext, image)[1].tobytes()
            self.assertEqual(decode_image(raw, '图' + ext).shape, (54, 96, 3))
        for raw in (b'', b'not png', b'\x89PNG\r\n\x1a\n'):
            with self.assertRaisesRegex(ValueError, '参考图'):
                decode_image(raw, 'bad.png')

    def test_weight_changes_ranking_only_when_requested(self):
        data = report([95], [80])
        original = assemble(data, 1)
        with self.assertRaisesRegex(ValueError, '参考图'):
            assemble(data, 1, reference_weight=.35)
        data['reference'] = {'source': 'ref.png'}
        for take, match in zip(data['takes'], (0, 100)):
            take['timeline'][0]['reference_score'] = match
        baseline = assemble(data, 1)['candidates']
        self.assertEqual([{k:v for k,v in c.items() if k != 'reference_score'} for c in baseline],
                         original['candidates'])
        weighted = assemble(data, 1, reference_weight=.35)['candidates'][0]
        self.assertEqual(weighted['clips'][0]['take'], 'T2')
        self.assertEqual((weighted['score'], weighted['quality'], weighted['reference_score']), (87, 80, 100))
        self.assertEqual(data['takes'][1]['timeline'][0]['score'], 80)
        for invalid in (-.1, 1.1, float('nan')):
            with self.assertRaisesRegex(ValueError, '权重'):
                assemble(data, 1, reference_weight=invalid)

    def test_partial_slice_duration_and_locks(self):
        data = report([90, 60, 50])
        data['reference'] = {'source': 'ref.png'}
        for row, score in zip(data['takes'][0]['timeline'], (0, 100, 100)):
            row['reference_score'] = score
        best = assemble(data, 1, locks=[('T1', .25, 1.25)], reference_weight=.5)['candidates'][0]
        self.assertEqual((best['quality'], best['reference_score'], best['score']), (82.5, 25, 53.75))
