import unittest

from takeminer.subtitles import align_subtitles, parse_srt


class SubtitleTests(unittest.TestCase):
    def setUp(self):
        self.take = dict(id='T1', timeline=[
            dict(start=i*.5, end=(i+1)*.5, state=state, score=score)
            for i,(state, score) in enumerate([('usable',90), ('review',55), ('broken',10)])])

    def test_multiline_missing_number_and_timestamps(self):
        raw = '\ufeff17\r\n0:00:00,25 --> 00:01.005\r\n第一行\r\n第二行\r\n \r\n00:01->00:02\r\n末行'
        parsed = parse_srt(raw.encode(), 'clip.SRT')
        self.assertEqual(parsed['errors'], [])
        a,b = parsed['entries']
        self.assertEqual((a['number'],a['start'],a['end'],a['text']), ('17',.25,1.005,'第一行\n第二行'))
        self.assertIsNone(b['number'])
        self.assertEqual((b['start'],b['end']), (1,2))
        self.assertEqual(parse_srt(raw.lstrip('\ufeff').encode('utf-16'))['entries'], parsed['entries'])

    def test_bad_blocks_and_encoding(self):
        parsed = parse_srt('oops\n\n1\n00:70 --> 01:45\n坏\n\n00:02 --> 00:01\n倒序\n\n00:00 --> 00:03\n\n00:03 → 00:04\n保留')
        self.assertEqual([e['block'] for e in parsed['errors']], [1,2,3,4])
        self.assertEqual(parsed['entries'][0]['text'],'保留')
        self.assertFalse(parse_srt('')['entries'])
        self.assertTrue(parse_srt('')['errors'])
        with self.assertRaises(ValueError):
            parse_srt(b'\xff\x80')
        with self.assertRaises(ValueError):
            parse_srt('invalid','wrong.txt')

    def test_weighted_partial_overlap_and_multiple_takes(self):
        parsed = parse_srt('00:00.25 --> 00:01.125\n跨片')
        other = dict(id='T2', timeline=[dict(start=0, end=2, state='usable', score=100)])
        result = align_subtitles(parsed, [self.take,other])
        a,b = result['entries'][0]['takes'].values()
        self.assertEqual([s['overlap_seconds'] for s in a['segments']], [.25,.5,.125])
        self.assertEqual(a['overlap_seconds'], .875)
        self.assertEqual(a['ratios'], dict(usable=.285714,review=.571429,broken=.142857))
        self.assertTrue(a['needs_reshoot'])
        self.assertFalse(b['needs_reshoot'])
        self.assertEqual(b['ratios']['usable'],1)
        self.assertNotIn('takes',parsed['entries'][0])

    def test_boundaries_and_off_timeline(self):
        parsed = parse_srt('00:00.5 --> 00:01\n刚好相接\n\n00:01.25 --> 00:02\n超出\n\n00:01.5 --> 00:03\n完全越界')
        a,b,c = [e['takes']['T1'] for e in align_subtitles(parsed,[self.take])['entries']]
        self.assertEqual([s['index'] for s in a['segments']],[1])
        self.assertFalse(a['needs_reshoot'])
        self.assertEqual((b['overlap_seconds'],b['uncovered_seconds'],b['ratios']['broken']),(.25,.5,1))
        self.assertTrue(b['needs_reshoot'])
        self.assertFalse(c['needs_reshoot'])
        self.assertEqual(c['segments'],[])
        self.assertEqual(sum(c['ratios'].values()),0)
