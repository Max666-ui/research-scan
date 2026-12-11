"""Freeze the source list, query terms, and time window for a web scan."""
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from _shared.domain import Window
from _shared.registry import load_registry, source_by_id


def build_jobs(plan, *, today=None):
    scope = {'max_items_per_source': 20, **plan['scope']}
    if scope.get('from') and scope.get('to'):
        window = Window(scope['from'], scope['to'], scope['timezone'])
    else:
        today = today or datetime.now(ZoneInfo(scope['timezone'])).date()
        window = Window((today - timedelta(days=90)).isoformat(), today.isoformat(), scope['timezone'])

    dimensions = plan['dimensions']
    terms = [term for dimension in dimensions for term in dimension['terms']]
    dimension_ids = [dimension['id'] for dimension in dimensions]
    registry = load_registry()
    jobs = []
    for source_id in scope['sources']:
        source = source_by_id(registry, source_id)
        if source is None:
            raise ValueError(f'来源注册表未找到 {source_id}')
        jobs.append({'id': f'web/{source_id}', 'name': f'source.{source_id}', 'source': source_id,
                     'query': source.label, 'scope': scope, 'window': window.__dict__,
                     'materials': plan['materials'], 'terms': terms, 'dimension_ids': dimension_ids,
                     'cursor': None, 'pages': 0, 'status': 'pending', 'notes': []})
    return window, {'dimensions': dimensions}, jobs
