"""Regressions for PR #50 review passes A/B."""
import json
import unittest

from test_experiment import card, exp, run, WORKED


class Review50(unittest.TestCase):
    def test_concentrated_posteriors_match_reference(self):
        # Independent reference: scipy.integrate.quad over standardized beta
        # support with scipy.special.betaincc (reference generation in report).
        cases = [(10_000_000, 200_000, 10_000_000, 400_000, 1.0),
                 (10_000_000, 200_000, 10_000_000, 300_000, 0.4998436171385667),
                 (10_000_000, 200_000, 10_000_000, 299_000, 0.120956750756574),
                 (1_000_000, 1000, 1_000_000, 1500, 0.4978268848973166),
                 (500, 10, 500, 18, 0.65931202580813),
                 (4000, 80, 4000, 81, 0.005833359451945234),
                 (10_000_000, 0, 10_000_000, 1, 0.6400000057576712),
                 (10_000_000, 9_999_999, 10_000_000, 10_000_000, 0.0)]
        for nb, kb, nv, kv, expected in cases:
            self.assertAlmostEqual(exp.probability(nb, kb, nv, kv), expected, delta=1e-6)
        self.assertEqual(exp.decide(10_000_000, 200_000, 10_000_000, 400_000), 'variant wins')
        result = exp.check(card(type='offer', changes=['offer'], conclusion='variant wins',
                                baseline={'sent': 10_000_000, 'positive_replies': 200_000},
                                variant={'sent': 10_000_000, 'positive_replies': 400_000}))
        self.assertTrue(result['ok'], result['reasons'])
        with self.assertRaises(RuntimeError):
            exp.probability(10**12, 2*10**10, 10**12, 4*10**10)

    def test_unrepresentable_or_unsupported_sample_size_is_bad_input(self):
        for values in [dict(lift=1e-20), dict(baseline_rate=1e-200),
                       dict(baseline_rate=1e-100), dict(lift=1e-8)]:
            result = run(['--stdin'], json.dumps(card(**values)))
            self.assertEqual(result.returncode, 2, result.stderr)
            self.assertNotIn('Traceback', result.stderr)

    def test_oversized_json_integers_are_bad_input(self):
        for values in [dict(baseline_rate=10**400), dict(lift=10**400)]:
            result = run(['--stdin'], json.dumps(card(**values)))
            self.assertEqual(result.returncode, 2, result.stderr)
            self.assertNotIn('Traceback', result.stderr)

    def test_drop_is_not_control_superiority_and_ignores_observed_direction(self):
        for positives in (79, 80, 81):
            result = exp.check(card(conclusion='drop variant / retain control',
                                    baseline={'sent': 4000, 'positive_replies': 80},
                                    variant={'sent': 4000, 'positive_replies': positives}))
            self.assertTrue(result['ok'], result['reasons'])
            self.assertEqual(result['suggested_call'], 'drop variant / retain control')
        result = run(['--stdin'], json.dumps(card(conclusion='baseline wins')))
        self.assertEqual(result.returncode, 2)

    def test_honest_interim_status_passes_but_winner_does_not(self):
        for conclusion in ('no call yet', 'inconclusive'):
            result = exp.check(card(conclusion=conclusion, **WORKED))
            self.assertTrue(result['ok'], result['reasons'])
            self.assertEqual(result['stage'], 'running')
            self.assertEqual(result['suggested_call'], 'no call yet')
        result = exp.check(card(conclusion='variant wins', **WORKED))
        self.assertTrue(any(r.startswith('concluded early') for r in result['reasons']))


class TeachingContract(unittest.TestCase):
    def test_tweak_request_routes_to_structural_test_while_pooling_is_off(self):
        from test_experiment import ROOT
        doc = (ROOT / 'skills/cold-email/modes/test.md').read_text()
        self.assertIn('Copy tweaks run only as pooled tests.', doc)
        self.assertIn('Pooling stays off until its simulation is reviewed and posted on #942.', doc)
        self.assertIn('Route an unpooled subject-line, P.S. or length request to a structural offer or angle test', doc)
        example = json.loads((ROOT / 'examples/experiment.json').read_text())
        self.assertEqual(example['type'], 'offer')
        self.assertEqual(example['changes'], ['offer'])

    def test_screening_cannot_approve_consequential_adoption(self):
        from test_experiment import ROOT
        doc = (ROOT / 'skills/cold-email/modes/test.md').read_text()
        for rule in ('Positive replies are for screening and smaller calls only.',
                     'meetings or matched bookings per assigned eligible person',
                     'Beta(1,1) prior with a sensitivity check',
                     '100 reached and 3 converted per arm',
                     '28 days per person', '170 assigned per arm or day 56',
                     'one final read', 'fresh, disjoint recipients',
                     'failed or inconclusive confirmation keeps control',
                     'limit breach discards the test',
                     'Discovery and confirmation estimates are reported separately.'):
            self.assertIn(rule, doc)
        self.assertIn('freeze variant, control, outcome, sample, horizon and pass threshold', doc)
        self.assertNotIn('second run on fresh recipients agrees', doc)
