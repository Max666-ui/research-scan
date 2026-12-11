"""Mode-specific GitHub plan validation, without I/O or state writes."""
import re
from datetime import date, datetime
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from .domain import DEFAULT_SEARCH_IN, DISCOVER_FIELDS, render_query, resolved_scope


def validate_scope(plan, scope, dims, strings, issue, warn):
    mode = scope.get('mode')
    if mode not in ('discover', 'watch'):
        issue('scope.mode', 'mode 须为 discover 或 watch')
        return
    expected = ['repository'] if mode == 'discover' else ['project_update']
    if plan.get('materials') != expected:
        issue('materials', f'{mode} 模式 materials 必须为 {expected}')
    forbidden = ('repos', 'events', 'include_prereleases') if mode == 'discover' else DISCOVER_FIELDS
    for key in forbidden:
        if key in scope:
            issue('scope.' + key, f'{mode} 模式不支持此字段')
    if mode == 'watch':
        repos = strings(scope, 'repos', 'scope.repos', required=True)
        for i, repo in enumerate(repos):
            if not re.fullmatch(r'[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+', repo):
                issue(f'scope.repos[{i}]', '仓库必须为 owner/repo')
        events = strings(scope, 'events', 'scope.events', required=True)
        if set(events).difference({'release', 'tag', 'commit', 'pull_request', 'issue'}):
            issue('scope.events', '存在未支持的事件类型')
        return
    for key, low, high, default in (('min_stars', 0, None, None), ('max_results', 1, 1000, 100),
                                    ('enrich_top', 0, 50, 15)):
        value = scope.get(key, default)
        if type(value) is not int or value < low or (high is not None and value > high):
            issue('scope.' + key, f'{key} 须为 {low}–{high if high is not None else "不限"} 的整数')
    for key in ('include_archived', 'include_forks', 'include_readme', 'include_releases'):
        if key in scope and type(scope[key]) is not bool:
            issue('scope.' + key, '必须为布尔值')
    languages = strings(scope, 'languages', 'scope.languages', limit=10, length=80)
    if any(not re.fullmatch(r'[\w#+. -]+', value) for value in languages):
        issue('scope.languages', '语言不能包含查询运算符或控制字符')
    topics = strings(scope, 'topics', 'scope.topics', limit=10, length=50)
    if any(not re.fullmatch(r'[a-z0-9][a-z0-9-]*', topic) for topic in topics):
        issue('scope.topics', 'topic 须为小写英文、数字或短横线')
    fields = strings(scope, 'search_in', 'scope.search_in', required=True, limit=4) if 'search_in' in scope else DEFAULT_SEARCH_IN
    if set(fields).difference(DEFAULT_SEARCH_IN + ['readme']):
        issue('scope.search_in', '仅允许 name/description/topics/readme')
    if 'readme' in fields:
        warn('scope.search_in', 'README 全文检索噪声较大，需要 DSH 逐条语义筛选')
    if scope.get('sort', 'stars') not in ('stars', 'forks', 'updated'):
        issue('scope.sort', 'sort 须为 stars/forks/updated')
    try:
        today = datetime.now(ZoneInfo(scope.get('timezone', 'Asia/Shanghai'))).date()
    except (TypeError, ValueError, ZoneInfoNotFoundError):
        return  # Shared validation reports timezone errors.
    valid_dates = True
    for prefix in ('pushed', 'created'):
        relative, absolute = prefix + '_within_days', prefix + '_after'
        days, raw = scope.get(relative), scope.get(absolute)
        if days is not None and raw is not None:
            issue('scope.' + absolute, f'{absolute} 与 {relative} 不能同时提供')
            valid_dates = False
        if prefix == 'pushed' and days is None and raw is None:
            issue('scope.pushed_within_days', '须显式提供 pushed_within_days 或 pushed_after')
            valid_dates = False
        if days is not None and (type(days) is not int or not 1 <= days <= 365000):
            issue('scope.' + relative, '须为 1–365000 的整数天数')
            valid_dates = False
        if raw is not None:
            try:
                if not isinstance(raw, str) or not re.fullmatch(r'\d{4}-\d{2}-\d{2}', raw):
                    raise ValueError
                if date.fromisoformat(raw) > today:
                    raise ValueError
            except ValueError:
                issue('scope.' + absolute, '须为有效 YYYY-MM-DD 且不得晚于当前快照日期')
                valid_dates = False
    if valid_dates and type(scope.get('min_stars')) is int:
        resolved = resolved_scope(scope, today)
        for i, dim in enumerate(dims):
            terms = dim.get('terms') if isinstance(dim, dict) else None
            if not isinstance(terms, list) or not all(isinstance(t, str) for t in terms):
                continue
            if len(terms) > 6:
                issue(f'dimensions[{i}].terms', 'GitHub 最多支持 5 个 OR 运算符，每维度最多 6 个检索短语')
            for language in languages or [None]:
                if len(render_query(terms, {**resolved, 'search_in': fields, 'topics': topics}, language)) > 256:
                    issue(f'dimensions[{i}].terms', 'GitHub 查询超过 256 字符，请减少短语或范围条件')
                    break
