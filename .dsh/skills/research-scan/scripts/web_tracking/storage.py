"""Store web records and freeze dated, deduplicated evidence for screening."""
import json
from collections import defaultdict

from _shared.domain import Window, encode, stable_id
from _shared.storage import Library as SharedLibrary, now
from .domain import canonical_url, language, web_id


def merge_items(previous, current):
    if previous is None:
        return current

    merged = {**previous, 'field_sources': dict(previous['field_sources'])}
    # The first source remains the candidate's primary source. Longer evidence
    # may come from another source, so its provenance must follow the text.
    for field in ('title', 'abstract', 'content_excerpt'):
        old = merged.get(field) or ''
        new = current.get(field) or ''
        if not new or (old and (field == 'title' or len(old) >= len(new))):
            continue
        merged[field] = new
        provenance = current['field_sources'].get(field)
        if provenance:
            merged['field_sources'][field] = provenance
        else:
            merged['field_sources'].pop(field, None)
    if not merged.get('date') and current.get('date'):
        merged.update(date=current['date'], date_basis=current['date_basis'])
    if not merged.get('lang') and current.get('lang'):
        merged['lang'] = current['lang']
    merged['term_hits'] = max(previous['term_hits'], current['term_hits'])
    merged['origins'] = list({encode(origin): origin for origin in
                              [*previous['origins'], *current['origins']]}.values())
    return merged


def collection_stats(jobs, kept):
    return {
        job['source']: {'fetched': job.get('records_fetched', 0),
                        'kept': kept.get(job['source'], 0), 'capped': job.get('capped', False)}
        for job in jobs
    }


def has_gaps(jobs):
    return any(job['status'] in ('failed', 'truncated') or job.get('capped') for job in jobs)


class Library(SharedLibrary):
    def page(self, run_id, job, page):
        with self.transaction():
            for item in page.records:
                node = item.node()
                url = canonical_url(node['url'])
                node.update(url=url, source_id=url)
                payload = encode(node)
                identity = web_id(url) if url else 'missing'
                # Keep distinct observations until their dates, materials, and languages have been checked.
                key = f'{identity}:{stable_id(payload)}'
                self.db.execute(
                    'INSERT OR IGNORE INTO records VALUES (?, ?, ?, ?)', (run_id, job['id'], key, payload),
                )
            status = 'done'
            if not page.saved:
                status = 'failed'
            elif page.issue:
                status = 'truncated'
            self._save_job(run_id, {
                **job, 'status': status, 'pages': job['pages'] + int(page.saved),
                'records_fetched': job.get('records_fetched', 0) + len(page.records),
                'capped': job.get('capped', False) or page.capped, 'issue': page.issue,
                'upstream_total': page.upstream_total,
                'notes': list(dict.fromkeys([*job.get('notes', []), *page.notes])),
            })

    def freeze(self, run_id):
        with self.transaction():
            run = self.run(run_id)
            if run['phase'] != 'collecting':
                return

            jobs = self.jobs(run_id)
            scope = run['plan']['scope']
            window = Window(**run['window'])
            allowed_languages = [language(value) for value in scope.get('languages', [])]
            counts = {'outside_window': 0, 'material_filtered': 0, 'language_filtered': 0}
            nodes, review = {}, []
            stored = eligible = 0
            for row in self.db.execute('SELECT payload FROM records WHERE run_id=? ORDER BY rowid', (run_id,)):
                stored += 1
                node = json.loads(row['payload'])
                if not node['title'] or not node['url']:
                    reason = '缺少标题或有效文章 URL'
                    review.append({**node, 'reason': reason})
                    continue

                in_window = window.contains(node['date'])
                if in_window is False:
                    counts['outside_window'] += 1
                    continue
                if node['material_type'] not in run['materials']:
                    counts['material_filtered'] += 1
                    continue
                lang = language(node['lang'])
                if lang and allowed_languages and not any(
                        lang == wanted or lang.startswith(wanted + '-') for wanted in allowed_languages):
                    counts['language_filtered'] += 1
                    continue
                # An excluded origin must not hide a later eligible record at the same URL.
                eligible += 1
                url = node['url']
                nodes[url] = merge_items(nodes.get(url), node)

            grouped = defaultdict(list)
            unknown_languages = set()
            snapshot_at = now()
            for node in nodes.values():
                if not node['lang']:
                    unknown_languages.add(node['source'])

                node.update(paper_id=web_id(node['url']), date_unknown=window.contains(node['date']) is None,
                            snapshot_at=snapshot_at)
                if node['date_unknown']:
                    review.append({**node, 'reason': '日期无法核实，未按日期窗口排除'})
                grouped[node['source']].append(node)

            candidates, kept = [], {}
            limit = scope.get('max_items_per_source', 20)
            for job in jobs:
                source = job['source']
                items = grouped[source]
                ordered = sorted(items, key=lambda node: (node['term_hits'], node['date'] or ''), reverse=True)
                selected = ordered[:limit]
                kept[source] = len(selected)
                candidates.extend(selected)
                if source in unknown_languages:
                    job['notes'].append('有候选语言未知，未按语言排除')
                if len(ordered) > len(selected):
                    job['notes'].append(f'归并过滤后 {len(ordered)} 条，按上限保留 {len(selected)} 条')
                    job['capped'] = True
                self._save_job(run_id, job)

            self.db.executemany('INSERT INTO candidates VALUES (?, ?, ?)',
                                [(run_id, node['paper_id'], encode(node)) for node in candidates])
            fetched = sum(job.get('records_fetched', 0) for job in jobs)
            run.update(**counts, review=review, frozen_at=snapshot_at, records_fetched=fetched,
                       new_candidates=len(candidates), merged_records=fetched - stored + eligible - len(nodes),
                       per_source=collection_stats(jobs, kept), collection_partial=has_gaps(jobs))
            self.db.execute("UPDATE runs SET payload=?, phase='collected' WHERE id=?", (encode(run), run_id))

    def manifest(self, run_id):
        result = super().manifest(run_id)
        result['collection_partial'] = has_gaps(result['jobs'])
        result.setdefault('per_source', collection_stats(result['jobs'], kept={}))
        return result
