"""One checkpointed listing job per confirmed competition source."""
from dataclasses import asdict
from datetime import datetime
from zoneinfo import ZoneInfo

from _shared.domain import Window


def build_jobs(plan, *, today=None):
    scope = {'timezone': 'Asia/Shanghai', 'include_ended': False,
             'max_results_per_source': 20, **plan['scope']}
    today = (today or datetime.now(ZoneInfo(scope['timezone'])).date()).isoformat()
    window = Window(scope.get('from') or '1970-01-01', scope.get('to') or today, scope['timezone'])
    dimensions = plan['dimensions']
    terms = [term for dimension in dimensions for term in dimension['terms']]
    dimension_ids = [dimension['id'] for dimension in dimensions]
    jobs = [{'id': f'competition/{source}', 'name': f'source.{source}', 'source': source,
             'query': source, 'scope': scope, 'window': asdict(window), 'today': today,
             'terms': terms, 'dimension_ids': dimension_ids, 'cursor': None, 'pages': 0,
             'status': 'pending', 'notes': []} for source in scope['sources']]
    return window, {'dimensions': dimensions}, jobs
