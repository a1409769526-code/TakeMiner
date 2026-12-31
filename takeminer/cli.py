"""废片回收命令行。"""
import argparse
import json
from pathlib import Path
import sys
import cv2

from .reshoot import reshoot_suggestions
from .batch import DEFAULT_CACHE, analyze_batch
from .assembly import assemble
from .config import Settings
from .reference import Reference
from .export import FORMATS, estimate, export_candidate
from .subtitles import align_subtitles, parse_srt
from .storyboard import parse_board, group_takes, for_shot


def interval(text):
    try:
        key, start, end = text.split(':')
        return key, float(start), float(end)
    except ValueError:
        raise argparse.ArgumentTypeError('请按 T1:起秒:止秒 填写区间') from None


def parser():
    p = argparse.ArgumentParser(prog='takeminer', description='废片回收 · 别整镜重抽，先找出值得留下的几秒。本地处理，无需密钥。')
    sub = p.add_subparsers(dest='command', required=True, title='命令')
    a = sub.add_parser('analyze', help='给同一镜头的多个 take 按时间片评分', description='批量分析本地视频，默认只扫描当前层。坏文件单独记录。')
    a.add_argument('inputs', nargs='+', metavar='路径', help='一个或多个文件或目录，支持 MP4、MOV、WebM 等')
    a.add_argument('--reference', type=Path, help='本地参考图（PNG/JPEG/WebP），按外观启发式匹配，非语义识别')
    a.add_argument('--step', type=float, help='每片秒数，默认 0.5')
    depth = a.add_mutually_exclusive_group()
    depth.add_argument('-r', '--recursive', action='store_true', help='递归扫描子目录')
    depth.add_argument('--no-recursive', '--non-recursive', dest='recursive', action='store_false',
                       help='仅扫描当前层（默认）')
    a.set_defaults(recursive=False)
    a.add_argument('--target-seconds', type=float, default=6, help='每个文件的候选目标秒数，默认 6')
    a.add_argument('--cache-dir', type=Path, default=DEFAULT_CACHE, help='评分缓存目录，默认 .takeminer-cache')
    a.add_argument('--no-cache', action='store_true', help='跳过缓存读写和批内复用，仍计算内容哈希')
    b = sub.add_parser('assemble', help='从分析 JSON 规划剪辑', description='按输入顺序拼镜，仅输出方案。区间左闭右开，可重复指定。')
    e = sub.add_parser('export', help='导出候选视频、剪辑清单或报告')
    e.add_argument('--plans', type=Path, help='已有 assemble 方案 JSON，省略则按参数拼镜')
    e.add_argument('--format', required=True, choices=FORMATS, help='文件格式')
    e.add_argument('--candidate', type=int, default=1, help='方案序号，从 1 开始')
    e.add_argument('--fps', type=int, default=25, help='整数帧率，默认 25')
    e.add_argument('-o', '--output', type=Path, required=True, help='导出文件路径')
    for command in (b, e):
        command.add_argument('report', help='analyze --json 结果，使用 - 从标准输入读取')
        command.add_argument('--target', type=float, help='目标秒数，默认取所选分镜时长')
        command.add_argument('--shot', help='选取分镜表中的镜号，如 S01')
        command.add_argument('--lock', type=interval, metavar='T1:1:2.5', action='append', default=[], help='锁定源区间')
        command.add_argument('--exclude', type=interval, metavar='T2:0:1', action='append', default=[], help='排除源区间')
        command.add_argument('--cost', type=float, help='单次生成成本（积分，未提供时沿用已有方案或取 0）')
        command.add_argument('--generation-seconds', type=float, help='单次生成秒数，未提供时沿用已有方案或取 5')
    for command in (a, b, e):
        command.add_argument('--reference-weight', type=float, default=0,
                             help='参考匹配权重 0–1，默认 0 保持原排序。需要带匹配分的分析结果')
        command.add_argument('--srt', '--subtitles', type=Path, help='按每条源视频的时间轴对齐 SRT 字幕')
        command.add_argument('--storyboard', type=Path, help='分镜表 CSV 或 JSON')
        command.add_argument('--assign', action='append', default=[], metavar='T1=S01', help='手动指定素材所属镜号，可重复')
        command.add_argument('--config', type=Path, help='阈值 JSON 对象，字段见 takeminer/config.py')
    for command in (a, b):
        command.add_argument('--json', action='store_true', help='以 JSON 输出（assemble 默认开启）')
        command.add_argument('-o', '--output', type=Path, help='保存为 JSON 文件，默认输出到终端')
    return p


def read_object(stream):
    data = json.load(stream)
    if not isinstance(data, dict):
        raise ValueError('JSON 顶层应为对象')
    return data


def with_board(report, args):
    if args.storyboard:
        shots = parse_board(args.storyboard.read_bytes(), args.storyboard.suffix)
        overrides = {}
    elif args.assign and 'board' in report:
        shots = report['board']['shots']
        overrides = report['board']['groups'].copy()
    elif args.assign:
        raise ValueError('手动归组需要先提供分镜表')
    else:
        return report
    for assignment in args.assign:
        key, sep, shot = assignment.partition('=')
        if not sep or not shot:
            raise ValueError('请按 T1=S01 指定归组')
        overrides[key] = shot
    return dict(report, board=group_takes(shots, report['takes'], overrides))


def with_subtitles(report, path, planned=None):
    parsed = planned or report.get('subtitles')
    if path:
        parsed = parse_srt(path.read_bytes(), path.name)
    if parsed is not None:
        report['subtitles'] = align_subtitles(parsed, report['takes'])
    return report


def main(argv=None):
    args = parser().parse_args(argv)
    try:
        if args.srt and args.output and args.srt.resolve() == args.output.resolve():
            raise ValueError('请勿覆盖输入字幕')
        overrides = {}
        if args.config:
            with args.config.open(encoding='utf-8') as stream:
                overrides = read_object(stream)
        if args.command == 'analyze':
            if args.reference and args.output and args.reference.resolve() == args.output.resolve():
                raise ValueError('请勿覆盖输入参考图')
            if args.step is not None:
                overrides['step'] = args.step
            result = analyze_batch(args.inputs, Settings(**overrides), recursive=args.recursive,
                                   target_seconds=args.target_seconds, reference_weight=args.reference_weight,
                                   reference=Reference.from_path(args.reference) if args.reference else None,
                                   cache_dir=None if args.no_cache else args.cache_dir)
            result = with_subtitles(with_board(result, args), args.srt)
        else:
            if args.report == '-':
                report = read_object(sys.stdin)
            else:
                with open(args.report, encoding='utf-8') as stream:
                    report = read_object(stream)
            if report.get('version') != 1 or not report.get('takes'):
                raise ValueError('请提供 analyze --json 生成的分析报告')
            report = with_board(report, args)
            if args.output:
                inputs = [args.storyboard, args.config, getattr(args, 'plans', None), Path(args.report)]
                if args.output.resolve() in {p.resolve() for p in inputs if p} | {
                        Path(t['path']).resolve() for t in report['takes']}:
                    raise ValueError('请勿覆盖输入文件')
            saved = getattr(args, 'plans', None)
            if saved:
                if args.reference_weight:
                    raise ValueError('使用已有方案时无法重新加权，请重新拼镜')
                if args.target is not None or args.lock or args.exclude:
                    raise ValueError('使用已有方案时请勿同时指定目标或区间')
                with saved.open(encoding='utf8') as stream:
                    result = read_object(stream)
                if result.get('board') and 'board' not in report:
                    report['board'] = result['board']
            shot = args.shot or (result.get('shot', {}).get('id') if saved else None)
            if report.get('board') and not shot:
                shots = report['board']['shots']
                if len(shots) > 1:
                    raise ValueError('请用 --shot 指定一个镜号')
                shot = shots[0]['id']
            report = for_shot(report, shot)
            if saved:
                if result['sources'] != {t['id']: t['path'] for t in report['takes']}:
                    raise ValueError('方案与所选素材不符')
            else:
                target = args.target if args.target is not None else report.get('shot', {}).get('target')
                if target is None:
                    raise ValueError('请提供 --target 或指定分镜')
                cfg = Settings(**{**report.get('settings', {}), **overrides})
                result = assemble(report, target, args.lock, args.exclude, cfg,
                                  reference_weight=args.reference_weight)
                if shot:
                    result.update(shot=report['shot'], board=report['board'])
            with_subtitles(report, args.srt, result.get('subtitles'))
            if 'subtitles' in report:
                result['subtitles'] = report['subtitles']
            previous = result['candidates'][0].get('cost', {})
            cost = args.cost if args.cost is not None else previous.get('cost_per_generation', 0)
            seconds = (args.generation_seconds if args.generation_seconds is not None
                       else previous.get('generation_seconds', 5))
            for plan in result['candidates']:
                plan['cost'] = estimate(plan, cost, seconds)
            if args.command == 'export':
                stats = export_candidate(report, result, args.candidate-1, args.format, args.output,
                                         fps=args.fps, cost=cost, generation_seconds=seconds)
                print(f"已导出 {args.output} · 估算回收 {stats['recovered_seconds']} 秒，"
                      f"避免 {stats['avoided_generations']} 次，节省 {stats['estimated_savings']} 积分")
                return 0
        result['reshoot_suggestions'] = (reshoot_suggestions(result) if args.command == 'analyze'
                                         else reshoot_suggestions(report, result))
        if args.output:
            sources = result.get('sources', {}).values() if args.command == 'assemble' else (t['path'] for t in result['files'])
            if args.output.resolve() in {Path(p).resolve() for p in sources}:
                raise ValueError('输出路径与源视频相同，请指定其他路径')
            if args.output.resolve() in {p.resolve() for p in (args.config, args.storyboard) if p}:
                raise ValueError('请勿覆盖输入文件')
            args.output.parent.mkdir(parents=True, exist_ok=True)
            args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False) + '\n', encoding='utf-8')
        elif args.json or args.command == 'assemble':
            print(json.dumps(result, ensure_ascii=False, allow_nan=False))
        else:
            if 'board' in result:
                for shot in result['board']['shots']:
                    ids = [k for k, v in result['board']['groups'].items() if v == shot['id']]
                    print(f"镜号 {shot['id']}  {shot['target']} 秒  {', '.join(ids) or '暂无素材'}")
            for t in result['takes']:
                print(f"{t['id']}  {t['path']}  {t['metadata']['duration']:.2f} 秒  均分 {t['score']}")
                if 'reference' in t:
                    m = t['reference']
                    print(f"  参考图启发式匹配  首帧 {m['first_frame_score']} 分  最佳 {m['best_time']} 秒 {m['best_score']} 分")
                for label, key in [('可用', 'usable'), ('复核', 'review'), ('崩坏', 'broken')]:
                    print(f"  {label}  " + ('、'.join(f"{r['start']}–{r['end']} 秒" for r in t['intervals'][key]) or '无'))
                for warning in t['warnings']:
                    print(f"  提示  {warning}")
            if 'subtitles' in result:
                subtitles = result['subtitles']
                print(f"字幕  {len(subtitles['entries'])} 条有效，跳过 {len(subtitles['errors'])} 块")
                for cue in subtitles['entries']:
                    flagged = [k for k, v in cue['takes'].items() if v['needs_reshoot']]
                    if flagged:
                        print(f"  第 {cue['block']} 块  {', '.join(flagged)} 建议补拍或换 take")
                for item in subtitles['errors']:
                    print(f"  第 {item['block']} 块  {item['error']}", file=sys.stderr)
            for item in result['reshoot_suggestions']:
                print(f"  {item['priority']}优先级  {item['prompt']}")
            for failed in result['errors']:
                print(f"废片回收：{failed['path']}：{failed['error']}", file=sys.stderr)
            for warning in result['warnings']:
                print(warning, file=sys.stderr)
        return 2 if args.command == 'analyze' and not result['takes'] else 0
    except (OSError, ValueError, TypeError, KeyError, IndexError, AttributeError, OverflowError, cv2.error) as exc:
        print(f"废片回收：操作失败，请检查路径、参数或 JSON 内容。{exc}", file=sys.stderr)
        return 2
