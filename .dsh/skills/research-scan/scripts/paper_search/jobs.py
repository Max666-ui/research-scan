"""Build retrieval jobs for paper_search only."""
from dataclasses import asdict

from .domain import SearchProfile, Window, query_plan
from .proceedings import PROCEEDINGS, edition_selection, proceedings_jobs


def openreview_jobs(window, dims, venues, max_pages=2):
    return [
        {'id': f"openreview/dimension.{dimension['id']}/{term}", 'name': f"dimension.{dimension['id']}",
         'source': 'openreview', 'query': term, 'groups': [[term]], 'venues': venues,
         'max_pages': max_pages, 'window': asdict(window), 'cursor': 0, 'status': 'pending', 'pages': 0}
        for dimension in dims['dimensions'] for term in dimension['terms']
    ]


def hf_daily_jobs(window, dims, limit):
    return [
        {'id': f"hf_daily/dimension.{dimension['id']}", 'name': f"dimension.{dimension['id']}",
         'source': 'hf_daily_papers', 'query': 'daily papers', 'groups': [dimension['terms']],
         'limit': limit, 'window': asdict(window), 'cursor': None, 'status': 'pending', 'pages': 0}
        for dimension in dims['dimensions']
    ]


def build_jobs(plan):
    scope = plan['scope']
    selected = edition_selection(scope['editions'])
    if scope.get('from'):
        window = Window(scope['from'], scope['to'], scope['timezone'])
    else:
        years = [year for group in selected.values() for year in group]
        window = Window(f'{min(years)}-01-01', f'{max(years)}-12-31', scope['timezone'])
    dims = {'dimensions': plan['dimensions']}
    profile = SearchProfile(scope['arxiv_categories'], scope['domain_words'])
    academic = [source for source in scope['sources'] if source in {'arxiv', 'openalex', 'semantic_scholar'}]
    jobs = query_plan(window, dims, academic, profile)
    conference_jobs, omitted = proceedings_jobs(window, dims, [s for s in scope['sources'] if s in PROCEEDINGS], selected)
    if omitted:
        raise ValueError("、".join(omitted))
    jobs.extend(conference_jobs)
    if 'openreview' in scope['sources']:
        jobs.extend(openreview_jobs(window, dims, scope.get('openreview_venues', [])))
    if 'hf_daily_papers' in scope['sources']:
        jobs.extend(hf_daily_jobs(window, dims, scope.get('hf_daily_limit', 50)))
    return window, dims, jobs

