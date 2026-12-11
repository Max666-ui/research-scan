"""Source facts and evidence, without inferred scores, licenses or benchmark claims."""
from __future__ import annotations

import math
import re
from dataclasses import dataclass
from datetime import datetime
from html.parser import HTMLParser
from zoneinfo import ZoneInfo


class TextParser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts, self.hidden = [], []

    def handle_starttag(self, tag, attrs):
        if tag in ('script', 'style'):
            self.hidden.append(tag)
        elif not self.hidden:
            self.parts.append(' ')

    def handle_endtag(self, tag):
        if self.hidden and self.hidden[-1] == tag:
            self.hidden.pop()
        if not self.hidden:
            self.parts.append(' ')

    def handle_data(self, data):
        if not self.hidden:
            self.parts.append(data)


def text(value):
    return value.strip() if isinstance(value, str) and value.strip() else None


def html_text(value, limit=4000):
    if not isinstance(value, str):
        return None
    parser = TextParser(); parser.feed(value); parser.close()
    result = ' '.join(''.join(parser.parts).split())
    return result[:limit] or None


def strings(value):
    values = [value] if isinstance(value, str) else value if isinstance(value, list) else []
    return list(dict.fromkeys(v.strip() for v in values if isinstance(v, str) and v.strip()))


def number(value):
    if isinstance(value, bool) or value is None:
        return None
    try:
        result = float(value)
    except (ValueError, TypeError, OverflowError):
        return None
    if not math.isfinite(result) or result < 0:
        return None
    return int(result) if result.is_integer() else result


def identifier(value, source):
    if source == 'openml':
        candidate = str(value) if type(value) is int else value
        return candidate if isinstance(candidate, str) and re.fullmatch(r'[1-9][0-9]{0,18}', candidate) else None
    if not isinstance(value, str) or len(value) > 200:
        return None
    parts = value.split('/')
    if len(parts) not in ((1, 2) if source == 'huggingface' else (2,)):
        return None
    return value if all(re.fullmatch(r'[\w.-]+', part, re.ASCII) and part not in ('.', '..') for part in parts) else None


def access_blocked(raw):
    for key in ('private', 'isPrivate', 'disabled'):
        value = raw.get(key)
        if isinstance(value, str):
            value = value.casefold() not in ('false', '0', '')
        if value:
            return True
    return 'visibility' in raw and raw['visibility'] != 'public'


LANGUAGES = {'english': 'en', 'chinese': 'zh', 'french': 'fr', 'german': 'de', 'spanish': 'es', 'japanese': 'ja', 'korean': 'ko'}


def normalize_language(value):
    return LANGUAGES.get(value.casefold(), value.casefold())


LICENSES = {
    'mit': 'MIT', 'apache-2.0': 'Apache-2.0', 'apache 2.0': 'Apache-2.0',
    'cc-by-4.0': 'CC-BY-4.0', 'cc by 4.0': 'CC-BY-4.0',
    'cc0-1.0': 'CC0-1.0', 'cc0': 'CC0-1.0', 'cc0: public domain': 'CC0-1.0',
    'public': 'public', 'cc-by-sa-4.0': 'CC-BY-SA-4.0', 'bsd-3-clause': 'BSD-3-Clause',
    'bsd-2-clause': 'BSD-2-Clause', 'odc-by': 'ODC-BY-1.0', 'odbl-1.0': 'ODbL-1.0',
}


def normalize_license(raw):
    return LICENSES.get(raw.strip().casefold()) if isinstance(raw, str) else None


def apply_license(node, raw):
    node.update(license_raw=raw, license=normalize_license(raw), license_known=normalize_license(raw) is not None)


def metadata_tags(raw):
    tags = raw.get('tags')
    return strings(tags)


def hf_fields(raw):
    tags = metadata_tags(raw)
    card = raw.get('cardData') if isinstance(raw.get('cardData'), dict) else {}
    def values(key):
        return list(dict.fromkeys([*strings(card.get(key)), *[t.split(':', 1)[1] for t in tags if t.startswith(key + ':')]]))
    licenses = values('license')
    info = card.get('dataset_info', raw.get('dataset_info'))
    configs = info if isinstance(info, list) else [info] if isinstance(info, dict) else []
    splits, size_bytes, config_bytes = {}, None, {}
    for config in configs:
        if not isinstance(config, dict):
            continue
        if number(config.get('dataset_size')) is not None:
            if len(configs) == 1:
                size_bytes = number(config['dataset_size'])
            if isinstance(config.get('config_name'), str):
                config_bytes[config['config_name']] = number(config['dataset_size'])
        for split in config.get('splits', []) if isinstance(config.get('splits'), list) else []:
            if isinstance(split, dict) and text(split.get('name')):
                name = split['name']
                if config.get('config_name'):
                    name = str(config['config_name']) + ':' + name
                splits[name] = number(split.get('num_examples'))
    tasks, task_ids = values('task_categories'), values('task_ids')
    signals = []
    pwc = text(raw.get('paperswithcode_id')) or text(card.get('paperswithcode_id'))
    if pwc:
        signals.append('paperswithcode_id:' + pwc)
    has_test = any(name.split(':')[-1] == 'test' for name in splits)
    if task_ids:
        signals.extend('task_ids:' + value for value in task_ids)
    if has_test:
        signals.append('test_split')
    benchmark = bool(pwc or task_ids and has_test)
    return {'tasks': tasks, 'task_ids': task_ids, 'modalities': values('modality'),
            'languages': values('language'), 'size': {'bytes': size_bytes if size_bytes is not None else number(raw.get('usedStorage')), 'splits': splits, 'config_bytes': config_bytes},
            'license_raw': licenses[0] if len(licenses) == 1 else licenses or None,
            'benchmark': benchmark, 'benchmark_signals': signals}


@dataclass
class Dataset:
    data: dict

    def node(self):
        return dict(self.data)


@dataclass
class BenchmarkTask(Dataset):
    pass


def normalize_record(source, raw, job, origin_url):
    source_id = identifier(raw.get('id') if source == 'huggingface' else raw.get('ref') if source == 'kaggle' else raw.get('did', raw.get('id')), source)
    hosts = {'huggingface': 'https://huggingface.co/datasets/', 'kaggle': 'https://www.kaggle.com/datasets/', 'openml': 'https://www.openml.org/d/'}
    url = hosts[source] + source_id if source_id else None
    node = {'paper_id': f'dataset:{source}:{source_id}' if source_id else None,
            'source': source, 'source_id': source_id, 'material_type': 'dataset',
            'title': text(raw.get('title')) if source == 'kaggle' else text(raw.get('name')) if source == 'openml' else source_id,
            'abstract': html_text(raw.get('description')) or (html_text(raw.get('subtitle')) if source == 'kaggle' else None),
            'url': url, 'version': raw.get('sha') if source == 'huggingface' else raw.get('currentVersionNumber') if source == 'kaggle' else raw.get('version'),
            'tasks': [], 'task_ids': [], 'modalities': [], 'languages': [], 'size': {},
            'downloads': None, 'likes': None, 'votes': None, 'views': None, 'usability_rating': None,
            'created_at': None, 'updated_at': None, 'benchmark': False, 'benchmark_signals': [],
            'evaluation_measures': [], 'doi': text(raw.get('doi')), 'citation': text(raw.get('citation')),
            'gated': raw.get('gated'), 'private': raw.get('private', False) if source == 'huggingface' else raw.get('isPrivate', False),
            'disabled': raw.get('disabled', False), 'readme_available': False, 'readme_truncated': False,
            'snapshot_at': datetime.now(ZoneInfo(job['scope']['timezone'])).isoformat(timespec='seconds'),
            'origins': [{'source': source, 'query_id': job['id'], 'url': origin_url}],
            'field_sources': {key: {'source': source, 'url': url} for key in ('title', 'abstract')}}
    if source == 'huggingface':
        node.update(hf_fields(raw), downloads=number(raw.get('downloads')), likes=number(raw.get('likes')),
                    trending_score=number(raw.get('trendingScore')), created_at=text(raw.get('createdAt')),
                    updated_at=text(raw.get('lastModified', raw.get('last_modified'))))
    elif source == 'kaggle':
        node.update(downloads=number(raw.get('downloadCount')), votes=number(raw.get('voteCount')),
                    views=number(raw.get('viewCount')), usability_rating=number(raw.get('usabilityRating')),
                    updated_at=text(raw.get('lastUpdated')), size={'bytes': number(raw.get('totalBytes'))})
        tags = raw.get('tags') if isinstance(raw.get('tags'), list) else []
        node['tags'] = [t['name'] for t in tags if isinstance(t, dict) and isinstance(t.get('name'), str)]
        if re.search(r'\b(benchmark|evaluation)\b', ' '.join([node['title'] or '', *node['tags']]), re.I):
            node['benchmark_signals'] = ['keyword:benchmark']
        node['license_raw'] = raw.get('licenseName')
    else:
        qualities = raw.get('quality') if isinstance(raw.get('quality'), list) else []
        quality = {v.get('name'): number(v.get('value')) for v in qualities if isinstance(v, dict) and isinstance(v.get('name'), str)}
        node.update(modalities=['tabular'] if str(raw.get('format', '')).casefold() in ('arff', 'csv', 'parquet', 'libsvm') or quality.get('NumberOfFeatures') is not None else [],
                    languages=[normalize_language(v) for v in strings(raw.get('language'))], language_raw=raw.get('language'),
                    size={key: quality.get(field) for key, field in [('instances', 'NumberOfInstances'), ('features', 'NumberOfFeatures'), ('classes', 'NumberOfClasses')]},
                    created_at=text(raw.get('upload_date')), updated_at=text(raw.get('last_update')),
                    license_raw=raw.get('licence'), description_available=bool(node['abstract']))
    apply_license(node, node.get('license_raw'))
    return Dataset(node)


def task_record(raw, parent, task_url):
    task_id = identifier(raw.get('task_id'), 'openml')
    dataset_id = identifier(raw.get('did'), 'openml')
    if not task_id or dataset_id != parent['source_id']:
        return None
    inputs = raw.get('input') if isinstance(raw.get('input'), list) else []
    values = {v.get('name'): v.get('value') for v in inputs if isinstance(v, dict) and isinstance(v.get('name'), str)}
    measures = strings(raw.get('evaluation_measures', values.get('evaluation_measures')))
    node = {**parent, 'paper_id': 'benchmark:openml:task:' + task_id, 'material_type': 'benchmark',
            'source_id': task_id, 'dataset_id': dataset_id, 'url': 'https://www.openml.org/t/' + task_id,
            'task_type': text(raw.get('task_type')), 'task_type_id': raw.get('task_type_id'),
            'evaluation_measures': measures, 'estimation_procedure': raw.get('estimation_procedure', values.get('estimation_procedure')),
            'doi': None, 'dataset_doi': parent.get('doi'),
            'tasks': strings(raw.get('task_type')), 'task_ids': [str(raw['task_type_id'])] if type(raw.get('task_type_id')) is int else [],
            'benchmark': True, 'benchmark_signals': ['openml_task'] + (['evaluation_measures'] if measures else []),
            'origins': [{**origin, 'task_url': task_url} for origin in parent['origins']],
            'field_sources': dict(parent['field_sources'])}
    return BenchmarkTask(node)


def merge_nodes(previous, current):
    """Preserve richer fields and the exact provenance of the retained text."""
    if not previous:
        return current
    merged = dict(previous)
    for key, value in current.items():
        if value is not None and value != '' and value != [] and value != {}:
            merged[key] = value
    for key in ('tasks', 'task_ids', 'modalities', 'languages', 'benchmark_signals'):
        merged[key] = list(dict.fromkeys([*previous.get(key, []), *current.get(key, [])]))
    from _shared.domain import encode
    merged['origins'] = list({encode(origin): origin for origin in [*previous['origins'], *current['origins']]}.values())
    merged['field_sources'] = dict(previous.get('field_sources', {}))
    for key in ('title', 'abstract', 'content_excerpt'):
        if current.get(key):
            merged['field_sources'][key] = current['field_sources'].get(key, {})
    merged['size'] = {**previous.get('size', {}), **{k: v for k, v in current.get('size', {}).items() if v is not None and v != {}}}
    merged['benchmark'] = bool(previous.get('benchmark') or current.get('benchmark'))
    if previous.get('readme_available') and not current.get('readme_available'):
        merged['readme_truncated'] = previous.get('readme_truncated', False)
    merged['readme_available'] = bool(merged.get('content_excerpt') and (previous.get('readme_available') or current.get('readme_available')))
    apply_license(merged, merged.get('license_raw'))
    return merged
