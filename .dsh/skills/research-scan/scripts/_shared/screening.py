"""Check DSH-supplied judgments against frozen records. Never calls a model."""
from __future__ import annotations

from .capabilities import capability

DEFAULT_EVIDENCE_FIELDS = ('title', 'abstract', 'content_excerpt')


def evidence_location(paper, evidence, *, capability_id=None):
    if not isinstance(evidence, str) or not evidence.strip():
        return None
    spec = capability(capability_id)
    fields = spec.evidence_fields if spec else DEFAULT_EVIDENCE_FIELDS
    origins = paper.get('field_sources')
    for field in fields:
        if isinstance(origins, dict) and field not in origins:
            continue
        text = paper.get(field)
        if isinstance(text, str) and evidence in text:
            origin = (origins or {}).get(field) or {}
            return {'evidence_field': field, 'evidence_source': origin.get('source') or paper.get('source'),
                    'evidence_url': origin.get('url') or paper.get('url')}
    return None


def check_results(rows, candidates, config, *, capability_id=None):
    errors, accepted, failed = [], {}, {}
    indexed = {paper['paper_id']: paper for paper in candidates}
    ids = {dim['id'] for dim in config['dimensions']}

    def error(path, message, paper_id=None):
        errors.append({'code': 'invalid_result', 'path': path, 'message': message})
        if paper_id in indexed:
            failed[paper_id] = message

    if not isinstance(rows, list):
        error('results', 'results 须为筛选结果数组')
        return {'accepted': {}, 'failed': {}, 'errors': errors}
    seen = set()
    for i, row in enumerate(rows):
        path = f'results[{i}]'
        if not isinstance(row, dict):
            error(path, '每条结果须为对象')
            continue
        paper_id = row.get('paper_id')
        if not isinstance(paper_id, str) or paper_id not in indexed:
            error(path + '.paper_id', 'paper_id 不属于本次冻结候选')
            continue
        if paper_id in seen:
            accepted.pop(paper_id, None)
            error(path + '.paper_id', '同一批结果中 paper_id 不能重复', paper_id)
            continue
        seen.add(paper_id)
        before = len(errors)
        for key in row:
            if key not in {'paper_id', 'matches', 'duplicate_of', 'note'}:
                error(f'{path}.{key}', '未知筛选字段', paper_id)
        matches = row.get('matches')
        if not isinstance(matches, list):
            error(path + '.matches', 'matches 须为数组；零命中使用 []', paper_id)
            continue
        duplicate = row.get('duplicate_of')
        if duplicate is not None and (not isinstance(duplicate, str) or not duplicate.strip() or len(duplicate) > 2000):
            error(path + '.duplicate_of', 'duplicate_of 须为已有资料的非空路径或标识符', paper_id)
        if duplicate is not None and matches:
            error(path + '.matches', '标记为已有资料的重复项时 matches 必须为 []', paper_id)
        note = row.get('note')
        if note is not None and (not isinstance(note, str) or not note.strip() or len(note) > 500):
            error(path + '.note', 'note 须为 1–500 字符的说明', paper_id)
        validated, dimensions_seen = [], set()
        for j, match in enumerate(matches):
            location_path = f'{path}.matches[{j}]'
            if not isinstance(match, dict):
                error(location_path, '命中须为对象', paper_id)
                continue
            if set(match).difference({'dimension_id', 'reason', 'evidence'}):
                error(location_path, '命中只接受 dimension_id/reason/evidence；来源字段由程序回填', paper_id)
            dim = match.get('dimension_id')
            if not isinstance(dim, str) or dim not in ids or dim in dimensions_seen:
                error(location_path + '.dimension_id', '维度须属于冻结 plan 且不能重复', paper_id)
            else:
                dimensions_seen.add(dim)
            reason = match.get('reason')
            if not isinstance(reason, str) or not reason.strip() or len(reason) > 500:
                error(location_path + '.reason', 'reason 须为 1–500 字符的判断理由', paper_id)
            evidence = match.get('evidence')
            valid_quote = isinstance(evidence, str) and 0 < len(evidence) <= 240 and '...' not in evidence and '…' not in evidence
            location = evidence_location(indexed[paper_id], evidence, capability_id=capability_id) if valid_quote else None
            if location is None:
                error(location_path + '.evidence', '证据须为题名、摘要或 content_excerpt 中连续逐字原文，不能拼接、省略或翻译，最多 240 字符', paper_id)
            else:
                validated.append({'dimension_id': dim, 'reason': reason, 'evidence': evidence, **location})
        if len(errors) == before:
            accepted[paper_id] = {'matches': validated, 'selected': bool(validated)}
            if duplicate is not None:
                accepted[paper_id]['duplicate_of'] = duplicate
            if note is not None:
                accepted[paper_id]['note'] = note
    return {'accepted': accepted, 'failed': failed, 'errors': errors}


def validate(rows, candidates, config):
    """Compatibility helper for deterministic source/provenance integrations."""
    return {identifier: row['matches'] for identifier, row in check_results(rows, candidates, config)['accepted'].items()}
