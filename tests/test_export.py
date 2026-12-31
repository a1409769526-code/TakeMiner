import csv
import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest
from xml.etree import ElementTree as ET

from takeminer.export import estimate, export_candidate
from takeminer.storyboard import parse_board, group_takes, for_shot

EXAMPLES = Path(__file__).resolve().parents[1] / 'examples'


class ExportTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        rows = [dict(start=i, end=i+1, score=95, tags=['近静止'], reasons=['测试，含逗号'])
                for i in range(3)]
        self.report = dict(version=1, takes=[dict(id=f'T{i}', path=str(self.root/f'S0{i}_take2 &海.mp4'),
                           metadata=dict(duration=3, width=320, height=180, fps=16, audio_tracks=[]),
                           timeline=rows) for i in (1, 2)])
        self.plan = dict(clips=[dict(take='T1', start=1.2, end=2.2),
                                dict(take='T2', start=0, end=1.5)], duration=2.5)
        self.plans = dict(candidates=[self.plan])

    def test_board(self):
        for suffix in ['csv','json']:
            shots = parse_board((EXAMPLES / f'coast.{suffix}').read_bytes(), '.'+suffix)
            self.assertIn('乘客', shots[0]['characters'])
            self.assertTrue(shots[0]['dialogue'])
            self.assertTrue(shots[0]['notes'])
            self.assertIn('03_coast.webm', shots[-1]['files'])
        board = group_takes(shots, self.report['takes'])
        self.assertEqual(board['groups'], {'T1':'S01', 'T2':'S02'})
        report = for_shot(dict(self.report, board=board), 'S02')
        self.assertEqual(report['shot']['target'], 2)
        self.assertEqual([t['id'] for t in report['takes']], ['T2'])
        board = group_takes(shots, self.report['takes'], {'T1':'S02'})
        self.assertEqual(board['groups']['T1'], 'S02')
        for raw in [b'shot,duration\nA,0', b'shot,duration\nA,3\na,4']:
            with self.assertRaises(ValueError):
                parse_board(raw,'.csv')

    def test_cost(self):
        data = estimate(self.plan, 2.35, 1)
        self.assertEqual((data['recovered_seconds'],data['avoided_generations'],data['estimated_savings']),
                         (2.5, 3, 7.05))
        self.assertIn('估算', data['formula'])
        self.assertEqual(estimate(self.plan, 1, 2.5)['avoided_generations'], 1)
        for args in [(1,0),(-1,5)]:
            with self.assertRaises(ValueError):
                estimate(self.plan, *args)

    def test_report_and_edit_files(self):
        for fmt in ('edl','fcpxml','csv','json'):
            export_candidate(self.report,self.plans,0,fmt,self.root/f'x.{fmt}',fps=30,cost=12)
        edl = (self.root/'x.edl').read_text()
        events = [line.split() for line in edl.splitlines() if re.match(r'^\d{3} ',line)]
        self.assertEqual(len(events), len(self.plan['clips']))
        self.assertEqual(events[0][1:], ['T1','V','C','00:00:01:06','00:00:02:06','00:00:00:00','00:00:01:00'])
        self.assertEqual(events[1][-2:], ['00:00:01:00','00:00:02:15'])
        tree = ET.parse(self.root/'x.fcpxml')
        self.assertEqual(tree.getroot().tag,'fcpxml')
        self.assertEqual(len(tree.findall('resources/asset')), 2)
        clips = tree.findall('.//asset-clip')
        self.assertEqual(clips[0].get('start'),'6/5s')
        self.assertEqual(clips[1].get('duration'),'3/2s')
        self.assertEqual(clips[1].get('offset'),'1s')
        self.assertEqual(tree.find('.//media-rep').get('src'), Path(self.report['takes'][0]['path']).as_uri())
        with (self.root/'x.csv').open(encoding='utf-8-sig', newline='') as f:
            rows = list(csv.reader(f))
        self.assertEqual(len(rows),7)
        self.assertEqual(rows[1],['T1','0','1','95','近静止','测试，含逗号'])
        data = json.loads((self.root/'x.json').read_text())
        self.assertEqual(data['analysis'], self.report)
        self.assertEqual(data['selected'], self.plan)
        self.assertEqual(data['cost']['estimated_savings'],12)

    def test_cli_export(self):
        path = self.root/'analysis.json'
        path.write_text(json.dumps(self.report))
        dest = self.root/'cut.json'
        subprocess.run([sys.executable,'-m','takeminer','export',path,'--format','json','--candidate','1',
                        '--storyboard',EXAMPLES/'coast.json','--shot','S02','--assign','T1=S02',
                        '--cost','3','--generation-seconds','1','-o',dest], check=True, capture_output=True)
        self.assertTrue(dest.is_file())
        data = json.loads(dest.read_text())
        self.assertEqual(len(data['analysis']['takes']),2)
        self.assertEqual(data['plans']['target'],2)
        self.assertEqual(data['cost']['estimated_savings'],6)
