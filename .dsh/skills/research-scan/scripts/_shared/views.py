"""Read-only views of frozen candidates and optional JSONL output."""
from __future__ import annotations

import json
import re
from pathlib import Path

from .domain import compact, encode
from .runtime import atomic


def _brief(candidate, max_chars):
    summary = ''
    for key in ('abstract', 'content_excerpt', 'description', 'title'):
        value = candidate.get(key)
        if isinstance(value, str) and (summary := compact(value)):
            break
    heat = {key: candidate[key] for key in ('stars', 'downloads', 'likes', 'upvotes', 'votes')
            if type(candidate.get(key)) in (int, float)}
    return {
        **{key: candidate.get(key) for key in ('paper_id', 'title', 'source', 'material_type', 'date', 'url')},
        'summary': summary[:max_chars],
        'heat': heat or None,
    }


def _not_frozen(result):
    return {
        **result, 'ok': False,
        'errors': [{'code': 'candidates_not_frozen', 'path': 'run_id', 'message': '候选尚未冻结'}],
    }


def _deliver(library, result, candidates, out):
    result['count'] = len(candidates)
    if out is None:
        result['candidates'] = candidates
        return result
    target = Path(out).expanduser().resolve()
    roots = (library.root.resolve(), (Path.cwd() / '.research-assistant').resolve())
    run_dir = library.output_path(result['run_id']).resolve()
    directories = (*roots, run_dir, *((root / 'runs').resolve() for root in roots))
    databases = {(root / 'library.sqlite3').resolve() for root in roots}
    if target in databases or any(target.is_relative_to(directory) for directory in directories):
        raise ValueError('--out 必须位于研究状态目录之外')
    atomic(target, ''.join(encode(candidate) + '\n' for candidate in candidates))
    result['path'] = str(target)
    return result


def export_view(library, run_id, *, view='brief', out=None, max_chars=300):
    if view not in ('brief', 'full'):
        raise ValueError('--view 须为 brief 或 full')
    if type(max_chars) is not int or not 80 <= max_chars <= 1000:
        raise ValueError('--max-chars 须为 80–1000 的整数')
    result = {'ok': True, 'command': 'export', 'view': view, 'run_id': run_id}
    if library.run(run_id)['phase'] == 'collecting':
        return _not_frozen(result)
    candidates = library.candidates(run_id)
    if view == 'brief':
        result['max_chars'] = max_chars
        candidates = [_brief(candidate, max_chars) for candidate in candidates]
    return _deliver(library, result, candidates, out)


def _load_ids(path):
    content = Path(path).expanduser().read_text(encoding='utf-8-sig').strip()
    lines = [line.strip() for line in content.splitlines() if line.strip()]
    try:
        if content.startswith('['):
            values = json.loads(content)
        elif any(line.startswith(('[', '{', '"')) for line in lines):
            values = [json.loads(line) for line in lines]
        else:
            values = re.findall(r'[^\s,]+', content)
    except json.JSONDecodeError:
        raise ValueError('--ids 中的 JSON 数组或 JSONL 格式无效') from None

    ids = []
    for index, value in enumerate(values):
        if isinstance(value, dict):
            value = value.get('paper_id', value.get('id'))
        if not isinstance(value, str) or not value.strip():
            raise ValueError(f'ids[{index}] 须为非空候选 ID')
        ids.append(value.strip())
    return list(dict.fromkeys(ids))


def shortlist(library, run_id, *, ids, out=None):
    result = {'ok': True, 'command': 'shortlist', 'run_id': run_id, 'missing': [], 'errors': []}
    if library.run(run_id)['phase'] == 'collecting':
        return _not_frozen(result)
    requested = _load_ids(ids)
    by_id = {candidate['paper_id']: candidate for candidate in library.candidates(run_id)}
    candidates = []
    for index, paper_id in enumerate(requested):
        if paper_id in by_id:
            candidates.append(by_id[paper_id])
        else:
            result['missing'].append(paper_id)
            result['errors'].append({'code': 'unknown_candidate', 'path': f'ids[{index}]',
                                     'message': '候选不在本次 run 中'})
    result['ok'] = not result['missing']
    return _deliver(library, result, candidates, out)
