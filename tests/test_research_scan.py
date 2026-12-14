"""Offline integration checks for the portable skill. Run python -m unittest discover -s tests."""
import contextlib
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

import yaml

SKILL = Path(__file__).resolve().parents[1] / '.dsh/skills/research-scan'
sys.path.insert(0, str(SKILL / 'scripts'))
from _shared import cli
from _shared.http import SourceError
from _shared.plan import load_plan, validate_plan
from _shared.probe import _failure, _sample_jobs
from paper_search.domain import Paper
from paper_search.jobs import build_jobs
from paper_search.sources import Page
from paper_search.storage import Library


def paper(sources, start=None, end=None, **options):
    plan = load_plan(SKILL / 'assets/plan-paper.yaml')
    plan['scope'] = dict(sources=sources, **options)
    if start:
        plan['scope'].update({'from': start, 'to': end})
    return plan


class ResearchScan(unittest.TestCase):
    def setUp(self):
        tmp = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(contextlib.chdir(tmp))
        self.enterContext(patch.dict(os.environ, {}, clear=True))
        self.network = self.enterContext(patch('_shared.http.HTTP.request', side_effect=AssertionError))

    def tearDown(self):
        self.network.assert_not_called()

    def run_cli(self, *args, code=0):
        stream = io.StringIO()
        with contextlib.redirect_stdout(stream):
            actual = cli.main(['--json', *args])
        self.assertEqual(actual, code, stream.getvalue())
        self.assertNotIn('private-test-value', stream.getvalue())
        return json.loads(stream.getvalue())

    def test_preflight(self):
        Path('.env').write_text('KAGGLE_USERNAME=private-test-value\nS2_API_KEY=your_semantic_scholar_api_key\n')
        result = self.run_cli('check-config', '--sources', 'cvpr', 'openalex', 'semantic_scholar',
                              'github', 'hf_datasets', 'kaggle_competitions', code=2)
        self.assertEqual(result['missing'], {'openalex': ['OPENALEX_API_KEY'],
                                             'kaggle_competitions': ['KAGGLE_KEY']})
        self.assertEqual(result['next_action'], 'configure_and_stop')
        self.assertEqual(result['ready_sources'], ['cvpr', 'semantic_scholar', 'github_search', 'hf_datasets'])
        self.assertEqual(set(result['optional_missing']), {'semantic_scholar', 'github_search', 'hf_datasets'})
        os.environ['S2_API_KEY'] = 'private-test-value'
        self.assertTrue(self.run_cli('check-config', '--sources', 'semantic_scholar', 'github')['ok'])

    def test_missing_before_network_or_state(self):
        plan = paper(['cvpr', 'openalex', 'semantic_scholar'], '2026-06-01', '2026-06-30')
        Path('plan.yaml').write_text(yaml.safe_dump(plan))
        for cmd in ('collect', 'run', 'probe'):
            result = self.run_cli(cmd, '--plan', 'plan.yaml', code=2)
            self.assertEqual(len(result['missing']), 1)
            self.assertFalse(Path('.research-assistant').exists())
        result = self.run_cli('collect', '--plan', 'plan.yaml', '--omit-source', 'semantic_scholar', code=2)
        self.assertEqual(list(result['missing']), ['openalex'])

    def test_templates(self):
        for path in (SKILL / 'assets').glob('plan-*.yaml'):
            with self.subTest(path=path):
                self.run_cli('plan-check', '--plan', str(path))

    def test_catalog(self):
        sources = self.run_cli('sources')['sources']
        ids = {row['id'] for row in sources}
        self.assertNotIn('aicrowd', ids)
        self.assertTrue(all(row['implemented'] for row in sources))
        caps = self.run_cli('capabilities')
        self.assertTrue(set(caps['conference_years']) <= ids)
        self.assertEqual(caps['conference_dates']['CVPR 2026'], ['2026-06-05', '2026-06-07'])
        for spec in caps['capabilities']:
            self.run_cli('check-config', '--sources', *spec['sources'],
                         code=2 if spec['id'] in ('paper_search', 'competition_search') else 0)

    def checked(self, plan):
        result = validate_plan(plan)
        self.assertTrue(result['ok'], result)
        return result['plan']

    def test_common_dates(self):
        plan = self.checked(paper(['cvpr', 'acl', 'arxiv'], '2026-06-07', '2026-07-05'))
        window, _, jobs = build_jobs(plan)
        self.assertEqual([j.get('edition') for j in jobs], [None, 'CVPR 2026', 'ACL 2026'])
        self.assertTrue(all(j['window'] == vars(window) for j in jobs))
        for scope in (paper(['cvpr'], '2026-06-08', '2026-06-30'), paper(['cvpr']),
                      paper(['cvpr'], '2026-01-01', '2026-12-31', editions=['cvpr2025'])):
            self.assertFalse(validate_plan(scope)['ok'])

    def test_legacy_and_multi_year(self):
        legacy = self.checked(paper(['cvpr'], editions=['cvpr2026']))
        self.assertEqual(build_jobs(legacy)[2][0]['edition'], 'CVPR 2026')
        plan = self.checked(paper(['cvpr'], '2025-01-01', '2026-12-31'))
        self.assertEqual(len(list(_sample_jobs(plan, build_jobs))), 2)

    def test_year_only_review(self):
        for end, accepted in [('2025-01-31', 0), ('2025-12-31', 1)]:
            plan = self.checked(paper(['acl'], '2025-01-01', end))
            window, dims, jobs = build_jobs(plan)
            library = Library(Path(end))
            self.addCleanup(library.close)
            run_id = library.start(window, dims, jobs, plan=plan)
            record = Paper('Memory', ['Test'], 'test', None, 'conference:edition_year',
                           'proceedings-article', 'ACL 2025', 'https://example.org/', 'acl', '1', edition_year=2025)
            library.page(run_id, jobs[0], Page([record]))
            library.freeze(run_id)
            self.assertEqual(len(library.candidates(run_id)), accepted)
            self.assertEqual(len(library.run(run_id)['review']), 1 - accepted)
            self.assertEqual(library.run(run_id)['editions'], ['acl2025'])

    def test_resume_missing(self):
        plan = self.checked(paper(['openalex'], '2026-01-01', '2026-01-31'))
        library = Library(Path('.research-assistant'))
        run_id = library.start(*build_jobs(plan), plan=plan)
        library.close()
        self.assertEqual(self.run_cli('resume', run_id, code=2)['missing'], {'openalex': ['OPENALEX_API_KEY']})

    def test_anonymous_semantic_scholar(self):
        plan = self.checked(paper(['semantic_scholar'], '2026-01-01', '2026-01-31'))
        source = cli.Sources()
        with patch.object(source.http, 'json', return_value={'data': [], 'total': 0}) as fetch:
            self.assertEqual(source.fetch(build_jobs(plan)[2][0]).records, [])
            self.assertIsNone(fetch.call_args.kwargs['headers'])

    def test_auth_not_dead(self):
        for code in (401, 403):
            self.assertEqual(_failure(SourceError('denied', status=code)), (code, 'access_denied'))
