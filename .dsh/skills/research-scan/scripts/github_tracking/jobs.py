"""Freeze relative GitHub scope dates once; resume consumes the saved jobs."""
from _shared.domain import Window
from .domain import render_query, resolved_scope
from datetime import datetime
from zoneinfo import ZoneInfo


def build_jobs(plan, *, today=None):
    scope = resolved_scope(plan['scope'], today)
    today = today or datetime.now(ZoneInfo(scope['timezone'])).date()
    window = Window(scope['pushed_after'], today.isoformat(), scope['timezone'])
    jobs = []
    for dim in plan['dimensions']:
        for language in scope.get('languages', []) or [None]:
            name = 'dimension.' + dim['id']
            identifier = f"github/{name}/{scope.get('sort', 'stars')}" + (f'/language.{language}' if language else '')
            jobs.append({'id': identifier, 'name': name, 'source': 'github',
                         'query': render_query(dim['terms'], scope, language),
                         'window': window.__dict__, 'scope': scope, 'language': language,
                         'cursor': None, 'status': 'pending', 'pages': 0, 'notes': []})
    return window, {'dimensions': plan['dimensions']}, jobs
