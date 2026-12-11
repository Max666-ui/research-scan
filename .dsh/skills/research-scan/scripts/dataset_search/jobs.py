"""One frozen retrieval job for each confirmed dimension/source/term."""
from datetime import datetime
from zoneinfo import ZoneInfo
from _shared.domain import Window


def build_jobs(plan, *, today=None):
    scope = {'max_results_per_source': 30, 'enrich_top_per_source': 10, 'sort': 'relevance',
             'include_benchmarks': True, **plan['scope']}
    today = today or datetime.now(ZoneInfo(scope['timezone'])).date()
    window = Window(scope.get('from') or '1970-01-01', scope.get('to') or today.isoformat(), scope['timezone'])
    jobs = [{'id': f"dataset/{source}/{dim['id']}/{term}", 'name': 'dimension.' + dim['id'],
             'source': source, 'term': term, 'query': term, 'scope': scope, 'window': window.__dict__,
             'materials': plan['materials'], 'cursor': None, 'pages': 0, 'status': 'pending', 'notes': []}
            for dim in plan['dimensions'] for source in scope['sources'] for term in dim['terms']]
    return window, {'dimensions': plan['dimensions']}, jobs
