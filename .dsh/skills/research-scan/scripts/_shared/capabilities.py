"""Capability contracts. Availability here always describes executable Python adapters."""
from dataclasses import asdict, dataclass

from paper_search.proceedings import PROCEEDINGS
from .registry import load_registry, sources_for


WEB_ADAPTERS = {'rss': 'rss', 'atom': 'rss', 'sitemap': 'sitemap'}
ADAPTERS = {'arxiv', 'openalex', 'semantic_scholar', 'huggingface', 'kaggle', 'openml', 'github',
            'openreview', 'hf_daily_papers', 'kaggle_competitions', *PROCEEDINGS, *WEB_ADAPTERS.values()}


@dataclass(frozen=True)
class CapabilitySpec:
    id: str
    label: str
    implemented: bool
    cadence: str
    materials: tuple[str, ...]
    _sources: tuple[str, ...]
    scope_fields: tuple[str, ...]
    evidence_fields: tuple[str, ...]
    doc: str
    required_credentials: tuple[str, ...] = ()
    optional_credentials: tuple[str, ...] = ()

    @property
    def sources(self):
        return self.source_ids()

    def source_ids(self, registry=None):
        if self._sources:
            return self._sources
        return tuple(source.id for source in sources_for(load_registry() if registry is None else registry, self.id) if source.implemented)

    def public(self, registry=None):
        value = asdict(self)
        del value['_sources']
        value['sources'] = self.source_ids(registry)
        return value


CAPABILITIES = {spec.id: spec for spec in (
    CapabilitySpec('paper_search', '论文检索', True, 'one_shot', ('paper',),
                   ('arxiv', 'openalex', 'semantic_scholar', 'openreview', 'hf_daily_papers',
                    *PROCEEDINGS),
                   ('editions', 'from', 'to', 'arxiv_categories', 'domain_words', 'openreview_venues', 'hf_daily_limit'),
                   ('title', 'abstract'), 'references/capabilities/paper_search.md',
                   optional_credentials=('OPENALEX_API_KEY', 'S2_API_KEY')),
    CapabilitySpec('dataset_search', '数据集与评测检索', True, 'one_shot', ('dataset', 'benchmark'),
                   ('huggingface', 'kaggle', 'openml'),
                   ('tasks', 'licenses', 'languages', 'modalities', 'from', 'to', 'include_benchmarks',
                    'max_results_per_source', 'enrich_top_per_source', 'sort'),
                   ('title', 'abstract', 'content_excerpt'), 'references/capabilities/dataset_search.md',
                   optional_credentials=('HF_TOKEN',)),
    CapabilitySpec('github_tracking', 'GitHub 项目发现与追踪', True, 'one_shot_or_periodic',
                   ('repository', 'release', 'project_update'), ('github',),
                   ('mode', 'repos', 'events', 'include_prereleases', 'min_stars', 'pushed_within_days', 'pushed_after',
                    'created_within_days', 'created_after', 'languages', 'topics', 'include_archived', 'include_forks',
                    'search_in', 'max_results', 'enrich_top', 'include_readme', 'include_releases', 'sort'),
                   ('title', 'abstract', 'content_excerpt'), 'references/capabilities/github_tracking.md',
                   optional_credentials=('GITHUB_TOKEN',)),
    CapabilitySpec('web_tracking', '一手网页资料追踪', True, 'one_shot_or_periodic',
                   ('report', 'article', 'announcement'), (), ('from', 'to', 'languages', 'max_items_per_source'),
                   ('title', 'abstract', 'content_excerpt'), 'references/capabilities/web_tracking.md'),
    CapabilitySpec('competition_search', '竞赛检索', True, 'one_shot', ('competition',),
                   ('kaggle_competitions',),
                   ('from', 'to', 'include_ended', 'max_results_per_source'),
                   ('title', 'abstract'), 'references/capabilities/competition_search.md'),
)}


def capability(name):
    return CAPABILITIES.get(name) if isinstance(name, str) else None


def available_capabilities():
    return '、'.join('github_tracking discover' if spec.id == 'github_tracking' else spec.id
                    for spec in CAPABILITIES.values() if spec.implemented)
