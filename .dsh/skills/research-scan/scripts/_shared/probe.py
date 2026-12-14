"""Sample the existing discovery jobs without creating collection state."""

from contextlib import nullcontext, suppress
from math import ceil
import time
from urllib.error import HTTPError

from .http import ProbeTimeBudgetExceeded, SourceError
from .registry import load_registry, resolve_source_id


EST_SECONDS_PER_PAGE = {'paper_search': 3, 'github_tracking': 2, 'dataset_search': 1,
                        'web_tracking': 1, 'competition_search': 1}
HIT_CAP = {'paper_search': 1000, 'github_tracking': 1000}
DIAGNOSTICS = {
    'ok': ('proceed', None),
    'over_broad': ('narrow_terms_or_window', 'over_broad'),
    'access_denied': ('check_access', 'access_denied'),
    'dead': ('omit_source', 'source_dead'),
    'rate_limited': ('retry_later', 'rate_limited'),
    'unreachable': ('retry_later', 'source_unreachable'),
    'skipped_budget': ('none', None),
}


def _sample_jobs(plan, build_jobs):
    capability, scope = plan['capability'], plan['scope']
    registry = load_registry()
    source_ids = {}
    for name in scope['sources']:
        source = resolve_source_id(registry, name, capability)
        if source is not None and source.implemented:
            adapter_id = source.id if capability == 'web_tracking' else source.adapter
            source_ids[adapter_id] = source.id
    _, _, jobs = build_jobs({**plan, 'scope': {**scope, 'sources': list(source_ids)}})
    seen = set()
    for job in jobs:
        source_id = source_ids.get(job['source'])
        # Conference catalog jobs have a distinct name for each edition.
        key = (job['name'], source_id)
        if source_id is not None and key not in seen:
            seen.add(key)
            yield job, source_id


def _preview_job(job, capability):
    sample = {**job, 'cursor': None, 'probe': True}
    if capability in {'dataset_search', 'competition_search'}:
        sample['scope'] = {**job['scope'], 'max_results_per_source': 1}
    elif capability == 'github_tracking':
        sample['scope'] = {**job['scope'], 'max_results': 1, 'enrich_top': 0}
    return sample


def _pages_needed(hits, job, capability):
    if capability in HIT_CAP:
        return ceil(min(hits, HIT_CAP[capability]) / 100)
    if capability == 'dataset_search':
        return ceil(hits / job['scope'].get('max_results_per_source', 30))
    if capability == 'competition_search':
        from competition_search.sources import PAGE_SIZES
        return ceil(hits / PAGE_SIZES[job['source']])
    return 1


def _failure(error):
    if isinstance(error, HTTPError):
        status = error.code
        with suppress(OSError):
            error.close()
    elif isinstance(error, SourceError):
        status = error.status
    else:
        status = None
    if type(status) is not int:
        return None, 'unreachable'
    if status in {429, 503}:
        return status, 'rate_limited'
    if status in {401, 403}:
        return status, 'access_denied'
    if 400 <= status < 500:
        return status, 'dead'
    return status, 'unreachable'


def run_probe(plan, env, *, max_requests, time_budget, max_hits, providers=None):
    """Return credential-safe diagnostics for a validated plan and a bounded set of cells."""
    if providers is None:
        from .cli import PROVIDERS
        providers = PROVIDERS

    started = time.monotonic()
    capability = plan['capability']
    provider = providers[capability]
    retrieval = provider['sources'](env)
    probe_request = getattr(getattr(retrieval, 'http', None), 'probe_request', nullcontext)
    cells, blocking = [], []
    requests_used = skipped = 0
    stopped = False
    for job, source_id in _sample_jobs(plan, provider['build_jobs']):
        remaining = time_budget - (time.monotonic() - started)
        hits = pages = 0
        status = None
        reachable = False
        if stopped or requests_used >= max_requests or remaining <= 0:
            verdict = 'skipped_budget'
        else:
            requests_used += 1
            try:
                with probe_request(remaining):
                    page = retrieval.fetch(_preview_job(job, capability))
                count = getattr(page, 'upstream_total', None)
                sample_hits = len(page.records) if count is None else count
                if type(sample_hits) is not int or sample_hits < 0:
                    raise SourceError('响应中的命中数无效')
                pages = _pages_needed(sample_hits, job, capability)
                hits = sample_hits
                status, reachable = 200, True
                # A fixed proceedings index cannot be narrowed by changing the terms.
                verdict = 'over_broad' if hits > max_hits and 'edition' not in job else 'ok'
            except ProbeTimeBudgetExceeded:
                requests_used -= 1
                stopped = True
                verdict = 'skipped_budget'
            except Exception as error:
                # Keep the diagnostic independent of adapter exception text, URLs and headers.
                status, verdict = _failure(error)

        action, code = DIAGNOSTICS[verdict]
        if code:
            blocking.append({'code': code, 'path': f'cells[{len(cells)}]'})
        est_requests = max(1, pages)
        if verdict == 'skipped_budget':
            skipped += 1
        cells.append({
            'dimension': job['name'], 'source': source_id, 'reachable': reachable, 'status': status,
            'hits': hits, 'hits_capped_at': HIT_CAP.get(capability), 'pages_needed': pages,
            'est_requests': est_requests, 'est_seconds': est_requests * EST_SECONDS_PER_PAGE[capability],
            'verdict': verdict, 'action': action,
        })

    return {
        'ok': not blocking, 'command': 'probe', 'plan': None, 'capability': capability, 'cells': cells,
        'budget': {'max_requests': max_requests, 'requests_used': requests_used,
                   'elapsed_s': round(time.monotonic() - started, 3), 'max_hits': max_hits, 'skipped': skipped},
        'blocking': blocking, 'next_action': 'revise_plan' if blocking else 'proceed',
    }
