from __future__ import annotations

import json
import os
import time
from collections import deque
from pathlib import Path
from tempfile import NamedTemporaryFile

from _shared.domain import encode
from _shared.http import SourceError
from _shared.plan import BUDGET_DEFAULTS
from _shared.screening import check_results


BUDGET_ISSUES = {
    'max_pages_per_query': '页数预算用尽：max_pages_per_query',
    'max_requests': '总页数预算用尽：max_requests',
    'time_budget_s': '时间预算用尽：time_budget_s',
}


def quiet(stage, message):
    pass


def collect(library, run_id, sources, progress=quiet, allow_partial=False):
    run = library.run(run_id)
    if run['phase'] != 'collecting':
        return
    limits = {**BUDGET_DEFAULTS, **run.get('plan', {}).get('scope', {}).get('budget', {})}
    saved_budget = run.get('budget', {})
    limits = {key: saved_budget.get(key, limit) for key, limit in limits.items()}
    previous_elapsed = saved_budget.get('elapsed_s', 0)
    started = time.monotonic()

    def elapsed():
        return previous_elapsed + (time.monotonic() - started)

    def within_time():
        return elapsed() < limits['time_budget_s']

    statuses = library.jobs(run_id)
    pages_done = sum(job['pages'] for job in statuses)
    jobs = deque(job for job in statuses if job['status'] in {'pending', 'failed'})
    reason = None
    try:
        while jobs:
            job = jobs.popleft()
            if job['pages'] >= limits['max_pages_per_query']:
                reason = 'max_pages_per_query'
                library.fail_job(run_id, job, BUDGET_ISSUES[reason])
                progress('检索', f"{job['source']} · {job['name']} · {BUDGET_ISSUES[reason]}")
                continue
            total_reached = pages_done >= limits['max_requests']
            if total_reached or not within_time():
                reason = 'max_requests' if total_reached else 'time_budget_s'
                for pending in (job, *jobs):
                    library.fail_job(run_id, pending, BUDGET_ISSUES[reason])
                break
            progress('检索', f"{job['source']} · {job['name']} · {job['window']['start']} 至 {job['window']['end']} · 第 {job['pages'] + 1} 页")
            try:
                page = sources.fetch(job)
                if page.next_cursor is not None and page.next_cursor == job['cursor']:
                    raise SourceError('来源返回了重复的分页游标', stale_cursor=True)
                library.page(run_id, job, page)
            except SourceError as error:
                if error.stale_cursor and job['cursor'] is not None and not job.get('cursor_restarted'):
                    library.reset_cursor(run_id, job)
                    jobs.appendleft({**job, 'cursor': None, 'status': 'pending', 'cursor_restarted': True, 'issue': None})
                    continue
                library.fail_job(run_id, job, str(error))
                progress('检索', f"{job['source']} · {job['name']} · {error}")
                continue
            updated = library.jobs(run_id)
            done = sum(item['status'] == 'done' for item in updated)
            pages_done = sum(item['pages'] for item in updated)
            records = library.db.execute('SELECT COUNT(*) FROM records WHERE run_id=?', (run_id,)).fetchone()[0]
            progress('检索', f'完成 {done}/{len(updated)} 个查询 · 已保存 {pages_done} 页、{records} 条记录')
            if page.split:
                known = {item['id'] for item in jobs}
                for item in updated:
                    if item['status'] == 'pending' and item['id'] not in known:
                        jobs.append(item)
            elif page.next_cursor is not None:
                jobs.appendleft(next(item for item in updated if item['id'] == job['id']))
        issues = [item for item in library.jobs(run_id) if item['status'] in {'failed', 'truncated'}]
        if pages_done == 0 and issues:
            if reason is None and not within_time():
                reason = 'time_budget_s'
            if reason:
                raise SourceError(f'{BUDGET_ISSUES[reason]}，没有已保存分页。确认预算后新建 run')
            raise SourceError('检索失败且没有已保存分页；可用 resume 重试，或确认后调整来源')
        enrich = getattr(library, 'enrich', None)
        if enrich is not None and reason not in {'max_requests', 'time_budget_s'}:
            if enrich(run_id, sources, progress, within_time=within_time):
                reason = 'time_budget_s'
    finally:
        # Read persisted pages again in case interruption followed a saved checkpoint.
        pages_done = sum(job['pages'] for job in library.jobs(run_id))
        library.record_budget(run_id, {**limits, 'requests': pages_done, 'pages': pages_done,
                                       'elapsed_s': elapsed(), 'exhausted': reason is not None, 'reason': reason})
    library.freeze(run_id)
    summary = library.manifest(run_id)
    if summary.get("collection_partial"):
        progress("候选", f"已有分页已冻结，缺口: {len(issues)}")
    progress("候选", f"候选 {summary['new_candidates']} · "
                     f"合并记录 {summary['merged_records']} · 待核验 {len(summary['review'])}")


def screen(library, run_id, rows):
    run = library.run(run_id)
    if run['phase'] == 'collecting':
        raise ValueError('候选尚未冻结，请先 resume 完成采集')
    checked = check_results(rows, library.candidates(run_id), run['dimensions'], capability_id=run.get('capability'))
    done = {row['paper_id']: {key: value for key, value in row.items() if key not in {'paper_id', 'status'}}
            for row in library.screen_rows(run_id) if row['status'] == 'done'}
    for paper_id, payload in list(checked['accepted'].items()):
        if paper_id in done and payload != done[paper_id]:
            checked['accepted'].pop(paper_id)
            checked['errors'].append({'code': 'result_conflict', 'path': 'results',
                                      'message': f'{paper_id} 已有冻结判断，本次不同判断未写入；如需调整请新建 run'})
    library.save_screen(run_id, checked['accepted'], checked['failed'])
    phase = library.finish_screen(run_id)
    return {'phase': phase, 'errors': checked['errors']}


def atomic(path, contents):
    with NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as handle:
        temporary = Path(handle.name)
        try:
            handle.write(contents)
            handle.close()
            os.replace(temporary, path)
        finally:
            temporary.unlink(missing_ok=True)


def json_document(value):
    return json.dumps(value, ensure_ascii=False, indent=2) + "\n"


def export(library, run_id):
    import yaml

    target = library.output_path(run_id)
    target.mkdir(parents=True, exist_ok=True)
    manifest = library.manifest(run_id)
    atomic(target / 'plan.yaml', yaml.safe_dump(manifest['plan'], allow_unicode=True, sort_keys=False))
    atomic(target / 'queries.json', json_document({'window': manifest['window'], 'queries': library.jobs(run_id)}))
    atomic(target / 'manifest.json', json_document({key: value for key, value in manifest.items() if key != 'review'}))
    if manifest['phase'] != 'collecting':
        for filename, rows in (('candidates.jsonl', library.candidates(run_id)),
                               ('screening.jsonl', library.screen_rows(run_id)),
                               ('review.jsonl', manifest.get('review', []))):
            atomic(target / filename, ''.join(encode(row) + '\n' for row in rows))
    return target
