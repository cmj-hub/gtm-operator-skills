"""Regressions reproduced from the signal recipe reviews."""

import json
import unittest

from test_score import SKILL, TYPED, run, score


class ReviewRegressions(unittest.TestCase):
    def test_hostname_case_does_not_create_separate_postings(self):
        obj = dict(TYPED['hiring_surge'], count=3)
        postings = [dict(url=f'https://{host}/jobs/1', date=obj['date'])
                    for host in ('careers.example', 'CAREERS.example', 'Careers.example')]
        for output in ([], ['--json']):
            with self.subTest(output=output):
                result = score(dict(obj, postings=postings), *output)
                self.assertEqual(result.returncode, 1, result.stdout)
                self.assertIn('but only 1 of the listed postings', result.stdout)

    def test_conflicting_posting_dates_refuse_in_either_order(self):
        obj = dict(TYPED['hiring_surge'], count=3)
        postings = [dict(url=f'https://careers.example/jobs/{i}', date=obj['date'])
                    for i in range(3)]
        for suffix in ('', '#details'):
            for host in ('careers.example', 'CAREERS.example'):
                for older in ('2026-01-01', '2026-08-01', '2026-10-05'):
                    duplicate = dict(url=f'https://{host}/jobs/0{suffix}', date=older)
                    for output in ([], ['--json']):
                        results = []
                        for entries in ([duplicate] + postings, postings + [duplicate]):
                            with self.subTest(suffix=suffix, host=host, older=older,
                                              output=output, duplicate_first=entries[0] == duplicate):
                                result = score(dict(obj, postings=entries), *output)
                                results.append(result.stdout)
                                self.assertEqual(result.returncode, 1, result.stdout)
                                self.assertIn('conflicting dates', result.stdout)
                                self.assertNotIn('Traceback', result.stdout + result.stderr)
                                self.assertEqual(result.stderr, '')
                                if not output:
                                    self.assertIn(' → ', result.stdout)
                                    self.assertTrue(result.stdout.splitlines()[-1].startswith('Next:'))
                        self.assertEqual(results[0], results[1])

    def test_same_date_duplicate_variants_still_pass(self):
        obj = TYPED['hiring_surge']
        duplicate = dict(obj['postings'][0],
                         url=obj['postings'][0]['url'].replace('careers.', 'CAREERS.') + '#details')
        result = score(dict(obj, postings=obj['postings'] + [duplicate]), '--json')
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertEqual(json.loads(result.stdout)['fields']['postings_counted'], 4)

    def test_posting_paths_and_queries_keep_their_case(self):
        obj = dict(TYPED['hiring_surge'], count=3)
        postings = [dict(url='https://careers.example' + path, date=obj['date'])
                    for path in ('/Jobs/1?role=A', '/jobs/1?role=A', '/jobs/1?role=a')]
        result = score(dict(obj, postings=postings), '--json')
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertEqual(json.loads(result.stdout)['fields']['postings_counted'], 3)

    def test_surge_date_cannot_hide_stale_postings(self):
        obj = TYPED['hiring_surge']
        postings = [dict(p, date='2026-07-20') for p in obj['postings']]
        result = score(dict(obj, date='2026-10-08', window_days=90, postings=postings))
        self.assertEqual(result.returncode, 1)
        self.assertIn('newest counted posting', result.stdout)
        stale = score(dict(obj, date='2026-07-20', window_days=90, postings=postings))
        self.assertEqual(stale.returncode, 1)
        self.assertIn('older than 30 days', stale.stdout)
        relaxed = score(dict(obj, date='2026-07-20', window_days=90,
                             postings=postings, max_age_days=90))
        self.assertEqual(relaxed.returncode, 0, relaxed.stdout)

    def test_surge_date_matches_newest_posting_inside_window(self):
        obj = TYPED['hiring_surge']
        for when in ('2026-10-05', '2026-10-08'):
            with self.subTest(date=when):
                result = score(dict(obj, date=when))
                self.assertEqual(result.returncode, 1)
                self.assertIn('newest counted posting', result.stdout)
        postings = obj['postings'] + [dict(obj['postings'][0],
                                         url='https://a.example/future', date='2026-10-09')]
        self.assertEqual(score(dict(obj, postings=postings)).returncode, 0)

    def test_fragments_do_not_create_separate_postings(self):
        obj = TYPED['hiring_surge']
        postings = [dict(obj['postings'][-1],
                         url='https://careers.a.example/jobs/1#' + str(i))
                    for i in range(4)]
        result = score(dict(obj, postings=postings))
        self.assertEqual(result.returncode, 1)
        self.assertIn('but only 1 of the listed postings', result.stdout)

    def test_malformed_base_and_posting_urls_are_sanitized(self):
        canary = 'REVIEW_CANARY'
        for url in ('https://[' + canary + '.example]/job',
                    'https://[' + canary + '.example/job',
                    'https://' + canary + '.example\uff0fprivate-path'):
            for location in ('base', 'posting'):
                for output in ([], ['--json']):
                    with self.subTest(url=url, location=location, output=output):
                        obj = dict(TYPED['hiring_surge'])
                        if location == 'base':
                            obj['url'] = url
                        else:
                            obj['postings'] = [dict(p) for p in obj['postings']]
                            obj['postings'][0]['url'] = url
                        result = score(obj, *output)
                        self.assertEqual(result.returncode, 1)
                        self.assertNotIn(canary, result.stdout + result.stderr)
                        self.assertNotIn('Traceback', result.stdout + result.stderr)
                        self.assertEqual(result.stderr, '')
                        if not output:
                            self.assertTrue(result.stdout.splitlines()[-1].startswith('Next:'))
                            self.assertIn(' → ', result.stdout)

    def test_untyped_json_keeps_original_keys(self):
        keys = {'ok', 'verdict', 'reasons', 'event', 'url', 'date', 'company',
                'age_days', 'as_of', 'fixes', 'next'}
        obj = TYPED['funding']
        for changes in ({}, {'url': ''}, {'type': None}):
            with self.subTest(changes=changes):
                untyped = {k: v for k, v in obj.items() if k != 'type'}
                payload = json.loads(score(dict(untyped, **changes), '--json').stdout)
                self.assertEqual(set(payload), keys)

    def test_huge_json_integer_is_sanitized_bad_input(self):
        result = run(['--stdin'], stdin='{"canary":"REVIEW_CANARY", "n":' + '9' * 5000 + '}')
        self.assertEqual(result.returncode, 2)
        self.assertIn('invalid JSON', result.stderr)
        self.assertNotIn('REVIEW_CANARY', result.stdout + result.stderr)
        self.assertNotIn('Traceback', result.stdout + result.stderr)

    def test_shared_date_rule_allows_technology_observation(self):
        text = (SKILL / 'references' / 'recipes.md').read_text()
        shared = text.split('## Rules every recipe shares', 1)[1].split('\n## ', 1)[0]
        self.assertIn('Exception: `technology`', shared)
        self.assertIn('observation date', shared)

    def test_customer_sources_exclude_customer_owned_announcements(self):
        text = (SKILL / 'references' / 'recipes.md').read_text()
        section = text.split('## customer_mention', 1)[1].split('\n## ', 1)[0]
        sources = next(line for line in section.splitlines() if line.startswith('- **Where it appears:**'))
        self.assertNotIn("a customer's own announcement", sources)
        self.assertIn("prospect's own", sources)
