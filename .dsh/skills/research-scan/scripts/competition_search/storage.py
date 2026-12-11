"""Checkpoint and freeze competition candidates in the shared run library."""
import json
from collections import defaultdict

from _shared.domain import encode, stable_id
from _shared.storage import Library as SharedLibrary, now

from .domain import deadline_status, term_hits


REQUIRED = ('source_id', 'title', 'url', 'abstract')


def merge_records(first, duplicate):
    """Keep the first populated facts and the provenance of the fullest description."""
    if first is None:
        return duplicate
    merged = {**first, **{key: value for key, value in duplicate.items() if first.get(key) is None}}
    fields = dict(first['field_sources'])
    if len(duplicate.get('abstract') or '') > len(first.get('abstract') or ''):
        merged['abstract'] = duplicate['abstract']
        fields['abstract'] = duplicate['field_sources']['abstract']
    for key in ('title', 'abstract'):
        if not fields[key].get('url'):
            fields[key] = {**fields[key], 'url': merged['url']}
    merged['field_sources'] = fields
    origins = [*first['origins'], *duplicate['origins']]
    merged['origins'] = list({encode(origin): origin for origin in origins}.values())
    return merged


def partial(jobs):
    return any(job['status'] in {'failed', 'truncated'} or job.get('capped', False) for job in jobs)


def source_counts(jobs):
    return {job['source']: {'fetched': job.get('records_fetched', 0), 'kept': 0,
                            'capped': job.get('capped', False)} for job in jobs}


class Library(SharedLibrary):
    def page(self, run_id, job, page):
        with self.transaction():
            if self.run(run_id)['phase'] != 'collecting':
                return
            saved_job = self.db.execute('SELECT payload FROM jobs WHERE run_id=? AND id=?',
                                        (run_id, job['id'])).fetchone()
            checkpoint = json.loads(saved_job[0])
            if checkpoint['pages'] != job['pages'] or checkpoint['cursor'] != job['cursor']:
                return
            for node in page.records:
                self._store(run_id, job['id'], node)
            fetched = page.raw_count if page.raw_count is not None else len(page.records)
            status = 'pending' if page.next_cursor is not None else 'truncated' if page.issue else 'done'
            self._save_job(run_id, {
                **checkpoint, 'cursor': page.next_cursor, 'pages': checkpoint['pages'] + 1,
                'status': status, 'issue': page.issue, 'capped': checkpoint.get('capped', False) or page.capped,
                'records_fetched': checkpoint.get('records_fetched', 0) + fetched,
                'records_normalized': checkpoint.get('records_normalized', 0) + len(page.records),
                'upstream_total': page.upstream_total if page.upstream_total is not None else checkpoint.get('upstream_total'),
                'notes': list(dict.fromkeys([*checkpoint.get('notes', []), *page.notes])),
            })

    def _store(self, run_id, job_id, node):
        key = self.record_key(node)
        old = self.db.execute('SELECT payload FROM records WHERE run_id=? AND job_id=? AND record_key=?',
                              (run_id, job_id, key)).fetchone()
        merged = merge_records(json.loads(old[0]) if old else None, node)
        self.db.execute('INSERT INTO records VALUES (?, ?, ?, ?) ON CONFLICT(run_id,job_id,record_key) '
                        'DO UPDATE SET payload=excluded.payload', (run_id, job_id, key, encode(merged)))

    @staticmethod
    def record_key(node):
        if node.get('source_id'):
            return encode([node.get('source'), node['source_id']])
        return 'missing:' + stable_id(encode(node))

    def _merged(self, run_id):
        nodes = {}
        for row in self.db.execute('SELECT record_key, payload FROM records WHERE run_id=? ORDER BY rowid', (run_id,)):
            key, payload = row
            nodes[key] = merge_records(nodes.get(key), json.loads(payload))
        return list(nodes.values())

    def freeze(self, run_id):
        with self.transaction():
            run = self.run(run_id)
            if run.pop('phase') != 'collecting':
                return
            jobs = self.jobs(run_id)
            by_source = {job['source']: job for job in jobs}
            stats = source_counts(jobs)
            nodes = self._merged(run_id)
            grouped, review = defaultdict(list), []
            ended_filtered = deadline_unknown = 0
            for node in nodes:
                if node.get('material_type') != 'competition':
                    continue
                job = by_source[node['source']]
                scope = job['scope']
                deadline, today = node.get('deadline'), job['today']
                if deadline:
                    if not scope['include_ended'] and deadline < today:
                        ended_filtered += 1
                        continue
                    if scope.get('from') and not scope['from'] <= deadline <= scope['to']:
                        continue
                else:
                    deadline_unknown += 1
                node['status'] = deadline_status(deadline, today)
                node['term_hits'] = term_hits(job['terms'], node.get('title'), node.get('abstract'))
                missing = [key for key in REQUIRED if not node.get(key)]
                if missing:
                    review.append({**node, 'reason': 'missing_required_fields', 'missing_fields': missing})
                    continue
                if not deadline:
                    review.append({**node, 'reason': 'deadline_unknown'})
                grouped[node['source']].append(node)

            candidates = []
            for source, job in by_source.items():
                ranked = sorted(grouped[source], key=lambda node: (
                    -node['term_hits'], node['deadline'] is None, node['deadline'] or '', node['source_id']))
                selected = ranked[:job['scope']['max_results_per_source']]
                stats[source]['kept'] = len(selected)
                if len(selected) < len(ranked):
                    stats[source]['capped'] = True
                    note = f'{source} 保留排序后的 {len(selected)}/{len(ranked)} 条赛题'
                    job.update(capped=True, notes=list(dict.fromkeys([*job['notes'], note])))
                    self._save_job(run_id, job)
                candidates.extend(selected)
            self.db.executemany('INSERT INTO candidates VALUES (?, ?, ?)',
                                [(run_id, node['paper_id'], encode(node)) for node in candidates])
            run.update(review=review, per_source=stats, ended_filtered=ended_filtered, deadline_unknown=deadline_unknown,
                       records_fetched=sum(stat['fetched'] for stat in stats.values()), new_candidates=len(candidates),
                       merged_records=sum(job.get('records_normalized', 0) for job in jobs) - len(nodes),
                       frozen_at=now(), collection_partial=partial(jobs))
            self.db.execute("UPDATE runs SET payload=?, phase='collected' WHERE id=?", (encode(run), run_id))

    def manifest(self, run_id):
        manifest = super().manifest(run_id)
        jobs = manifest['jobs']
        manifest.setdefault('per_source', source_counts(jobs))
        manifest.setdefault('collection_partial', partial(jobs))
        return manifest
