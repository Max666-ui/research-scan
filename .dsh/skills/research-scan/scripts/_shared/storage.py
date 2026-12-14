"""Run-local snapshots and checkpoints, without a historical paper exclusion policy."""
from __future__ import annotations

import fcntl
import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

from .domain import encode


SCHEMA = '''
CREATE TABLE IF NOT EXISTS runs(id TEXT PRIMARY KEY, payload TEXT NOT NULL, phase TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS jobs(
    run_id TEXT NOT NULL REFERENCES runs(id), id TEXT NOT NULL, payload TEXT NOT NULL,
    PRIMARY KEY(run_id, id));
CREATE TABLE IF NOT EXISTS records(
    run_id TEXT NOT NULL, job_id TEXT NOT NULL, record_key TEXT NOT NULL, payload TEXT NOT NULL,
    PRIMARY KEY(run_id, job_id, record_key), FOREIGN KEY(run_id, job_id) REFERENCES jobs(run_id, id));
CREATE TABLE IF NOT EXISTS candidates(
    run_id TEXT NOT NULL REFERENCES runs(id), paper_id TEXT NOT NULL, payload TEXT NOT NULL,
    PRIMARY KEY(run_id, paper_id));
CREATE TABLE IF NOT EXISTS screening(
    run_id TEXT NOT NULL, paper_id TEXT NOT NULL, status TEXT NOT NULL, payload TEXT NOT NULL,
    PRIMARY KEY(run_id, paper_id), FOREIGN KEY(run_id, paper_id) REFERENCES candidates(run_id, paper_id));
'''


def now():
    return datetime.now(timezone.utc).isoformat(timespec='seconds')


class Library:
    def __init__(self, root: Path):
        self.root = root
        root.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(root / 'library.sqlite3', timeout=10, isolation_level=None)
        self.db.row_factory = sqlite3.Row
        if self.db.execute("SELECT 1 FROM sqlite_master WHERE name='papers'").fetchone():
            self.db.close()
            raise ValueError('旧研究库不再用于历史去重，请指定新的 --state-dir；旧资料由 DSH 按需读取')
        # Rollback journals allow mode=ro inspection without creating WAL sidecars.
        self.db.execute('PRAGMA journal_mode=DELETE')
        self.db.execute('PRAGMA foreign_keys=ON')
        self.db.executescript(SCHEMA)
        self.db.execute('PRAGMA user_version=2')


    def close(self):
        self.db.close()


    @contextmanager
    def transaction(self):
        self.db.execute('BEGIN IMMEDIATE')
        try:
            yield
        except BaseException:
            self.db.rollback()
            raise
        else:
            self.db.commit()


    @contextmanager
    def lock(self, run_id):
        target = self.output_path(run_id)
        target.mkdir(parents=True, exist_ok=True)
        with (target / '.lock').open('a') as handle:
            try:
                fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                raise ValueError(f'运行 {run_id} 已有进程正在处理') from None
            yield


    def start(self, window, dimensions, queries, *, plan, omitted_sources=()):
        run_id = uuid4().hex[:16]
        payload = {'run_id': run_id, 'created_at': now(), 'window': window.__dict__,
                   'dimensions': dimensions, 'plan': plan, 'capability': plan['capability'],
                   'query': plan['query'], 'materials': plan['materials'],
                   'profile': {key: plan['scope'].get(key, []) for key in ('arxiv_categories', 'domain_words')} if plan['capability'] == 'paper_search' else {'provider': plan['scope'].get('provider')},
                   'assumptions': plan.get('assumptions', []), 'deduplication': 'dsh_workspace',
                   'tracking': plan.get('tracking', {'enabled': False}),
                   'omitted_sources': list(omitted_sources), 'editions': [
                       job['edition'].replace(' ', '').lower() for job in queries if 'edition' in job],
                   'year_only': all(job.get('by_year', False) for job in queries)}
        with self.transaction():
            self.db.execute("INSERT INTO runs VALUES (?, ?, 'collecting')", (run_id, encode(payload)))
            self.db.executemany('INSERT INTO jobs VALUES (?, ?, ?)', [(run_id, job['id'], encode(job)) for job in queries])
        return run_id


    def run(self, run_id):
        row = self.db.execute('SELECT * FROM runs WHERE id=?', (run_id,)).fetchone()
        if row is None:
            raise ValueError(f'找不到运行 {run_id}')
        return {**json.loads(row['payload']), 'phase': row['phase']}


    def record_budget(self, run_id, payload):
        with self.transaction():
            run = self.run(run_id)
            run.pop('phase')
            run['budget'] = payload
            self.db.execute('UPDATE runs SET payload=? WHERE id=?', (encode(run), run_id))


    def output_path(self, run_id):
        self.run(run_id)
        return self.root / 'runs' / run_id


    def jobs(self, run_id):
        rows = self.db.execute('SELECT payload FROM jobs WHERE run_id=? ORDER BY rowid', (run_id,))
        return [json.loads(row[0]) for row in rows]


    def _save_job(self, run_id, job):
        self.db.execute('UPDATE jobs SET payload=? WHERE run_id=? AND id=?', (encode(job), run_id, job['id']))


    def fail_job(self, run_id, job, problem):
        self._save_job(run_id, {**job, 'status': 'failed', 'issue': problem})


    def reset_cursor(self, run_id, job):
        self._save_job(run_id, {**job, 'cursor': None, 'status': 'pending', 'cursor_restarted': True,
                               'issue': None, 'notes': [*job.get('notes', []), '分页游标失效，重新获取']})


    def manifest(self, run_id):
        return {**self.run(run_id), 'jobs': [
            {key: value for key, value in job.items() if key not in {'groups', 'cursor', 'query'}} for job in self.jobs(run_id)],
                'screening': self.counts(run_id)}


    def candidates(self, run_id):
        return [json.loads(row[0]) for row in self.db.execute('SELECT payload FROM candidates WHERE run_id=? ORDER BY rowid', (run_id,))]


    def screen_rows(self, run_id):
        rows = self.db.execute('SELECT c.paper_id,s.status,s.payload FROM candidates c LEFT JOIN screening s '
                               'ON s.run_id=c.run_id AND s.paper_id=c.paper_id WHERE c.run_id=? ORDER BY c.rowid', (run_id,))
        return [{'paper_id': row['paper_id'], 'status': row['status'] or 'pending', **json.loads(row['payload'] or '{}')} for row in rows]


    def pending(self, run_id):
        done = {r['paper_id'] for r in self.screen_rows(run_id) if r['status'] == 'done'}
        return [paper for paper in self.candidates(run_id) if paper['paper_id'] not in done]


    def save_screen(self, run_id, accepted, failed=None):
        with self.transaction():
            for status, payloads in (('done', accepted), ('failed', {key: {'error': value} for key, value in (failed or {}).items()})):
                for paper_id, payload in payloads.items():
                    self.db.execute('INSERT INTO screening VALUES (?, ?, ?, ?) ON CONFLICT(run_id,paper_id) '
                                    "DO UPDATE SET status=excluded.status,payload=excluded.payload WHERE screening.status!='done'",
                                    (run_id, paper_id, status, encode(payload)))


    def counts(self, run_id):
        rows = self.screen_rows(run_id)
        return {'total': len(rows), 'processed': sum(r['status'] == 'done' for r in rows),
                'selected': sum(r.get('selected', False) for r in rows),
                'zero_match': sum(r['status'] == 'done' and not r.get('selected') for r in rows),
                'duplicates': sum(bool(r.get('duplicate_of')) for r in rows),
                'pending': sum(r['status'] == 'pending' for r in rows), 'failed': sum(r['status'] == 'failed' for r in rows)}


    def finish_screen(self, run_id):
        stats = self.counts(run_id)
        phase = 'screen_incomplete' if stats['failed'] or stats['pending'] else 'complete'
        self.db.execute('UPDATE runs SET phase=? WHERE id=?', (phase, run_id))
        return phase


