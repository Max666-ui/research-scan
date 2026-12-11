"""Run-local repository deduplication, audit records and evidence-ready candidates."""
from __future__ import annotations

import json
from datetime import datetime

from _shared.domain import encode, stable_id, web_url
from _shared.storage import Library as SharedLibrary, now


class Library(SharedLibrary):
    def start(self, window, dimensions, queries, *, plan, omitted_sources=()):
        run_id = super().start(window, dimensions, queries, plan=plan, omitted_sources=omitted_sources)
        run = self.run(run_id)
        run['resolved_scope'] = queries[0]['scope']
        self.db.execute('UPDATE runs SET payload=? WHERE id=?', (encode(run), run_id))
        return run_id

    @staticmethod
    def merge(previous, current):
        if previous is None:
            return current
        primary, secondary = (current, previous) if current.get('snapshot_at', '') >= previous.get('snapshot_at', '') else (previous, current)
        merged = {**secondary, **primary}
        merged['field_sources'] = {**secondary.get('field_sources', {}), **primary.get('field_sources', {})}
        for key in ('abstract', 'content_excerpt', 'latest_release'):
            owner = primary if primary.get(key) else secondary
            if owner.get(key):
                merged[key] = owner[key]
                if key in owner.get('field_sources', {}):
                    merged['field_sources'][key] = owner['field_sources'][key]
                if key == 'content_excerpt':
                    merged['readme_available'] = True
                    merged['readme_truncated'] = owner['readme_truncated']
        merged['origins'] = list({encode(o): o for o in [*previous['origins'], *current['origins']]}.values())
        merged['topics'] = list(dict.fromkeys([*previous.get('topics', []), *current.get('topics', [])]))
        return merged

    def page(self, run_id, job, page):
        with self.transaction():
            for repo in page.records:
                node = repo.node()
                key = str(node['repo_id']) if node.get('repo_id') is not None else 'missing:' + stable_id(encode(node))
                old = self.db.execute('SELECT payload FROM records WHERE run_id=? AND job_id=? AND record_key=?',
                                      (run_id, job['id'], key)).fetchone()
                node = self.merge(json.loads(old[0]) if old else None, node)
                self.db.execute('INSERT OR REPLACE INTO records VALUES (?, ?, ?, ?)',
                                (run_id, job['id'], key, encode(node)))
            incomplete = job.get('incomplete_results', False) or page.incomplete_results
            issue = page.issue or ('incomplete_results: GitHub 搜索索引未完成，结果仅部分覆盖' if incomplete else None)
            status = 'pending' if page.next_cursor is not None else 'truncated' if issue else 'done'
            stats = {key: job.get('enrichment', {}).get(key, 0) + page.enrichment.get(key, 0)
                     for key in ('success', 'failed', 'skipped')}
            self._save_job(run_id, {**job, 'cursor': page.next_cursor, 'status': status,
                'pages': job['pages'] + 1, 'upstream_total': page.upstream_total,
                'records_fetched': job.get('records_fetched', 0) + len(page.records),
                'issue': issue, 'notes': list(dict.fromkeys([*job.get('notes', []), *page.notes])),
                'incomplete_results': incomplete, 'capped': job.get('capped', False) or page.capped,
                'enrichment': stats})

    @staticmethod
    def review_reason(node):
        missing = [key for key in ('repo_id', 'full_name', 'url', 'stars', 'created_at', 'pushed_at')
                   if node.get(key) is None or node.get(key) == '']
        if missing:
            return '仓库必填字段缺失：' + ', '.join(missing)
        if type(node['repo_id']) is not int or node['repo_id'] <= 0 or type(node['stars']) is not int or node['stars'] < 0:
            return '仓库 repo_id/stars 无效'
        if not web_url(node['url']):
            return '仓库 URL 无效'
        for key in ('created_at', 'pushed_at'):
            try:
                stamp = datetime.fromisoformat(node[key].replace('Z', '+00:00'))
                if stamp.tzinfo is None:
                    raise ValueError
            except (TypeError, ValueError):
                return f'仓库 {key} 日期无法核实'
        if not node.get('abstract') and not node.get('content_excerpt'):
            return '无 description 且未获取 README，无法做语义判断'
        return None

    def freeze(self, run_id):
        with self.transaction():
            run = self.run(run_id)
            if run['phase'] != 'collecting':
                return
            nodes, review = {}, []
            for row in self.db.execute('SELECT payload FROM records WHERE run_id=? ORDER BY rowid', (run_id,)):
                node = json.loads(row[0])
                key = node.get('repo_id')
                if key is None:
                    review.append({**node, 'reason': self.review_reason(node)})
                    continue
                nodes[key] = self.merge(nodes.get(key), node)
            candidates = []
            names = {}
            for node in nodes.values():
                reason = self.review_reason(node)
                if reason:
                    review.append({**node, 'reason': reason})
                    continue
                names.setdefault(node['full_name'], []).append(node)
            for name, group in names.items():
                for node in group:
                    node['paper_id'] = 'github:' + name
                    if len(group) > 1:
                        node['paper_id'] += ':repo_id:' + str(node['repo_id'])
                        review.append({'repo_id': node['repo_id'], 'full_name': name, 'url': node['url'],
                                       'reason': '同一 full_name 对应不同 repo_id，保留全部候选供 DSH 复核'})
                    candidates.append(node)
            self.db.executemany('INSERT INTO candidates VALUES (?, ?, ?)',
                                [(run_id, node['paper_id'], encode(node)) for node in candidates])
            jobs = self.jobs(run_id)
            stats = {key: sum(j.get('enrichment', {}).get(key, 0) for j in jobs) for key in ('success', 'failed', 'skipped')}
            raw_hits = sum(j.get('records_fetched', 0) for j in jobs)
            run.update(frozen_at=now(), records_fetched=raw_hits, new_candidates=len(candidates),
                       merged_records=raw_hits - len(nodes) - sum(r.get('repo_id') is None for r in review),
                       review=review, enrichment=stats,
                       incomplete_results=any(j.get('incomplete_results') for j in jobs),
                       collection_partial=any(j['status'] in ('failed', 'truncated') or j.get('capped') for j in jobs))
            self.db.execute("UPDATE runs SET payload=?,phase='collected' WHERE id=?", (encode(run), run_id))

    def manifest(self, run_id):
        result = super().manifest(run_id)
        jobs = self.jobs(run_id)
        result['collection_partial'] = any(j['status'] in ('failed', 'truncated') or j.get('capped') or j.get('incomplete_results') for j in jobs)
        result['incomplete_results'] = any(j.get('incomplete_results', False) for j in jobs)
        result['enrichment'] = {key: sum(j.get('enrichment', {}).get(key, 0) for j in jobs)
                                for key in ('success', 'failed', 'skipped')}
        return result
