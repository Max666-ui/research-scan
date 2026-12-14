"""Paper-specific ingestion, evidence merge, and Daily Papers checkpoints."""
from __future__ import annotations

import json
from pathlib import Path

from _shared.storage import Library as SharedLibrary, now
from .domain import SearchProfile, Window, encode, new_job, stable_id, venue_label


class Library(SharedLibrary):
    def __init__(self, root: Path):
        super().__init__(root)
        self.db.execute(
            'CREATE TABLE IF NOT EXISTS hf_daily_snapshots('
            'run_id TEXT PRIMARY KEY REFERENCES runs(id), payload TEXT NOT NULL)'
        )

    def page(self, run_id, job, page):
        with self.transaction():
            if page.split:
                windows = Window(**job['window']).split()
                if not windows:
                    raise ValueError('单日查询无法继续拆分')
                self._save_job(run_id, {**job, 'status': 'split', 'upstream_total': page.upstream_total, 'notes': page.notes})
                children = [new_job(job['source'], job['name'], job['groups'], window,
                                    SearchProfile(**job.get('profile', {}))) for window in windows]
                self.db.executemany('INSERT OR IGNORE INTO jobs VALUES (?, ?, ?)',
                                    [(run_id, child['id'], encode(child)) for child in children])
                return
            for paper in page.records:
                node = paper.node()
                key = paper.arxiv_id if paper.source == 'arxiv' and paper.arxiv_id else paper.source_id or stable_id(encode(node))
                self.db.execute('INSERT OR REPLACE INTO records VALUES (?, ?, ?, ?)', (run_id, job['id'], key, encode(node)))
            status = 'pending' if page.next_cursor is not None else 'truncated' if page.issue else 'done'
            self._save_job(run_id, {**job, 'cursor': page.next_cursor, 'status': status, 'pages': job['pages'] + 1,
                                   'issue': page.issue, 'notes': list(dict.fromkeys([*job.get('notes', []), *page.notes])),
                                   'excluded_domain': job.get('excluded_domain', 0) + page.excluded_domain,
                                   'upstream_total': page.upstream_total})

    def hf_daily_snapshot(self, run_id):
        row = self.db.execute('SELECT payload FROM hf_daily_snapshots WHERE run_id=?', (run_id,)).fetchone()
        return json.loads(row['payload']) if row else None

    def save_hf_daily_snapshot(self, run_id, snapshot):
        with self.transaction():
            self.db.execute('INSERT INTO hf_daily_snapshots VALUES (?, ?)', (run_id, encode(snapshot)))

    @staticmethod
    def _merge(previous, current):
        if not previous:
            return current
        def rank(item):
            return (item['kind'] != 'preprint', bool(item.get('official_venue')),
                    item.get('date_basis', '').startswith('crossref:'))
        primary, secondary = (current, previous) if rank(current) > rank(previous) else (previous, current)
        merged = {**secondary, **primary, 'paper_id': previous['paper_id']}
        for key in ('doi', 'arxiv_id', 'abstract', 'venue', 'official_venue', 'official_url', 'venueid', 'pdf_url'):
            merged[key] = primary.get(key) or secondary.get(key)
        merged['upvotes'] = primary.get('upvotes')
        if merged['upvotes'] is None:
            merged['upvotes'] = secondary.get('upvotes')
        merged['field_sources'] = {
            field: (primary if primary.get(field) else secondary)['field_sources'][field]
            for field in ('title', 'abstract') if primary.get(field) or secondary.get(field)}
        unique = {encode(origin): origin for origin in [*previous['origins'], *current['origins']]}
        merged['origins'] = list(unique.values())
        return merged

    def freeze(self, run_id):
        with self.transaction():
            run = self.run(run_id)
            if run['phase'] != 'collecting':
                return
            window = Window(**run['window'])
            aliases, nodes, review = {}, {}, []
            hits = outside = 0
            editions = {j['id']: j for j in self.jobs(run_id) if j.get('by_year')}
            for row in self.db.execute('SELECT job_id,payload FROM records WHERE run_id=? ORDER BY rowid', (run_id,)):
                hits += 1
                node = json.loads(row['payload'])
                state = window.contains(node['date'])
                if node.get('date_basis') == 'conference:edition_year':
                    job = editions.get(row['job_id'], {})
                    state = job.get('edition') == node['venue'] and node.get('edition_year') is not None
                    if state and job.get('date_uncertain'):
                        state = None
                if node.get('date_basis') == 'conference:main_conference_period' and node.get('conference_end'):
                    state = node['date'] <= window.end and node['conference_end'] >= window.start
                reason = None
                if state is False:
                    outside += 1
                    continue
                if state is None or not all(node.get(key) for key in ('title', 'authors', 'url', 'source_id')):
                    reason = node.get('date_note') or ('无法确认入窗日期' if state is None else '论文书目信息不完整')
                identifiers = [f'{key}:{node[key]}' for key in ('doi', 'arxiv_id') if node.get(key)]
                identifiers.append(f"{node['source']}:{node['source_id']}")
                matches = {aliases[key] for key in identifiers if key in aliases}
                if len(matches) > 1:
                    reason = '标识符指向多条本次记录，留给 DSH 复核'
                previous = nodes[next(iter(matches))] if len(matches) == 1 else None
                if previous and any(previous.get(key) and node.get(key) and previous[key] != node[key]
                                    for key in ('doi', 'arxiv_id')):
                    reason = '共有标识符，但 DOI 或 arXiv ID 不一致'
                if reason:
                    review.append({'title': node['title'], 'source': node['source'], 'url': node['url'],
                                   'query_id': row['job_id'], 'reason': reason})
                    continue
                paper_id = previous['paper_id'] if previous else stable_id(identifiers[0])
                node['paper_id'] = paper_id
                node['material_type'] = 'paper'
                node['field_sources'] = {field: {'source': node['source'], 'url': node['url']}
                                         for field in ('title', 'abstract') if node.get(field)}
                node['origins'] = [{**{key: node.get(key) for key in ('source', 'source_id', 'url', 'date', 'date_basis',
                                     'doi', 'arxiv_id', 'official_venue', 'official_url', 'conference_end', 'date_source_url')},
                                    **{key: node[key] for key in ('upvotes', 'venueid', 'pdf_url') if node.get(key) is not None},
                                    'query_id': row['job_id']}]
                nodes[paper_id] = self._merge(previous, node)
                for alias in identifiers:
                    aliases[alias] = paper_id
            self.db.executemany('INSERT INTO candidates VALUES (?, ?, ?)',
                                [(run_id, key, encode(node)) for key, node in nodes.items()])
            run.update({'frozen_at': now(), 'records_fetched': hits, 'outside_window': outside,
                        'new_candidates': len(nodes), 'merged_records': hits - outside - len(review) - len(nodes),
                        'review': review, 'collection_partial': any(j['status'] in {'failed', 'truncated'} or j.get('capped')
                                                                    for j in self.jobs(run_id)),
                        'unverified_venues': sum(bool(venue_label(p['venue']) and not p.get('official_venue')) for p in nodes.values())})
            self.db.execute("UPDATE runs SET payload=?,phase='collected' WHERE id=?", (encode(run), run_id))
