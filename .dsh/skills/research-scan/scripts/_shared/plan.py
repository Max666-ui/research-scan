"""Validate the user-confirmed v2 plan without credentials, network or state writes."""
from __future__ import annotations

import copy
import json
import re
from datetime import date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import yaml

from .capabilities import available_capabilities, capability
from .domain import normalized
from .registry import load_registry, resolve_source_id, sources_for, validate_registry


_BUDGET_FIELDS = {
    'max_requests': (1, 1000, 200),
    'max_pages_per_query': (1, 20, 3),
    'time_budget_s': (30, 7200, 900),
}
BUDGET_DEFAULTS = {key: default for key, (_, _, default) in _BUDGET_FIELDS.items()}


class PlanLoader(yaml.SafeLoader):
    pass


# Dates in ordinary unquoted YAML are still schema strings.
PlanLoader.yaml_implicit_resolvers = {
    key: [(tag, rule) for tag, rule in rules if tag != 'tag:yaml.org,2002:timestamp']
    for key, rules in yaml.SafeLoader.yaml_implicit_resolvers.items()
}


def unique_mapping(loader, node):
    result = {}
    for key_node, value_node in node.value:
        key = loader.construct_object(key_node, deep=True)
        if not isinstance(key, str) or key in result:
            raise ValueError('plan：字段名必须为不重复的字符串')
        result[key] = loader.construct_object(value_node, deep=True)
    return result


PlanLoader.add_constructor(yaml.resolver.BaseResolver.DEFAULT_MAPPING_TAG, unique_mapping)


def load_plan(path: Path):
    try:
        path = Path(path)
        if path.stat().st_size > 128 * 1024:
            raise ValueError('plan：文件大小不能超过 128 KB')
        return yaml.load(path.read_text(encoding='utf-8'), Loader=PlanLoader)
    except (yaml.YAMLError, UnicodeError, RecursionError):
        raise ValueError('plan：文件不是有效的 YAML/JSON') from None


def normalize_plan(value):
    plan = copy.deepcopy(value) if isinstance(value, dict) else {}
    spec = capability(plan.get('capability'))
    plan.setdefault('materials', list(spec.materials[:1]) if spec else [])
    if spec and spec.id == 'github_tracking' and isinstance(plan.get('scope'), dict):
        scope = plan['scope']
        scope.setdefault('mode', 'watch' if 'repos' in scope else 'discover')
        if 'materials' not in value:
            plan['materials'] = ['project_update'] if scope['mode'] == 'watch' else ['repository']
    plan.setdefault('assumptions', [])
    if isinstance(plan.get('scope'), dict):
        scope = plan['scope']
        scope.setdefault('timezone', 'Asia/Shanghai')
        if spec and spec.id == 'paper_search':
            for key in ('editions', 'arxiv_categories', 'domain_words'):
                scope.setdefault(key, [])
    plan.setdefault('tracking', {})
    if isinstance(plan['tracking'], dict):
        for key, default in {'enabled': False, 'state_key': None, 'since': None, 'max_items_per_run': 200}.items():
            plan['tracking'].setdefault(key, default)
    return plan


def validate_plan(value, strict=False, *, registry=None):
    errors, warnings = [], []

    def issue(path, message, code='invalid'):
        errors.append({'code': code, 'path': path, 'message': message})

    def warn(path, message):
        warnings.append({'code': 'warning', 'path': path, 'message': message})

    def strings(data, key, path, *, required=False, limit=200, length=2000):
        values = data.get(key, [])
        if not isinstance(values, list) or (required and not values) or len(values) > limit:
            issue(path, f'{path} 须为字符串数组，数量 {1 if required else 0}–{limit}')
            return []
        seen, valid = set(), []
        for i, item in enumerate(values):
            location = f'{path}[{i}]'
            if not isinstance(item, str) or not item.strip() or len(item) > length:
                issue(location, f'{location} 须为非空字符串且不超过 {length} 字符')
            elif item in seen:
                issue(location, f'{location} 不能重复')
            else:
                seen.add(item)
                valid.append(item)
        return valid

    try:
        json.dumps(value, allow_nan=False)
        plan = normalize_plan(value)
    except (RecursionError, TypeError, ValueError):
        plan = {}
        issue('plan', 'plan 含有不支持的递归结构')
    if not isinstance(value, dict):
        issue('plan', 'plan 须为对象')
    for key in plan:
        if key not in {'version', 'capability', 'query', 'materials', 'dimensions', 'scope', 'tracking', 'assumptions'}:
            issue(str(key), f'未知 plan 字段：{key}')
    if type(plan.get('version')) is not int or plan['version'] != 2:
        issue('version', 'version 必须为整数 2')
    spec = capability(plan.get('capability'))
    if not spec:
        issue('capability', 'capability 必须为已注册的能力 ID')
    query = plan.get('query')
    if not isinstance(query, str) or not query.strip() or len(query) > 2000:
        issue('query', 'query 须为 1–2000 字符的用户原始需求')
    materials = strings(plan, 'materials', 'materials', required=True)
    if spec and any(item not in spec.materials for item in materials):
        issue('materials', 'materials 与 capability 不匹配')
    strings(plan, 'assumptions', 'assumptions', limit=20)
    dims = plan.get('dimensions')
    if not isinstance(dims, list) or not 1 <= len(dims) <= 8:
        issue('dimensions', 'dimensions 必须包含 1–8 个维度')
        dims = []
    if len(dims) > 5:
        warn('dimensions', '超过五个维度可能降低召回可控性')
    ids, names, all_terms = set(), set(), set()
    for i, dim in enumerate(dims):
        path = f'dimensions[{i}]'
        if not isinstance(dim, dict):
            issue(path, '维度须为对象')
            continue
        for key in dim:
            if key not in {'id', 'name', 'criterion', 'terms'}:
                issue(f'{path}.{key}', '未知维度字段')
        identifier = dim.get('id')
        if not isinstance(identifier, str) or not re.fullmatch(r'[a-z][a-z0-9_]*', identifier) or identifier in ids:
            issue(path + '.id', 'id 须为唯一的小写英文标识符')
        else:
            ids.add(identifier)
        name = dim.get('name')
        if not isinstance(name, str) or not normalized(name) or normalized(name) in names:
            issue(path + '.name', 'name 须为非空且归一化后唯一的名称')
        else:
            names.add(normalized(name))
        criterion = dim.get('criterion')
        if not isinstance(criterion, str) or not 10 <= len(criterion.strip()) <= 500:
            issue(path + '.criterion', 'criterion 须为 10–500 字符的具体判断标准')
        elif not any(word in criterion.casefold() for word in ('不', '排除', '仅', '除外', 'exclude', 'not ', 'only ')):
            warn(path + '.criterion', '判断标准缺少排除条件')
        terms = strings(dim, 'terms', path + '.terms', required=True, limit=20, length=80)
        if len(terms) > 12:
            warn(path + '.terms', '超过十二个检索词可能生成过宽查询')
        normalized_terms = [normalized(term) for term in terms]
        if any(not term for term in normalized_terms) or len(set(normalized_terms)) != len(normalized_terms):
            issue(path + '.terms', 'terms 须归一化后非空且唯一')
        if set(normalized_terms) & {'agent', 'memory', 'model', 'ai', 'llm'}:
            warn(path + '.terms', '含有过宽单词，建议加入领域限定词')
        if all_terms.intersection(normalized_terms):
            warn(path + '.terms', '检索词与其他维度重叠')
        all_terms.update(normalized_terms)
    scope = plan.get('scope')
    if not isinstance(scope, dict):
        issue('scope', 'scope 须为对象')
        scope = {}
    if spec:
        for key in scope:
            if key not in {*spec.scope_fields, 'sources', 'timezone', 'budget'}:
                issue(f'scope.{key}', '未知或不支持的范围字段')
    if 'budget' in scope:
        budget = scope['budget']
        if not isinstance(budget, dict):
            issue('scope.budget', 'budget 须为对象')
        else:
            for key, number in budget.items():
                path = f'scope.budget.{key}'
                if key not in _BUDGET_FIELDS:
                    issue(path, '未知预算字段')
                    continue
                minimum, maximum, _ = _BUDGET_FIELDS[key]
                if type(number) is not int or not minimum <= number <= maximum:
                    issue(path, f'{path} 须为 {minimum}–{maximum} 的整数')
    sources = strings(scope, 'sources', 'scope.sources', required=True)
    if spec and sources:
        catalog = load_registry() if registry is None else registry
        registry_errors = validate_registry(catalog)
        if registry_errors:
            errors.extend(registry_errors)
        else:
            implemented = [source.id for source in sources_for(catalog, spec.id) if source.implemented]
            selectable = '、'.join(implemented) or '无'
            resolved = set()
            for i, name in enumerate(scope['sources']):
                if name not in sources:
                    continue
                path = f'scope.sources[{i}]'
                source = resolve_source_id(catalog, name, spec.id)
                if source is None:
                    issue(path, f'来源不可用，当前可选：{selectable}', 'source_unavailable')
                elif not source.implemented:
                    issue(path, f'该来源尚未接入，当前可选：{selectable}', 'source_not_implemented')
                elif source.id in resolved:
                    issue(path, f'来源 {source.id} 不能通过多个别名重复选择')
                else:
                    resolved.add(source.id)
    try:
        if not isinstance(scope.get('timezone'), str):
            raise ValueError
        ZoneInfo(scope['timezone'])
    except (ValueError, ZoneInfoNotFoundError):
        issue('scope.timezone', 'scope.timezone 须为有效的 IANA 时区')
    days = {}
    for key in ('from', 'to'):
        raw = scope.get(key)
        if raw is not None:
            try:
                if not isinstance(raw, str) or not re.fullmatch(r'\d{4}-\d{2}-\d{2}', raw):
                    raise ValueError
                days[key] = date.fromisoformat(raw)
            except ValueError:
                issue(f'scope.{key}', f'scope.{key} 须为有效的 YYYY-MM-DD')
    if bool(scope.get('from')) != bool(scope.get('to')):
        issue('scope.from', 'from 与 to 须同时提供')
    if len(days) == 2 and days['from'] > days['to']:
        issue('scope.to', '结束日期早于开始日期')
    if spec and spec.id == 'paper_search':
        from paper_search.proceedings import PROCEEDINGS, edition_selection, matching_editions
        editions = strings(scope, 'editions', 'scope.editions')
        selected = {}
        try:
            selected = edition_selection(editions)
        except ValueError as error:
            issue('scope.editions', str(error))
        if set(selected).difference(sources):
            issue('scope.editions', '届次对应的会议须同时选入 sources')
        if len(days) != 2 and any(name not in selected for name in sources):
            issue('scope.from', '请提供 from/to，会议和其他论文来源共用日期范围')
        if len(days) == 2:
            for source in sources:
                if source not in PROCEEDINGS:
                    continue
                matches = matching_editions(source, scope['from'], scope['to'], selected)
                if not matches or selected.get(source, set()) - {int(e.year) for e in matches}:
                    issue('scope.sources', f'{source} 在该窗口没有匹配的已接入届次，检查日期和 editions')
                for e in matches:
                    if e.needs_review(scope['from'], scope['to']):
                        warn('scope.sources', f'{e.key} 仅有年份，无法确认在日期范围内，列入待核验')
        categories = strings(scope, 'arxiv_categories', 'scope.arxiv_categories')
        if any(not re.fullmatch(r'[a-zA-Z-]+(?:\.[A-Za-z-]+)?', c) for c in categories):
            issue('scope.arxiv_categories', 'arXiv 分类必须为分类 ID，如 cs.AI 或 math.PR')
        strings(scope, 'domain_words', 'scope.domain_words')
        venues = strings(scope, 'openreview_venues', 'scope.openreview_venues', limit=10, length=41)
        if any(not re.fullmatch(r'[A-Za-z][A-Za-z0-9 _-]{0,40}', venue) for venue in venues):
            issue('scope.openreview_venues', 'venue 须以英文字母开头，只允许字母、数字、空格、下划线和连字符')
        daily_limit = scope.get('hf_daily_limit', 50)
        if type(daily_limit) is not int or not 1 <= daily_limit <= 200:
            issue('scope.hf_daily_limit', 'hf_daily_limit 须为 1–200 的整数')
    if spec and spec.id == 'dataset_search':
        from dataset_search.plan import validate_scope as validate_dataset_scope
        validate_dataset_scope(plan, scope, strings, issue)
    if spec and spec.id == 'github_tracking':
        from github_tracking.plan import validate_scope
        validate_scope(plan, scope, dims, strings, issue, warn)
    if spec and spec.id == 'web_tracking':
        strings(scope, 'languages', 'scope.languages', limit=10)
        maximum = scope.get('max_items_per_source', 20)
        if type(maximum) is not int or not 1 <= maximum <= 200:
            issue('scope.max_items_per_source', 'max_items_per_source 须为 1–200 的整数')
    if spec and spec.id == 'competition_search':
        if type(scope.get('include_ended', False)) is not bool:
            issue('scope.include_ended', 'include_ended 须为布尔值')
        maximum = scope.get('max_results_per_source', 20)
        if type(maximum) is not int or not 1 <= maximum <= 100:
            issue('scope.max_results_per_source', 'max_results_per_source 须为 1–100 的整数')
    for key in ('include_benchmarks', 'include_prereleases'):
        if key in scope and type(scope[key]) is not bool:
            issue('scope.' + key, '必须为布尔值')
    tracking = plan.get('tracking')
    if not isinstance(tracking, dict):
        issue('tracking', 'tracking 须为对象')
        tracking = {}
    for key in tracking:
        if key not in {'enabled', 'state_key', 'since', 'max_items_per_run'}:
            issue('tracking.' + key, '未知追踪字段')
    if type(tracking.get('enabled')) is not bool:
        issue('tracking.enabled', 'enabled 必须为布尔值')
    one_shot_label = {'competition_search': '竞赛', 'web_tracking': '网页'}.get(spec.id) if spec else None
    if one_shot_label and tracking.get('enabled') is True:
        issue('tracking.enabled', f'{one_shot_label}状态化追踪尚未接入，请使用 enabled: false', 'not_implemented')
    if spec and spec.id == 'github_tracking':
        if scope.get('mode') == 'watch':
            if tracking.get('enabled') is not True:
                issue('tracking.enabled', 'watch 模式必须 enabled: true')
            issue('capability', 'github watch 模式（release/commit 追踪）尚未接入；当前可用：discover', 'not_implemented')
        elif scope.get('mode') == 'discover' and tracking.get('enabled') is True:
            issue('tracking.enabled', '状态化 discover 尚未接入，请使用 enabled: false', 'not_implemented')
    state_key = tracking.get('state_key')
    if state_key is not None and (not isinstance(state_key, str) or not re.fullmatch(r'[a-zA-Z0-9_-]{1,100}', state_key)):
        issue('tracking.state_key', 'state_key 仅允许英文、数字、下划线和短横线')
    if tracking.get('enabled') is True and not state_key and not one_shot_label:
        issue('tracking.state_key', '追踪必须提供稳定 state_key')
    since = tracking.get('since')
    if since is not None and since != 'last_success':
        try:
            if not isinstance(since, str):
                raise ValueError
            datetime.fromisoformat(since.replace('Z', '+00:00'))
        except ValueError:
            issue('tracking.since', 'since 须为 last_success 或 ISO 日期/时间')
    maximum = tracking.get('max_items_per_run')
    if type(maximum) is not int or not 1 <= maximum <= 10000:
        issue('tracking.max_items_per_run', 'max_items_per_run 须为 1–10000 的整数')
    if spec and not spec.implemented:
        issue('capability', f'{spec.id} 尚未接入；当前可用：{available_capabilities()}', 'not_implemented')
    if spec and spec.id == 'paper_search' and tracking.get('enabled') is True:
        issue('tracking.enabled', '论文自动追踪尚未接入；请使用一次性 plan，由 DSH 另行安排重复执行', 'not_implemented')
    if strict:
        errors.extend({**warning, 'code': 'strict_warning'} for warning in warnings)
    return {'ok': not errors, 'capability': spec.id if spec else None,
            'implemented': bool(spec and spec.implemented), 'plan': plan,
            'warnings': warnings, 'errors': errors}
