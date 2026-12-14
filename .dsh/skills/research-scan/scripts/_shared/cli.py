"""Machine-readable collection and evidence-validation boundary for a local harness."""
from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from pathlib import Path

from paper_search.adapter import PaperAdapter as Sources
from .capabilities import CAPABILITIES
from .config import COMPETITION_SETTINGS, SETTINGS, environment
from .probe import run_probe
from .runtime import collect, export, screen
from .plan import load_plan, validate_plan
from .registry import STATUSES, load_registry, public_summary, resolve_source_id, validate_registry
from paper_search.proceedings import CATALOGS, edition_selection, edition_years
from paper_search.jobs import build_jobs
from .http import SourceError
from paper_search.storage import Library
from github_tracking.jobs import build_jobs as github_jobs
from github_tracking.storage import Library as GitHubLibrary
from github_tracking.adapter import GitHubSources
from dataset_search.adapter import DatasetSources
from dataset_search.jobs import build_jobs as dataset_jobs
from dataset_search.storage import Library as DatasetLibrary
from web_tracking.adapter import WebSources
from web_tracking.jobs import build_jobs as web_jobs
from web_tracking.storage import Library as WebLibrary
from competition_search.adapter import CompetitionSources
from competition_search.jobs import build_jobs as competition_jobs
from competition_search.storage import Library as CompetitionLibrary


PROVIDERS = {
    'dataset_search': {'build_jobs': dataset_jobs, 'library': DatasetLibrary,
                       'sources': lambda env: DatasetSources(env.get('HF_TOKEN'))},
    'paper_search': {'build_jobs': build_jobs, 'library': Library,
                     'sources': lambda env: Sources(env.get('OPENALEX_API_KEY'), env.get('S2_API_KEY'))},
    'github_tracking': {'build_jobs': github_jobs, 'library': GitHubLibrary,
                        'sources': lambda env: GitHubSources(env.get('GITHUB_TOKEN'))},
    'web_tracking': {'build_jobs': web_jobs, 'library': WebLibrary,
                     'sources': lambda env: WebSources(env)},
    'competition_search': {'build_jobs': competition_jobs, 'library': CompetitionLibrary,
                           'sources': CompetitionSources},
}
RUN_INSPECTION_COMMANDS = {'export', 'shortlist', 'report-lint'}


class UsageError(ValueError):
    pass


class Parser(argparse.ArgumentParser):
    def error(self, message):
        raise UsageError('命令参数错误：' + message)


def bounded_integer(minimum, maximum):
    def parse(value):
        try:
            number = int(value)
        except ValueError:
            number = None
        if number is None or not minimum <= number <= maximum:
            raise argparse.ArgumentTypeError(f'须为 {minimum}–{maximum} 的整数')
        return number
    return parse


def parser():
    cli = Parser(prog='research-assistant', description='供本地 DSH 调用的研究采集、保存和证据校验工具；筛选、去重与报告由 DSH 完成')
    cli.add_argument('--json', action='store_true', help='stdout 只输出一个 JSON 文档')
    cli.add_argument('--state-dir', type=Path, help='工作目录内的运行产物目录，默认 .research-assistant')
    cli.add_argument('--quiet', action='store_true', help='省略 stderr 进度')
    commands = cli.add_subparsers(dest='command', required=True)
    commands.add_parser('capabilities', help='列出已注册能力和真实接入状态，无网络')
    sub = commands.add_parser('check-config', help='离线一次检查所选来源的必填与可选凭据')
    sub.add_argument('--sources', nargs='+', required=True)
    sub = commands.add_parser('sources', help='列出来源注册表和凭据配置状态，无网络')
    sub.add_argument('--capability', choices=CAPABILITIES)
    sub.add_argument('--status', choices=sorted(STATUSES))
    sub.add_argument('--implemented', action='store_true', help='仅列出已接入来源')
    sub = commands.add_parser('plan-check', help='校验已确认的 plan，无网络或状态写入')
    sub.add_argument('--plan', type=Path, required=True)
    sub.add_argument('--strict', action='store_true', help='警告也作为错误')
    sub = commands.add_parser('probe', help='联网抽样诊断草稿，每格一次请求，不保存状态')
    sub.add_argument('--plan', type=Path, required=True)
    sub.add_argument('--max-requests', type=bounded_integer(1, 50), default=20, help='请求上限 1–50，默认 20')
    sub.add_argument('--time-budget', type=bounded_integer(10, 300), default=120, help='探测秒数 10–300，默认 120')
    sub.add_argument('--max-hits', type=bounded_integer(100, 100000), default=1000, help='宽词阈值 100–100000，默认 1000')
    partial_help = '兼容参数；已有分页现在总是冻结'
    for name in ('run', 'collect'):
        sub = commands.add_parser(name, help='采集并冻结候选，交给 DSH 筛选')
        sub.add_argument('--plan', type=Path, required=True, help='已由用户确认的 plan v2')
        sub.add_argument('--allow-partial', action='store_true', help=partial_help)
        sub.add_argument('--omit-source', action='append', default=[], metavar='ID', help='显式省略 plan 中的来源或会议 ID，可重复传入')
    sub = commands.add_parser('screen', help='导入 DSH 判断并校验证据，不调用模型')
    sub.add_argument('--run-id', required=True)
    sub.add_argument('--results', type=Path, required=True, help='DSH 编写的 JSON 数组、results 对象或 JSONL')
    sub = commands.add_parser('resume', help='恢复未完成采集，或重新导出待 DSH 处理的产物')
    sub.add_argument('run_id')
    sub.add_argument('--allow-partial', action='store_true', help=partial_help)
    sub = commands.add_parser('status', help='只读查看进度，无网络')
    sub.add_argument('--run-id', required=True)
    sub = commands.add_parser('export', help='只读导出冻结候选的简览或完整视图')
    sub.add_argument('--run-id', required=True)
    sub.add_argument('--view', choices=('brief', 'full'), default='brief')
    sub.add_argument('--out', type=Path, help='可选 JSONL 输出路径，须位于状态目录之外')
    sub.add_argument('--max-chars', type=int, default=300, help='简览摘要字符上限，80–1000，默认 300')
    sub = commands.add_parser('shortlist', help='按候选 ID 只读导出完整冻结记录')
    sub.add_argument('--run-id', required=True)
    sub.add_argument('--ids', type=Path, required=True, help='候选 ID 文件，支持 JSON、JSONL 或纯文本')
    sub.add_argument('--out', type=Path, help='可选 JSONL 输出路径，须位于状态目录之外')
    sub = commands.add_parser('report-lint', help='只读检查已完成 run 的 Markdown 报告')
    sub.add_argument('--run-id', required=True)
    sub.add_argument('--report', type=Path, required=True, help='待检查的 UTF-8 Markdown 报告')
    return cli


def emit(result, json_mode):
    if json_mode or result.get('command') in RUN_INSPECTION_COMMANDS | {'probe', 'check-config'}:
        print(json.dumps(result, ensure_ascii=False))
        return
    if 'help' in result:
        print(result['help'], end='')
    elif result.get('command') == 'capabilities' and result.get('ok'):
        for spec in result['capabilities']:
            print(f"{spec['id']} · {spec['label']} · {'已接入' if spec['implemented'] else '尚未接入'}")
    elif result.get('command') == 'sources' and result.get('ok'):
        for source in result['sources']:
            print(f"{source['id']} · {source['label']} · {source['capability']} · {source['status']} · "
                  f"{'已接入' if source['implemented'] else '尚未接入'}")
    elif result.get('run_id'):
        print(f"运行 {result['run_id']} · {result['phase']} · 候选 {result['counts']['total']} · 已校验 {result['counts']['processed']}")
        print(f"产物目录 {result['paths']['run_dir']}")
        print('下一步：' + {'dsh_screen': 'DSH 筛选并提交 screen --results', 'dsh_report': 'DSH 根据校验结果写报告',
                           'resume': 'resume 恢复采集', 'new_run': '确认预算后创建新 run'}[result['next_action']])
    elif result.get('ok'):
        print('plan 校验通过')
    for item in [*result.get('warnings', []), *result.get('errors', [])]:
        print(f"{item['path']} · {item['message']}", file=sys.stderr)


def load_results(path):
    try:
        contents = path.read_text(encoding='utf-8')
    except UnicodeError:
        raise ValueError('results：文件不是 UTF-8 文本') from None
    try:
        value = json.loads(contents)
    except json.JSONDecodeError:
        if contents.lstrip().startswith('['):
            raise ValueError('results：JSON 数组语法错误，请修复后重交') from None
        rows, errors = [], []
        for line_number, line in enumerate(contents.splitlines(), 1):
            if not line.strip():
                continue
            try:
                rows.append(json.loads(line))
            except json.JSONDecodeError:
                errors.append({'code': 'invalid_json', 'path': f'results.line[{line_number}]',
                               'message': '此行不是完整的 JSON；其他有效行仍会校验保存'})
        if not rows and not errors:
            raise ValueError('results：文件不能为空')
        return rows, errors
    if isinstance(value, dict) and set(value) == {'results'}:
        value = value['results']
    elif isinstance(value, dict) and 'paper_id' in value:
        value = [value]
    return value, []



def snapshot(library, run_id, command, *, errors=None, ok=True):
    manifest = library.manifest(run_id)
    target = library.output_path(run_id)
    paths = {'run_dir': str(target), 'plan': str(target / 'plan.yaml'), 'manifest': str(target / 'manifest.json')}
    for key, name in (('candidates', 'candidates.jsonl'), ('screening', 'screening.jsonl'), ('review', 'review.jsonl')):
        if (target / name).is_file():
            paths[key] = str(target / name)
    phase = manifest['phase']
    action = 'resume' if phase == 'collecting' else 'dsh_report' if phase == 'complete' else 'dsh_screen'
    jobs = library.jobs(run_id)
    collection = {'queries': len(jobs), 'done': sum(j['status'] == 'done' for j in jobs),
                  'pending': sum(j['status'] == 'pending' for j in jobs),
                  'failed': sum(j['status'] in {'failed', 'truncated'} for j in jobs),
                  'pages': sum(j['pages'] for j in jobs),
                  'records': library.db.execute('SELECT COUNT(*) FROM records WHERE run_id=?', (run_id,)).fetchone()[0]}
    budget = manifest.get('budget')
    partial = manifest.get('collection_partial', False)
    warnings = []
    if manifest['capability'] in ('github_tracking', 'dataset_search'):
        partial = partial or any(j['status'] in ('failed', 'truncated') or j.get('capped')
                                 or j.get('incomplete_results') or j.get('enrichment_partial') for j in jobs)
        warnings.extend({'code': 'warning', 'path': 'collection', 'message': note}
                        for note in dict.fromkeys(note for job in jobs for note in job.get('notes', [])))
    if budget and budget['exhausted']:
        partial = True
        if phase == 'collecting' and collection['pages'] == 0:
            action = 'new_run'
        warnings.append({'code': 'budget_exhausted', 'path': 'budget.reason',
                         'message': f"采集预算用尽：{budget['reason']}；报告须披露覆盖缺口"})
    if partial and phase != 'collecting':
        warnings.append({'code': 'warning', 'path': 'collection',
                         'message': '部分来源失败或截断；已冻结已有分页，报告必须披露覆盖缺口'})
    return {'ok': ok, 'command': command, 'capability': manifest['capability'], 'run_id': run_id, 'phase': phase,
            'counts': manifest['screening'], 'collection': collection, 'budget': budget, 'next_action': action, 'paths': paths,
            'coverage': {'omitted_sources': manifest['omitted_sources'], 'review': len(manifest.get('review', [])),
                         'issues': [j['issue'] for j in manifest['jobs'] if j.get('issue')],
                         'partial': partial},
            'tracking': {**manifest['tracking'], 'advanced': False},
            'warnings': warnings, 'errors': errors or [], 'error': errors[0]['message'] if errors else None}


def readonly(root, run_id=None):
    database = root / 'library.sqlite3'
    if not database.is_file():
        raise ValueError('研究库不存在，请先运行 collect --plan')
    library = Library.__new__(Library)
    library.root = root
    library.db = sqlite3.connect(database.as_uri() + '?mode=ro', uri=True)
    library.db.row_factory = sqlite3.Row
    if run_id is None:
        return library
    try:
        capability_id = library.run(run_id)['capability']
        if capability_id in {'web_tracking', 'competition_search'}:
            library_type = PROVIDERS[capability_id]['library']
            reader = library_type.__new__(library_type)
            reader.root, reader.db = root, library.db
            return reader
        return library
    except BaseException:
        library.close()
        raise


def validate_for_entry(value, expected_capability, strict=False, *, registry=None):
    checked = validate_plan(value, strict=strict, registry=registry)
    if expected_capability and checked['capability'] != expected_capability:
        checked['ok'] = False
        checked['errors'].append({'code': 'capability_mismatch', 'path': 'capability',
                                  'message': f'此脚本仅用于 {expected_capability}，请调用对应能力目录的 run.py'})
    return checked


def check_run_capability(library, run_id, expected_capability):
    if expected_capability and library.run(run_id)['capability'] != expected_capability:
        raise ValueError(f'运行不属于 {expected_capability}，请调用对应能力脚本')


def check_config(registry, names):
    sources = {}
    for name in names:
        source = resolve_source_id(registry, name)
        if source is None or not source.implemented:
            raise ValueError(f'来源 {name} 不可用，请用 sources --implemented 查看可用来源')
        sources[source.id] = source
    keys = {key for source in sources.values() for key in source.credential_names}
    env = environment(settings=keys) if keys else {}
    missing, optional = {}, {}
    for name, source in sources.items():
        absent = [key for key in source.credential_names if not env.get(key)]
        if absent:
            target = missing if source.credential_required else optional
            target[name] = absent
    return {'ok': not missing, 'command': 'check-config', 'env_file': str(Path.cwd() / '.env'),
            'missing': missing, 'optional_missing': optional,
            'ready_sources': [name for name in sources if name not in missing],
            'next_action': 'configure_and_stop' if missing else 'proceed',
            'errors': [{'code': 'missing_credentials', 'path': name,
                        'message': f'{name} 缺少 {", ".join(keys)}，请在调用目录 .env 或环境变量配置后重新发起'}
                       for name, keys in missing.items()]}, env


class MissingCredentials(ValueError):
    def __init__(self, result):
        self.result = result
        super().__init__('；'.join(item['message'] for item in result['errors']))


def checked_environment(registry, names):
    result, env = check_config(registry, names)
    if not result['ok']:
        raise MissingCredentials(result)
    return env


def collection_plan(plan, registry, omitted):
    capability_id = plan['capability']
    scope = plan['scope']
    selected = {}
    for name in scope['sources']:
        source = resolve_source_id(registry, name, capability_id)
        selected[source.id if source else name] = source
    if len(omitted) != len(set(omitted)):
        raise UsageError('--omit-source 不能重复省略同一来源')
    for name in omitted:
        if name not in selected:
            raise UsageError(f'--omit-source {name} 须为 plan 已选择的 registry ID 或会议 ID')
        del selected[name]
    if not selected:
        raise UsageError('--omit-source 至少须保留一个来源')
    names = []
    for name, source in selected.items():
        # Web jobs identify endpoints; other providers use adapter IDs.
        names.append(source.adapter if source and capability_id != 'web_tracking' else name)
    execution_scope = {**scope, 'sources': names}
    if capability_id == 'paper_search' and omitted:
        execution_scope['editions'] = [edition for edition in scope['editions']
                                       if next(iter(edition_selection([edition]))) in selected]
    return {**plan, 'scope': execution_scope}


def main(argv=None, *, expected_capability=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    json_mode = '--json' in argv
    cli = parser()
    library, run_id = None, None
    args = None
    try:
        if '--help' in argv or '-h' in argv:
            choices = cli._subparsers._group_actions[0].choices
            selected = next((token for token in argv if token in choices), None)
            emit({'ok': True, 'help': choices[selected].format_help() if selected else cli.format_help()}, json_mode)
            return 0
        args = cli.parse_args(argv)
        if args.command == 'check-config':
            result, _ = check_config(load_registry(), args.sources)
            emit(result, json_mode)
            return 0 if result['ok'] else 2
        if args.command in {'plan-check', 'probe'}:
            path = args.plan.expanduser()
            result = validate_for_entry(load_plan(path), expected_capability, strict=getattr(args, 'strict', False))
            if args.command == 'probe':
                if result['ok']:
                    env = checked_environment(load_registry(), result['plan']['scope']['sources'])
                    result = run_probe(result['plan'], env, max_requests=args.max_requests,
                                       time_budget=args.time_budget, max_hits=args.max_hits)
                    result['plan'] = str(path.resolve())
                else:
                    result['command'] = 'probe'
            emit(result, json_mode)
            return 0 if result['ok'] else 2
        if args.command == 'sources':
            result = public_summary(load_registry())
            if result['ok']:
                result['sources'] = [source for source in result['sources']
                                     if (args.capability is None or source['capability'] == args.capability)
                                     and (args.status is None or source['status'] == args.status)
                                     and (not args.implemented or source['implemented'])]
            emit(result, json_mode)
            return 0 if result['ok'] else 2
        root = (args.state_dir or Path('.research-assistant')).expanduser().resolve()
        if args.command == 'capabilities':
            registry = load_registry()
            errors = validate_registry(registry)
            if errors:
                emit({'ok': False, 'command': args.command, 'errors': errors}, json_mode)
                return 2
            env = environment(settings=SETTINGS | COMPETITION_SETTINGS)
            capabilities = []
            for spec in CAPABILITIES.values():
                item = spec.public(registry)
                status = {}
                for name in item['sources']:
                    source = resolve_source_id(registry, name, spec.id)
                    if source is not None:
                        status[name] = source.status
                item['source_status'] = status
                capabilities.append(item)
            emit({'ok': True, 'command': args.command, 'capabilities': capabilities,
                  'registry': {'version': registry['version'], 'source_count': len(registry['sources']),
                               'implemented_count': sum(s['implemented'] for s in registry['sources'])},
                  'credentials': {
                      'openalex': bool(env.get('OPENALEX_API_KEY')),
                      'semantic_scholar': bool(env.get('S2_API_KEY')),
                      'github': bool(env.get('GITHUB_TOKEN')),
                      'huggingface': bool(env.get('HF_TOKEN')),
                      'kaggle_competitions': bool(env.get('KAGGLE_USERNAME') and env.get('KAGGLE_KEY')),
                  },
                  'conference_years': edition_years(),
                  'conference_dates': {key: [e.start, e.end] for key, e in CATALOGS.items() if e.start},
                  'state_dir': str(root), 'judgment_owner': 'dsh'}, json_mode)
            return 0
        if args.command == 'status' or args.command in RUN_INSPECTION_COMMANDS:
            library = readonly(root, args.run_id)
            check_run_capability(library, args.run_id, expected_capability)
            if args.command == 'status':
                result = snapshot(library, args.run_id, args.command)
            elif args.command == 'export':
                from .views import export_view
                result = export_view(library, args.run_id, view=args.view, out=args.out, max_chars=args.max_chars)
            elif args.command == 'shortlist':
                from .views import shortlist
                result = shortlist(library, args.run_id, ids=args.ids, out=args.out)
            else:
                from .report_lint import lint_report
                result = lint_report(library, args.run_id, args.report)
            emit(result, json_mode)
            return 0 if result['ok'] else 2
        if args.command in {'run', 'collect'}:
            registry = load_registry()
            checked = validate_for_entry(load_plan(args.plan), expected_capability, registry=registry)
            if not checked['ok']:
                emit(checked, json_mode)
                return 2
            plan = checked['plan']
            capability_id = plan['capability']
            provider = PROVIDERS[capability_id]
            execution_plan = collection_plan(plan, registry, args.omit_source)
            env = checked_environment(registry, execution_plan['scope']['sources'])
            window, dims, jobs = provider['build_jobs'](execution_plan)
            library = provider['library'](root)
            run_id = library.start(window, dims, jobs, plan=plan, omitted_sources=args.omit_source)
        else:
            # Opening an existing run must never create a new empty research library.
            if not (root / 'library.sqlite3').is_file():
                raise ValueError('研究库不存在，请先运行 collect --plan')
            probe = readonly(root)
            try:
                check_run_capability(probe, args.run_id, expected_capability)
                current = probe.run(args.run_id)
                capability_id = current['capability']
                if args.command == 'resume' and current['phase'] == 'collecting':
                    names = {job['source'] for job in probe.jobs(args.run_id)
                             if job['status'] in {'pending', 'failed'} or capability_id in {'github_tracking', 'dataset_search'}}
                    env = checked_environment(load_registry(), sorted(names - {'aicrowd'}))
                    if 'aicrowd' in names:  # Older saved jobs only.
                        env.update(environment(settings={'AICROWD_TOKEN'}))
            finally:
                probe.close()
            library = PROVIDERS[capability_id]['library'](root)
            run_id = args.run_id
            check_run_capability(library, run_id, expected_capability)
            library.run(run_id)
        errors = []
        code = 0
        with library.lock(run_id):
            try:
                if args.command == 'screen':
                    rows, parse_errors = load_results(args.results)
                    checked = screen(library, run_id, rows)
                    errors = [*parse_errors, *checked['errors']]
                    if checked['phase'] == 'screen_incomplete' or errors:
                        code = 2
                        if not errors:
                            errors = [{'code': 'screen_incomplete', 'path': 'results', 'message': '本批已保存，尚有候选需要 DSH 判断'}]
                elif (run := library.run(run_id))['phase'] == 'collecting':
                    export(library, run_id)
                    print(f'run_id={run_id}', file=sys.stderr, flush=True)
                    capability_id = run['capability']
                    retrieval = PROVIDERS[capability_id]['sources'](env)
                    if capability_id == 'paper_search' and any(job['source'] == 'hf_daily_papers' for job in library.jobs(run_id)):
                        retrieval.bind_hf_daily_snapshot(library, run_id)
                    def progress(stage, message):
                        if not args.quiet:
                            print(f'[{stage}] {message}', file=sys.stderr, flush=True)
                    collect(library, run_id, retrieval, progress, getattr(args, 'allow_partial', False))
            except KeyboardInterrupt:
                code = 130
                errors = [{'code': 'interrupted', 'path': 'run', 'message': '运行已中断，检查点已保存；用 resume 继续'}]
            except (SourceError, ValueError, OSError, sqlite3.Error) as error:
                code = 2
                errors = [{'code': 'run_error', 'path': 'run', 'message': str(error)}]
            finally:
                export(library, run_id)
            emit(snapshot(library, run_id, args.command, errors=errors, ok=code == 0), json_mode)
            return code
    except MissingCredentials as error:
        emit({**error.result, 'command': args.command}, json_mode)
        return 2
    except (ValueError, OSError, sqlite3.Error) as error:
        emit({'ok': False, 'command': getattr(args, 'command', None),
              'errors': [{'code': 'invalid_argument' if isinstance(error, UsageError) else 'input_error',
                          'path': 'arguments' if isinstance(error, UsageError) else 'input', 'message': str(error)}]}, json_mode)
        return 2
    except KeyboardInterrupt:
        emit({'ok': False, 'errors': [{'code': 'interrupted', 'path': 'input', 'message': '操作已中断'}]}, json_mode)
        return 130
    finally:
        if library is not None:
            library.close()
