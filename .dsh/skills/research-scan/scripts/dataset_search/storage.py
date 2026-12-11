"""Run-local source identities, enrichment checkpoints, filters and frozen evidence."""
from __future__ import annotations

import json
from collections import defaultdict
from datetime import date, datetime
from zoneinfo import ZoneInfo

from _shared.domain import encode, stable_id
from _shared.storage import Library as SharedLibrary, now
from .domain import merge_nodes, normalize_license, normalize_language


def updated_day(node, zone):
    raw = node.get('updated_at')
    if not isinstance(raw, str):
        return None
    try:
        if len(raw) == 10:
            return date.fromisoformat(raw).isoformat()
        stamp = datetime.fromisoformat(raw.replace('Z', '+00:00'))
        return stamp.astimezone(ZoneInfo(zone)).date().isoformat() if stamp.tzinfo else None
    except ValueError:
        return None


def updated_instant(node, zone):
    raw = node.get('updated_at')
    if not isinstance(raw, str):
        return float('-inf')
    try:
        stamp = datetime.fromisoformat(raw.replace('Z', '+00:00'))
        if len(raw) == 10:
            stamp = stamp.replace(tzinfo=ZoneInfo(zone))
        return stamp.timestamp() if stamp.tzinfo else float('-inf')
    except (ValueError, OverflowError, OSError):
        return float('-inf')


def ranked(nodes, scope):
    if nodes and nodes[0]['source'] == 'openml':
        parents = {n['source_id']: i for i, n in enumerate(nodes) if n['material_type'] == 'dataset'}
        positions = {id(n): i for i, n in enumerate(nodes)}
        nodes = sorted(nodes, key=lambda n: (parents.get(n.get('dataset_id', n['source_id']), positions[id(n)]), n['material_type'] == 'benchmark'))
    if scope.get('sort') == 'popular':
        return sorted(nodes, key=lambda n: (n.get('downloads') or 0, n.get('likes') or 0) if n['source'] == 'huggingface' else
                      (n.get('votes') or 0, n.get('downloads') or 0) if n['source'] == 'kaggle' else (0, 0), reverse=True)
    if scope.get('sort') == 'updated':
        return sorted(nodes, key=lambda n: updated_instant(n, scope['timezone']), reverse=True)
    return nodes


class Library(SharedLibrary):
    def merged(self, run_id):
        nodes = {}
        for row in self.db.execute('SELECT payload FROM records WHERE run_id=? ORDER BY rowid', (run_id,)):
            node = json.loads(row[0])
            key = node.get('paper_id') or 'missing:' + stable_id(encode(node))
            nodes[key] = merge_nodes(nodes.get(key), node)
        return list(nodes.values())

    def _store(self, run_id, job_id, node):
        key = node.get('paper_id') or 'missing:' + stable_id(encode(node))
        old = self.db.execute('SELECT payload FROM records WHERE run_id=? AND job_id=? AND record_key=?', (run_id, job_id, key)).fetchone()
        node = merge_nodes(json.loads(old[0]) if old else None, node)
        self.db.execute('INSERT INTO records VALUES (?, ?, ?, ?) ON CONFLICT(run_id,job_id,record_key) DO UPDATE SET payload=excluded.payload',
                        (run_id, job_id, key, encode(node)))

    def page(self, run_id, job, page):
        with self.transaction():
            for record in page.records:
                self._store(run_id, job['id'], record.node())
            status = 'pending' if page.next_cursor is not None else 'truncated' if page.issue else 'done'
            self._save_job(run_id, {**job, 'cursor': page.next_cursor, 'pages': job['pages'] + 1,
                'status': status, 'issue': page.issue, 'capped': job.get('capped', False) or page.capped,
                'records_fetched': job.get('records_fetched', 0) + len(page.records),
                'upstream_total': page.upstream_total,
                'notes': list(dict.fromkeys([*job.get('notes', []), *page.notes]))})

    def fail_job(self, run_id, job, problem):
        self._save_job(run_id, {**job, 'status': 'failed', 'issue': problem,
                               'notes': list(dict.fromkeys([*job.get('notes', []), problem]))})

    def note(self, run_id, source, notes, *, partial=False, capped=False):
        job = next(job for job in self.jobs(run_id) if job['source'] == source)
        self._save_job(run_id, {**job, 'notes': list(dict.fromkeys([*job.get('notes', []), *notes])),
                               'enrichment_partial': job.get('enrichment_partial', False) or partial,
                               'capped': job.get('capped', False) or capped})

    def enrich(self, run_id, sources, progress, *, within_time):
        scope = self.jobs(run_id)[0]['scope']
        grouped = defaultdict(list)
        for node in self.merged(run_id):
            if node.get('source_id') and node['material_type'] == 'dataset':
                grouped[node['source']].append(node)
        selections = self.run(run_id).get('enrichment_selection', {})
        exhausted = False
        for source, nodes in grouped.items():
            limit = min(scope['max_results_per_source'], 30) if source == 'openml' else scope['enrich_top_per_source']
            if source not in selections:
                selections[source] = [n['paper_id'] for n in ranked(nodes, scope)[:limit]]
                run = self.run(run_id)
                run['enrichment_selection'] = selections
                self.db.execute('UPDATE runs SET payload=? WHERE id=?', (encode(run), run_id))
            indexed = {n['paper_id']: n for n in nodes}
            selected = [indexed[key] for key in selections[source] if key in indexed]
            if source == 'openml' and len(nodes) > limit:
                self.note(run_id, source, [f'OpenML 必需详情最多 {limit} 个，剩余缺描述的记录进入 review'], capped=True)
            for node in selected:
                if node.get('_enrichment_done'):
                    continue
                if not within_time():
                    self.note(run_id, source, ['富化时间预算用尽：time_budget_s'], partial=True)
                    exhausted = True
                    break
                progress('富化', f"{source} · {node['source_id']}")
                result = sources.detail(node, scope)
                enriched = {**result['node'], '_enrichment_done': True, '_enrichment_stats': result['stats']}
                with self.transaction():
                    for origin in node['origins']:
                        self._store(run_id, origin['query_id'], enriched)
                    for task in result['tasks']:
                        self._store(run_id, node['origins'][0]['query_id'], task)
                    self.note(run_id, source, result['notes'], partial=result['partial'])
        return exhausted

    def freeze(self, run_id):
        with self.transaction():
            run = self.run(run_id)
            if run['phase'] != 'collecting':
                return
            scope = self.jobs(run_id)[0]['scope']
            all_nodes = self.merged(run_id)
            grouped, review = defaultdict(list), []
            counts = {'license_unknown': 0, 'license_filtered': 0, 'date_filtered': 0, 'metadata_filtered': 0, 'material_filtered': 0}
            allowed = {normalize_license(value) for value in scope.get('licenses', [])} - {None}
            for node in all_nodes:
                if node.get('_access_blocked'):
                    continue
                reason = None
                if node['source'] == 'openml' and node.get('_detail_status') == 'failed':
                    reason = 'OpenML 必需详情失败，不能作为已核实候选'
                elif not all(node.get(k) for k in ('source_id', 'paper_id', 'title', 'url')):
                    reason = '缺有效 source_id/title/url'
                elif not node.get('abstract') and not node.get('content_excerpt'):
                    reason = '缺 description/README（OpenML 列表需成功获取详情）'
                if reason:
                    review.append({**{k: v for k, v in node.items() if not k.startswith('_')}, 'reason': reason})
                    continue
                if node.get('private') or node.get('disabled'):
                    continue
                if (node['material_type'] == 'benchmark' and 'benchmark' not in run['materials'] or
                    run['materials'] == ['benchmark'] and not node.get('benchmark') or
                    not scope['include_benchmarks'] and node.get('benchmark')):
                    counts['material_filtered'] += 1
                    continue
                if not node.get('license_known'):
                    counts['license_unknown'] += 1
                if scope.get('licenses') and node.get('license') not in allowed:
                    counts['license_filtered'] += 1
                    continue
                day = updated_day(node, scope['timezone'])
                if scope.get('from'):
                    if day and not scope['from'] <= day <= scope['to']:
                        counts['date_filtered'] += 1
                        continue
                    if not day:
                        node['date_unknown'] = True
                        review.append({'paper_id': node['paper_id'], 'url': node['url'], 'reason': '最后更新时间无法核实；无法执行日期硬过滤，未使用创建时间替代'})
                excluded = False
                for key in ('languages', 'modalities', 'tasks'):
                    wanted = scope.get(key, [])
                    if not wanted:
                        continue
                    actual = node.get(key, [])
                    if key == 'tasks':
                        actual = [*actual, *node.get('task_ids', [])]
                        if node.get('task_type'):
                            actual.append(node['task_type'])
                        if node.get('task_type_id') is not None:
                            actual.append(str(node['task_type_id']))
                    if actual and not {normalize_language(str(v)) if key == 'languages' else str(v).casefold() for v in actual}.intersection(normalize_language(v) if key == 'languages' else v.casefold() for v in wanted):
                        excluded = True
                        break
                    if not actual:
                        if key == 'tasks' and node.get('task_metadata_available'):
                            excluded = True
                            break
                        self.note(run_id, node['source'], [f"{node['source_id']} 缺少结构化 {key}，未执行该字段硬过滤，未伪造元数据"])
                if excluded:
                    counts['metadata_filtered'] += 1
                    continue
                grouped[node['source']].append(node)
            candidates = []
            for source, nodes in grouped.items():
                selected = ranked(nodes, scope)[:scope['max_results_per_source']]
                if len(nodes) > len(selected):
                    self.note(run_id, source, [f"{source} 归并过滤后 {len(nodes)} 条，仅保留已确认的 Top {len(selected)}"], capped=True)
                candidates.extend({k: v for k, v in node.items() if not k.startswith('_')} for node in selected)
            aliases = defaultdict(list)
            for node in candidates:
                if node['material_type'] != 'dataset':
                    continue
                for kind in ('doi', 'url'):
                    if node.get(kind):
                        aliases[kind + ':' + node[kind]].append(node)
            for group in aliases.values():
                if len({n['source'] for n in group}) > 1:
                    for node in group:
                        node['aliases'] = list(dict.fromkeys([*node.get('aliases', []), *[n['paper_id'] for n in group if n is not node]]))
            self.db.executemany('INSERT INTO candidates VALUES (?, ?, ?)', [(run_id, n['paper_id'], encode(n)) for n in candidates])
            jobs = self.jobs(run_id)
            stats = {source: {'fetched': sum(j.get('records_fetched', 0) for j in jobs if j['source'] == source),
                             'kept': sum(n['source'] == source for n in candidates),
                             'enriched': sum(n['source'] == source and n.get('_detail_status') == 'ok' and n['material_type'] == 'dataset' for n in all_nodes),
                             'failed': sum(j['status'] == 'failed' for j in jobs if j['source'] == source) +
                                       sum(n.get('_enrichment_stats', {}).get('failed', 0) for n in all_nodes if n['source'] == source)}
                     for source in scope['sources']}
            fetched = sum(j.get('records_fetched', 0) for j in jobs)
            run.update(**counts, review=review, per_source=stats, records_fetched=fetched,
                       new_candidates=len(candidates), merged_records=fetched - sum(n['material_type'] == 'dataset' for n in all_nodes),
                       benchmark=sum(n['benchmark'] for n in candidates), frozen_at=now(),
                       collection_partial=any(j['status'] in ('failed', 'truncated') or j.get('capped') or j.get('enrichment_partial') for j in jobs),
                       enrichment=self.enrichment_stats(all_nodes, scope['sources']))
            self.db.execute("UPDATE runs SET payload=?,phase='collected' WHERE id=?", (encode(run), run_id))

    @staticmethod
    def enrichment_stats(nodes, sources):
        return {source: {key: sum(n.get('_enrichment_stats', {}).get(key, 0) for n in nodes if n['source'] == source and n['material_type'] == 'dataset')
                         for key in ('success', 'failed', 'skipped', 'readmes')} for source in sources}

    def manifest(self, run_id):
        result = super().manifest(run_id)
        jobs = self.jobs(run_id)
        result['collection_partial'] = any(j['status'] in ('failed', 'truncated') or j.get('capped') or j.get('enrichment_partial') for j in jobs)
        result['enrichment'] = self.enrichment_stats(self.merged(run_id), dict.fromkeys(j['source'] for j in jobs))
        return result
