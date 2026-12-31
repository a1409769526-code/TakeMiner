import unittest

from takeminer.reshoot import reshoot_suggestions
from takeminer.subtitles import align_subtitles, parse_srt


def take(key, *tags):
    return dict(id=key, timeline=[
        dict(start=i/2, end=(i+1)/2, state='broken' if tag else 'usable',
             score=0 if tag else 100, tags=[tag, '未检出人脸'] if tag else [])
        for i, tag in enumerate(tags)])


class ReshootTests(unittest.TestCase):
    def test_clean_and_recoverable(self):
        clean = take('T1', '', '')
        self.assertEqual(reshoot_suggestions(dict(takes=[clean])), [])
        other = take('T2', '模糊', '黑帧')
        clean['timeline'][0]['state'] = 'review'
        self.assertEqual(reshoot_suggestions(dict(takes=[clean, other])), [])

    def test_shared_gap_scope_and_prompt(self):
        data = dict(takes=[take('T1', '黑帧', '过曝', '模糊', ''),
                           take('T2', '', '疑似冻结', '色彩跳变', '')])
        item, = reshoot_suggestions(data)
        self.assertEqual((item['start'], item['end'], item['suggested_seconds']), (.5, 1.5, 1))
        self.assertEqual(set(item['reasons']), {'过曝', '模糊', '疑似冻结', '色彩跳变'})
        for text in ('启发式', '1.0 秒', '画面［待填］', '动作［待填］', '光线［待填］', '构图［待填］'):
            self.assertIn(text, item['prompt'])
        self.assertEqual(item['priority'], '中')

    def test_subtitles_and_separate_shots(self):
        takes = [take('T1', '', '黑帧'), take('T2', '', '')]
        parsed = parse_srt('00:00 --> 00:00,500\n甲\n\n00:00,750 --> 00:01\n乙')
        report = dict(takes=takes, subtitles=align_subtitles(parsed, takes))
        self.assertEqual(reshoot_suggestions(report), [])
        report['board'] = dict(groups={'T1':'S01', 'T2':'S02'})
        item, = reshoot_suggestions(report)
        self.assertEqual((item['shot_id'], item['subtitle_blocks'], item['priority']), ('S01', [2], '高'))
        self.assertIn('字幕覆盖区崩坏', item['reasons'])

    def test_candidates_and_shortfall(self):
        data = dict(takes=[take('T1', '黑帧', '', '')])
        plans = dict(target=1, candidates=[dict(duration=.75, clips=[dict(take='T1', start=0, end=.75)])])
        source, deficit = reshoot_suggestions(data, plans)
        self.assertEqual((source['priority'], source['affected_candidates']), ('高', [1]))
        self.assertEqual((deficit['timeline'], deficit['suggested_seconds']), ('output', .25))
        plans['candidates'].append(dict(duration=1, clips=[dict(take='T1', start=.5, end=1.5)]))
        source, = reshoot_suggestions(data, plans)
        self.assertEqual((source['priority'], source['affected_candidates']), ('中', [1]))
