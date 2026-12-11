"""Normalize public competition metadata and preserve its evidence links."""
from __future__ import annotations

import math
import re
from datetime import datetime
from html.parser import HTMLParser
from urllib.parse import urlsplit, urlunsplit
from zoneinfo import ZoneInfo

from _shared.domain import compact, web_url


KAGGLE = 'https://www.kaggle.com'
AICROWD = 'https://www.aicrowd.com'
IDENTIFIER = r'[a-zA-Z0-9][a-zA-Z0-9_.-]{0,199}'
BLOCK_TAGS = {
    'address', 'article', 'blockquote', 'br', 'dd', 'div', 'dl', 'dt', 'h1', 'h2',
    'h3', 'h4', 'h5', 'h6', 'hr', 'li', 'ol', 'p', 'pre', 'section', 'table', 'td',
    'th', 'tr', 'ul',
}
HIDDEN_TAGS = {'script', 'style'}


class TextParser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts = []
        self.hidden = []

    def handle_starttag(self, tag, attrs):
        if not self.hidden and tag in BLOCK_TAGS | HIDDEN_TAGS:
            self.parts.append(' ')
        if tag in HIDDEN_TAGS:
            self.hidden.append(tag)

    def handle_endtag(self, tag):
        if self.hidden and self.hidden[-1] == tag:
            self.hidden.pop()
        if not self.hidden and tag in BLOCK_TAGS | HIDDEN_TAGS:
            self.parts.append(' ')

    def handle_data(self, data):
        if not self.hidden:
            self.parts.append(data)


def html_text(value, limit=4000):
    if not isinstance(value, str):
        return None
    parser = TextParser()
    try:
        parser.feed(value)
        parser.close()
    except AssertionError:
        # HTMLParser can reject malformed declarations in upstream text.
        return None
    return compact(''.join(parser.parts))[:limit].rstrip() or None


def deadline_day(value):
    if not isinstance(value, str):
        return None
    value = value.strip()
    if not re.fullmatch(r'\d{4}-\d{2}-\d{2}(?:[Tt ].+)?', value):
        return None
    try:
        return datetime.fromisoformat(value).date().isoformat()
    except ValueError:
        return None


def deadline_status(deadline, today):
    if not deadline:
        return 'unknown'
    if deadline < today:
        return 'ended'
    return 'upcoming' if deadline > today else 'active'


def term_hits(terms, title, abstract):
    searchable = f'{title or ""} {abstract or ""}'.casefold()
    return sum(searchable.count(term.casefold()) for term in terms if term)


def identifier(value):
    value = str(value) if type(value) is int else value
    return value if isinstance(value, str) and re.fullmatch(IDENTIFIER, value) else None


def count(value):
    if type(value) is int:
        return value if value >= 0 else None
    if isinstance(value, str) and re.fullmatch(r'[0-9]{1,20}', value):
        return int(value)
    return None


def reward_value(value):
    if type(value) is int or type(value) is float and math.isfinite(value):
        return value
    return html_text(value)


def public_url(value):
    if not isinstance(value, str) or re.search(r'[\\\x00-\x20\x7f]', value.strip()):
        return None
    if not (value := web_url(value.strip())):
        return None
    parsed = urlsplit(value)
    if parsed.username is not None:
        return None
    return urlunsplit((parsed.scheme, parsed.netloc, parsed.path, '', ''))


def kaggle_slug(value):
    if slug := identifier(value):
        return slug
    if not (url := public_url(value)):
        return None
    parsed = urlsplit(url)
    if parsed.hostname not in {'kaggle.com', 'www.kaggle.com'}:
        return None
    match = re.fullmatch(rf'/(?:c|competitions)/({IDENTIFIER})/?', parsed.path)
    return match[1] if match else None


def kaggle_dataset_url(datasets, competition_url):
    if not isinstance(datasets, list):
        return None
    for dataset in datasets:
        if not isinstance(dataset, dict):
            continue
        if url := public_url(dataset.get('url')) or public_url(dataset.get('ref')):
            return url
        relative = dataset.get('url')
        if isinstance(relative, str) and relative.startswith(('/datasets/', '/competitions/', '/c/')):
            if url := public_url(KAGGLE + relative):
                path = urlsplit(url).path
                if re.fullmatch(rf'/(?:datasets/{IDENTIFIER}/{IDENTIFIER}|(?:competitions|c)/{IDENTIFIER}/data)/?', path):
                    return url
        ref = dataset.get('ref')
        if isinstance(ref, str) and re.fullmatch(rf'{IDENTIFIER}/{IDENTIFIER}', ref):
            return f'{KAGGLE}/datasets/{ref}'
        if competition_url and identifier(ref):
            return f'{competition_url}/data'
    return None


def flag(value):
    return value.strip().casefold() if isinstance(value, str) else str(value).casefold()


def restricted(raw):
    if any(flag(raw.get(key)) in {'1', 'true', 'yes'} for key in ('private', 'isPrivate', 'is_private', 'disabled')):
        return True
    if any(flag(raw.get(key)) in {'0', 'false', 'no'} for key in ('public', 'isPublic', 'is_public')):
        return True
    return flag(raw.get('visibility')) in {'private', 'internal', 'unlisted', 'restricted'}


def normalize_record(source, raw, job):
    if not isinstance(raw, dict) or restricted(raw):
        return None
    if source == 'kaggle_competitions':
        source_id = identifier(raw.get('id'))
        title = html_text(raw.get('title'))
        abstract = html_text(raw.get('description'))
        slug = kaggle_slug(raw.get('ref')) or identifier(raw.get('slug'))
        url = f'{KAGGLE}/competitions/{slug}' if slug else None
        deadline = deadline_day(raw.get('deadline'))
        reward = reward_value(raw.get('reward'))
        metric = html_text(raw.get('evaluationMetric'))
        rules_url = f'{url}/rules' if url else None
        dataset_url = kaggle_dataset_url(raw.get('datasets'), url)
        extra = {}
    elif source == 'aicrowd':
        slug = identifier(raw.get('slug'))
        source_id = identifier(raw.get('id')) or slug
        title = html_text(raw.get('title')) or html_text(raw.get('name'))
        abstract = html_text(raw.get('description')) or html_text(raw.get('short_description'))
        url = public_url(raw.get('url')) or (f'{AICROWD}/challenges/{slug}' if slug else None)
        deadline = deadline_day(raw.get('deadline')) or deadline_day(raw.get('end_date'))
        reward = reward_value(raw.get('prize'))
        if reward is None:
            reward = reward_value(raw.get('reward'))
        metric = html_text(raw.get('evaluation_metric')) or html_text(raw.get('metric'))
        rules_url = public_url(raw.get('rules_url'))
        dataset_url = public_url(raw.get('dataset_url'))
        extra = {'upstream_status': html_text(raw.get('status'))}
    else:
        return None
    if not source_id or not title:
        return None
    today = job.get('today')
    if today is None:
        zone = job.get('scope', {}).get('timezone', 'Asia/Shanghai')
        today = datetime.now(ZoneInfo(zone)).date().isoformat()
    return {
        'paper_id': f'competition:{source}:{source_id}', 'source': source, 'source_id': source_id,
        'material_type': 'competition', 'title': title, 'abstract': abstract, 'url': url,
        'deadline': deadline, 'status': deadline_status(deadline, today),
        'category': html_text(raw.get('category')), 'reward': reward, 'evaluation_metric': metric,
        'team_count': count(raw.get('teamCount', raw.get('team_count'))),
        'rules_url': rules_url, 'dataset_url': dataset_url,
        'access': 'rules_required', 'leaderboard_public': None,
        'term_hits': term_hits(job.get('terms', []), title, abstract),
        'origins': [{'source': source, 'query_id': job['id'], 'url': url, 'page': job.get('pages', 0) + 1}],
        'field_sources': {field: {'source': source, 'url': url} for field in ('title', 'abstract')},
        **extra,
    }
