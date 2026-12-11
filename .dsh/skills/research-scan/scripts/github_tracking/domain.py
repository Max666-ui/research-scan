"""GitHub repository snapshots and reproducible, explicitly scoped queries."""
from __future__ import annotations

from html.parser import HTMLParser
import re
from dataclasses import dataclass
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from _shared.domain import web_url

DEFAULT_SEARCH_IN = ['name', 'description', 'topics']
DISCOVER_FIELDS = (
    'min_stars', 'pushed_within_days', 'pushed_after', 'created_within_days', 'created_after',
    'languages', 'topics', 'include_archived', 'include_forks', 'search_in', 'max_results',
    'enrich_top', 'include_readme', 'include_releases', 'sort',
)


def resolved_scope(scope, today=None):
    today = today or datetime.now(ZoneInfo(scope.get('timezone', 'Asia/Shanghai'))).date()
    result = dict(scope)
    for prefix in ('pushed', 'created'):
        days = scope.get(prefix + '_within_days')
        if days is not None:
            result[prefix + '_after'] = (today - timedelta(days=days)).isoformat()
    return result


def quoted(value):
    return '"' + value.replace('\\', '\\\\').replace('"', '\\"') + '"'


def render_query(terms, scope, language=None):
    # Legacy repository search treats grouping parentheses as literal search text.
    clauses = [' OR '.join(quoted(term) for term in terms),
               f"stars:>={scope['min_stars']}", f"pushed:>={scope['pushed_after']}", 'is:public']
    if not scope.get('include_archived', False):
        clauses.append('archived:false')
    if scope.get('include_forks', False):
        clauses.append('fork:true')
    if scope.get('created_after'):
        clauses.append('created:>=' + scope['created_after'])
    clauses.extend('topic:' + topic for topic in scope.get('topics', []))
    if language:
        clauses.append('language:' + (quoted(language) if ' ' in language else language))
    fields = scope.get('search_in', DEFAULT_SEARCH_IN)
    if fields != DEFAULT_SEARCH_IN:
        clauses.append('in:' + ','.join(fields))
    return ' '.join(clauses)


class ReadmeParser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts = []
        self.hidden = []

    def handle_starttag(self, tag, attrs):
        if tag in ('script', 'style'):
            self.hidden.append(tag)
        elif not self.hidden:
            self.parts.append(' ')

    def handle_endtag(self, tag):
        if self.hidden and tag == self.hidden[-1]:
            self.hidden.pop()
        if not self.hidden:
            self.parts.append(' ')

    def handle_data(self, data):
        if not self.hidden:
            self.parts.append(data)


def readme_text(body, limit=4000):
    """Remove markup without swallowing literal comparisons or unclosed brackets."""
    text = body.decode('utf-8') if isinstance(body, bytes) else body
    parser = ReadmeParser()
    parser.feed(text)
    parser.close()
    text = ''.join(parser.parts)
    text = re.sub(r'!?\[([^\[\]\n]{0,1000})\]\([^()\n]{0,2048}\)', r'\1', text)
    text = re.sub(r'^\s{0,3}#{1,6}\s+', '', text, flags=re.M)
    text = ' '.join(text.split())
    return text[:limit], len(text) > limit


def text_value(value):
    return value.strip() if isinstance(value, str) and value.strip() else None


def integer(value):
    return value if type(value) is int and value >= 0 else None


@dataclass
class Repository:
    data: dict

    @classmethod
    def from_search(cls, raw, job, query_url, snapshot_at):
        name = text_value(raw.get('full_name'))
        if name and not re.fullmatch(r'[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+', name):
            name = None
        url = web_url(text_value(raw.get('html_url')))
        if not name or not url or url.rstrip('/').casefold() != ('https://github.com/' + name).casefold():
            url = None
        license_info = raw.get('license')
        topics = raw.get('topics') if isinstance(raw.get('topics'), list) else []
        license_id = text_value(license_info.get('spdx_id')) if isinstance(license_info, dict) else None
        node = {
            'repo_id': integer(raw.get('id')), 'full_name': name, 'title': name,
            'abstract': text_value(raw.get('description')), 'url': url,
            'source': 'github_search', 'material_type': 'repository',
            'stars': integer(raw.get('stargazers_count')), 'forks': integer(raw.get('forks_count')),
            'open_issues': integer(raw.get('open_issues_count')),
            'topics': list(dict.fromkeys(t for t in topics if isinstance(t, str))),
            'language': text_value(raw.get('language')), 'license': license_id,
            'created_at': text_value(raw.get('created_at')), 'pushed_at': text_value(raw.get('pushed_at')),
            'archived': raw.get('archived') if type(raw.get('archived')) is bool else None,
            'fork': raw.get('fork') if type(raw.get('fork')) is bool else None,
            'default_branch': text_value(raw.get('default_branch')), 'homepage': web_url(text_value(raw.get('homepage'))),
            'latest_release': None, 'readme_available': False, 'readme_truncated': False,
            'snapshot_at': snapshot_at,
            'origins': [{'source': 'github_search', 'query_id': job['id'], 'url': query_url}],
            'field_sources': {field: {'source': 'github_search', 'url': url} for field in ('title', 'abstract')},
        }
        return cls(node)

    def node(self):
        return dict(self.data)
