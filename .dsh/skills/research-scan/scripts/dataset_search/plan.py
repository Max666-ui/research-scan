"""Dataset-only scope checks; no network, credentials or state writes."""
MODALITIES = {'text', 'image', 'audio', 'video', 'tabular', 'multimodal'}


def validate_scope(plan, scope, strings, issue):
    if isinstance(scope.get('sources'), list) and 'papers_with_code' in scope['sources']:
        issue('scope.sources', 'Papers with Code 的 API 已 302 到 HF Papers，不能再作为数据集来源；请改用 huggingface/kaggle/openml', 'source_unavailable')
    for key in ('tasks', 'licenses', 'languages'):
        strings(scope, key, 'scope.' + key, limit=10, length=100)
    modalities = strings(scope, 'modalities', 'scope.modalities', limit=6)
    if set(modalities).difference(MODALITIES):
        issue('scope.modalities', '仅允许 text/image/audio/video/tabular/multimodal')
    for key, low, high, default in (('max_results_per_source', 1, 100, 30), ('enrich_top_per_source', 0, 30, 10)):
        value = scope.get(key, default)
        if type(value) is not int or not low <= value <= high:
            issue('scope.' + key, f'{key} 须为 {low}–{high} 的整数')
    if scope.get('sort', 'relevance') not in ('relevance', 'popular', 'updated'):
        issue('scope.sort', 'sort 须为 relevance/popular/updated')
    if scope.get('include_benchmarks', True) is False and isinstance(plan.get('materials'), list) and 'benchmark' in plan['materials']:
        issue('scope.include_benchmarks', 'materials 含 benchmark 时不能排除 benchmark')
    tracking = plan.get('tracking')
    if isinstance(tracking, dict) and tracking.get('enabled') is True:
        issue('tracking.enabled', '状态化数据集追踪尚未接入；请使用 enabled: false', 'not_implemented')
