import unittest

from app.services.trend_engine import (
    SourceMetrics,
    combine_source_metrics,
    compute_source_metrics,
    scale_0_100,
)


CONFIG = {
    "source_weights": {"jobs": 0.40, "github": 0.35, "hn": 0.25},
    "baseline_floor": 2.0,
    "momentum_min": -1.0,
    "momentum_max": 3.0,
    "momentum_weight": 0.60,
    "acceleration_weight": 0.40,
    "hype_penalty": 0.30,
}


class TestTrendMath(unittest.TestCase):
    def test_scale_maps_architecture_bounds_to_zero_and_one_hundred(self):
        self.assertEqual(scale_0_100(-1.0), 0.0)
        self.assertEqual(scale_0_100(1.0), 50.0)
        self.assertEqual(scale_0_100(3.0), 100.0)
        self.assertEqual(scale_0_100(20.0), 100.0)

    def test_momentum_is_clamped_and_uses_floor(self):
        metrics = compute_source_metrics(
            current_7d_count=20,
            last_7d_count=2,
            baseline_avg_7d=0,
            previous_baseline_avg_7d=2,
            reported=True,
            config=CONFIG,
        )
        self.assertEqual(metrics.momentum, 3.0)
        self.assertEqual(metrics.direction, 1)
        self.assertEqual(metrics.source_score, 100.0)

    def test_healthy_zero_evidence_source_scores_zero(self):
        metrics = compute_source_metrics(
            current_7d_count=0,
            last_7d_count=0,
            baseline_avg_7d=0,
            previous_baseline_avg_7d=0,
            reported=True,
            config=CONFIG,
        )
        self.assertEqual(metrics.source_score, 0.0)
        self.assertEqual(metrics.direction, 0)

    def test_unreported_source_does_not_affect_weighted_signal(self):
        jobs = compute_source_metrics(
            current_7d_count=6,
            last_7d_count=3,
            baseline_avg_7d=2,
            previous_baseline_avg_7d=2,
            reported=True,
            config=CONFIG,
        )
        hn = compute_source_metrics(
            current_7d_count=100,
            last_7d_count=2,
            baseline_avg_7d=2,
            previous_baseline_avg_7d=2,
            reported=False,
            config=CONFIG,
        )
        result = combine_source_metrics(
            {"jobs": jobs, "hn": hn},
            CONFIG,
        )
        self.assertEqual(result.source_scores, {"jobs": jobs.source_score})
        self.assertEqual(result.weighted_signal, jobs.source_score)
        self.assertAlmostEqual(result.confidence, (1 / 3) * 0.5)

    def test_multi_source_weights_are_renormalized(self):
        jobs = SourceMetrics(True, 4, 2, 2, 2, 1.0, 0.0, 1.0, 80.0, 1)
        github = SourceMetrics(True, 3, 2, 2, 2, 0.5, 0.0, 0.5, 60.0, 1)
        result = combine_source_metrics({"jobs": jobs, "github": github}, CONFIG)
        expected = (0.40 * 80.0 + 0.35 * 60.0) / (0.40 + 0.35)
        self.assertAlmostEqual(result.weighted_signal, expected)
        self.assertEqual(result.agreement_factor, 1.0)
        self.assertAlmostEqual(result.confidence, 2 / 3)

    def test_hn_gap_becomes_hype_score_and_dampens_final_signal(self):
        jobs = SourceMetrics(True, 4, 3, 2, 2, 1.0, 0.5, 0.5, 70.0, 1)
        github = SourceMetrics(True, 5, 4, 2, 2, 1.5, 0.5, 1.0, 80.0, 1)
        hn = SourceMetrics(True, 12, 4, 2, 2, 3.0, 1.0, 2.0, 100.0, 1)
        result = combine_source_metrics(
            {"jobs": jobs, "github": github, "hn": hn},
            CONFIG,
        )
        self.assertEqual(result.hype_score, 25.0)
        self.assertLess(result.final_score, result.weighted_signal)
        self.assertAlmostEqual(result.confidence, 1.0)

    def test_no_reported_sources_produces_zero_confidence(self):
        result = combine_source_metrics({}, CONFIG)
        self.assertEqual(result.final_score, 0.0)
        self.assertEqual(result.confidence, 0.0)
        self.assertEqual(result.source_scores, {})


if __name__ == "__main__":
    unittest.main()
