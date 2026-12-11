"""Regressions reproduced from the signal recipe reviews."""

import json
import unittest

from test_score import SKILL, TYPED, run, score


class ReviewRegressions(unittest.TestCase):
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
