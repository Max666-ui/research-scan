"""Validate a report against frozen candidates and accepted screening results."""
from __future__ import annotations

import re
from pathlib import Path


REQUIRED_SECTIONS = ('原需求', '检索口径', '维度与范围', '假设', '结果', '缺口', '复现路径')
RUN_FILES = ('plan.yaml', 'queries.json', 'manifest.json', 'candidates.jsonl', 'screening.jsonl', 'review.jsonl')

_H2 = re.compile(r'^ {0,3}##(?!#)[ \t]*(\S.*?)(?:[ \t]+#+)?[ \t]*$')
_SECTION_NUMBER = re.compile(r'^(?:\d+|[一二三四五六七八九十]+)[.、][ \t]*')
_FENCE = re.compile(r'^ {0,3}(`{3,}|~{3,})(.*)$')
_COMMENT = re.compile(r'<!--.*?-->', re.DOTALL)
_COVERAGE = re.compile(r'^[ \t]*(?:[-*+][ \t]+)?证据覆盖[ \t]*[：:][ \t]*(\d+)[ \t]*/[ \t]*(\d+)[ \t]*$', re.M)
_DUPLICATES = re.compile(r'重复项[ \t]*[：:][ \t]*(\d+)[ \t]*条')
_PLACEHOLDER = re.compile(r'<(?!https?://)[^<>\n]*>|\bTODO\b|待填写?|待补充', re.IGNORECASE)
_NO_GAP = re.compile(r'(?:(?:本次|本轮|当前)(?:采集|检索)?\s*)?(?:无|没有|未见)(?:实际|明显|已知)?(?:缺口)?|0(?:\s*条)?')
_TOKEN_END = r"""(?=$|[\s`"'<>(),;:\[\]，。；：、（）【】”’]|\.(?=$|\s))"""


def _issue(code, path, message):
    return {'code': code, 'path': path, 'message': message}


def _structure(text):
    """Read H2 sections and declaration lines outside fenced code blocks."""
    fence = None
    lines = []
    for line in text.splitlines():
        marker = _FENCE.match(line)
        if fence:
            if marker and marker[1][0] == fence[0] and len(marker[1]) >= len(fence) and not marker[2].strip():
                fence = None
            continue
        if marker:
            fence = marker[1]
            continue
        lines.append(line)

    structure = _COMMENT.sub('', '\n'.join(lines))
    sections = {}
    current = None
    for line in structure.splitlines():
        heading = _H2.match(line)
        if heading:
            current = _SECTION_NUMBER.sub('', heading[1]).strip()
            sections.setdefault(current, [])
        elif current is not None:
            sections[current].append(line)
    return sections, structure


def _contains_token(text, token, *, directory=False):
    # A file beginning with this name, or a child of this directory, is not the requested path.
    suffix = '/?' if directory else ''
    return re.search(r'(?<![\w./~%+-])' + re.escape(str(token)) + suffix + _TOKEN_END, text) is not None


def _selected_checks(text, rows, candidates):
    errors, warnings = [], []
    for row in rows:
        paper_id = row['paper_id']
        path = f'#结果/{paper_id}'
        candidate = candidates.get(paper_id, {})
        title = candidate.get('title')
        url = candidate.get('url')
        if not title or title not in text:
            errors.append(_issue('missing_title', path, f'缺少候选 {paper_id} 的题名'))
        if not url or not _contains_token(text, url):
            errors.append(_issue('missing_url', path, f'缺少候选 {paper_id} 的 URL'))
        if paper_id not in text:
            warnings.append(_issue('missing_paper_id', path, f'报告中未列出候选 ID {paper_id}'))
    return errors, warnings


def _evidence_checks(text, declarations, rows):
    errors = []
    total = present = 0
    for row in rows:
        paper_id = row['paper_id']
        for match in row.get('matches', []):
            total += 1
            quote = match.get('evidence')
            if quote and quote in text:
                present += 1
            else:
                field = match.get('evidence_field') or 'evidence'
                errors.append(_issue('missing_evidence', f'#结果/{paper_id}', f'缺少候选 {paper_id} 的 {field} 逐字证据'))

    claims = [(int(pair[0]), int(pair[1])) for pair in _COVERAGE.findall(declarations)]
    if not claims:
        errors.append(_issue('missing_evidence_coverage', '#结果', f'缺少「证据覆盖：{present}/{total}」一行'))
    elif any(claim != (present, total) for claim in claims):
        errors.append(_issue('evidence_coverage_mismatch', '#结果', f'证据覆盖与实测 {present}/{total} 不一致'))
    return {'selected': len(rows), 'evidence_present': present, 'evidence_total': total}, errors


def _duplicate_checks(text, declarations, rows, count):
    errors = []
    claims = [int(value) for value in _DUPLICATES.findall(declarations)]
    if not count and not claims:
        errors.append(_issue('missing_duplicate_count', '#重复项', '缺少「重复项：0 条」'))
    if any(claim != count for claim in claims):
        errors.append(_issue('duplicate_count_mismatch', '#重复项', f'重复项数量须与筛选结果一致（{count} 条）'))
    if count:
        for duplicate in dict.fromkeys(row.get('duplicate_of') for row in rows):
            if duplicate and not _contains_token(text, duplicate):
                errors.append(_issue('missing_duplicate', '#重复项', f'缺少重复项路径或标识 {duplicate}'))
    return errors


def _gap_checks(lines, manifest):
    cleaned = _PLACEHOLDER.sub('', '\n'.join(lines))
    details = [line.strip(' \t*-+>#_`【】[]:：！!。.;；、|') for line in cleaned.splitlines()]
    details = [line for line in details if line]
    if not details:
        return [_issue('missing_gap', '#缺口', '缺口章节为空或只有模板占位符')], []

    text = '\n'.join(details)
    partial = manifest.get('collection_partial') or any(job.get('issue') for job in manifest.get('jobs', []))
    review = manifest.get('review')
    omitted = manifest.get('omitted_sources') or ()
    errors, warnings = [], []
    if partial and not re.search(r'部分|失败|截断|缺口', '\n'.join(line for line in details if not _NO_GAP.fullmatch(line))):
        errors.append(_issue('partial_gap_undisclosed', '#缺口', '应披露部分采集、来源失败或截断缺口'))
    if review and not re.search(r'复核|review|待核验', text, re.IGNORECASE):
        errors.append(_issue('review_gap_undisclosed', '#缺口', '应披露待复核记录'))
    for source in omitted:
        if not re.search(rf'(?<![A-Za-z0-9_-]){re.escape(source)}(?![A-Za-z0-9_-])', text):
            errors.append(_issue('omitted_source_undisclosed', '#缺口', f'未披露省略的来源 {source}'))
    if not any((partial, review, omitted)) and '无' not in text and '0' not in text:
        warnings.append(_issue('no_gap_unspecified', '#缺口', '本次未记录覆盖缺口，可明确写「无」'))
    return errors, warnings


def _path_checks(text, run_id, run_dir):
    errors = []
    if not _contains_token(text, run_id):
        errors.append(_issue('missing_run_id', '#复现路径', f'缺少 run_id {run_id}'))
    if not _contains_token(text, run_dir, directory=True):
        errors.append(_issue('missing_path', '#复现路径', f'缺少 run 目录绝对路径 {run_dir}'))
    for filename in RUN_FILES:
        path = run_dir / filename
        if not _contains_token(text, path):
            errors.append(_issue('missing_path', '#复现路径', f'缺少 {filename} 的绝对路径 {path}'))
    return errors


def lint_report(library, run_id, report):
    report_path = Path(report).expanduser().resolve()
    base = {'ok': False, 'command': 'report-lint', 'run_id': run_id, 'report': str(report_path), 'checks': [],
            'coverage': {'selected': 0, 'evidence_present': 0, 'evidence_total': 0}, 'errors': [], 'warnings': []}
    if library.run(run_id)['phase'] != 'complete':
        base['errors'] = [_issue('run_not_complete', 'run_id', '筛选未完成，请先用 screen 补齐 pending 或 failed 判断')]
        return base
    try:
        text = report_path.read_bytes().decode('utf-8-sig')
    except (OSError, UnicodeError):
        base['errors'] = [_issue('report_unreadable', 'report', '无法读取报告，请确认文件存在且为 UTF-8')]
        return base

    sections, declarations = _structure(text)
    rows = library.screen_rows(run_id)
    selected = [row for row in rows if row['status'] == 'done' and row.get('selected')]
    candidates = {candidate['paper_id']: candidate for candidate in library.candidates(run_id)}
    selected_errors, selected_warnings = _selected_checks(text, selected, candidates)
    coverage, evidence_errors = _evidence_checks(text, declarations, selected)
    gap_errors, gap_warnings = _gap_checks(sections.get('缺口', []), library.manifest(run_id))

    checks = {
        'sections': [_issue('missing_section', f'#{title}', '缺少章节')
                     for title in REQUIRED_SECTIONS if title not in sections],
        'selected': selected_errors,
        'evidence': evidence_errors,
        'duplicates': _duplicate_checks(text, declarations, rows, library.counts(run_id)['duplicates']),
        'gaps': gap_errors,
        'paths': _path_checks(text, run_id, library.output_path(run_id).absolute()),
    }
    errors = [error for group in checks.values() for error in group]
    return {**base, 'ok': not errors, 'coverage': coverage, 'errors': errors,
            'warnings': selected_warnings + gap_warnings,
            'checks': [{'name': name, 'ok': not group} for name, group in checks.items()]}
