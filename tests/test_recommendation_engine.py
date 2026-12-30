import unittest
import uuid

from app.services.recommendation_engine import (
    assign_recommendation_category,
    calculate_personal_relevance,
    calculate_skill_adjacency,
)


class TestPersonalRelevance(unittest.TestCase):
    def test_domain_skill_and_effort_formula(self):
        python_id = uuid.uuid4()
        fastapi_id = uuid.uuid4()
        result = calculate_personal_relevance(
            technology_id=fastapi_id,
            domain_tags=["backend", "framework"],
            target_domains=["backend"],
            interests=["APIs"],
            skill_ids={python_id},
            relationships=[(python_id, fastapi_id, 1.0)],
            learning_effort_hours_estimate=20,
            experience_level="junior",
        )
        self.assertAlmostEqual(result.domain_match, 0.5)
        self.assertAlmostEqual(result.skill_adjacency, 0.7)
        self.assertAlmostEqual(result.learning_effort_penalty, 0.5)
        self.assertAlmostEqual(
            result.relevance_score,
            100 * (0.45 * 0.5 + 0.35 * 0.7 + 0.20 * 0.5),
        )

    def test_two_hop_skill_adjacency(self):
        skill = uuid.uuid4()
        intermediate = uuid.uuid4()
        target = uuid.uuid4()
        result = calculate_skill_adjacency(
            target,
            {skill},
            [
                (skill, intermediate, 1.0),
                (intermediate, target, 1.0),
            ],
        )
        self.assertAlmostEqual(result, 0.4)

    def test_mastered_and_pending_skills_are_identified(self):
        target = uuid.uuid4()
        result = calculate_personal_relevance(
            technology_id=target,
            domain_tags=["backend"],
            target_domains=["backend"],
            interests=[],
            skill_ids={target},
            pending_skill_ids=set(),
            relationships=[],
            learning_effort_hours_estimate=10,
            experience_level="junior",
        )
        self.assertTrue(result.mastered)
        self.assertEqual(result.skill_adjacency, 1.0)

    def test_career_goal_contributes_explicit_domain_alignment(self):
        technology_id = uuid.uuid4()
        result = calculate_personal_relevance(
            technology_id=technology_id,
            domain_tags=["backend", "framework"],
            target_domains=[],
            interests=[],
            career_goal="I want to build backend infrastructure.",
            skill_ids=set(),
            relationships=[],
            learning_effort_hours_estimate=20,
            experience_level="junior",
        )
        self.assertAlmostEqual(result.domain_match, 0.5)

    def test_ai_ml_profile_phrases_match_canonical_technology_tags(self):
        technology_id = uuid.uuid4()
        result = calculate_personal_relevance(
            technology_id=technology_id,
            domain_tags=["ai", "machine-learning"],
            target_domains=["AI/ML"],
            interests=[],
            skill_ids=set(),
            relationships=[],
            learning_effort_hours_estimate=20,
            experience_level="junior",
        )
        self.assertEqual(result.domain_match, 1.0)

    def test_ai_in_career_goal_uses_word_boundaries(self):
        technology_id = uuid.uuid4()
        result = calculate_personal_relevance(
            technology_id=technology_id,
            domain_tags=["ai"],
            target_domains=[],
            interests=[],
            career_goal="I want to remain focused on backend systems.",
            skill_ids=set(),
            relationships=[],
            learning_effort_hours_estimate=20,
            experience_level="junior",
        )
        self.assertEqual(result.domain_match, 0.0)

    def test_affinity_is_clamped(self):
        target = uuid.uuid4()
        result = calculate_personal_relevance(
            technology_id=target,
            domain_tags=["backend"],
            target_domains=["backend"],
            interests=[],
            skill_ids=set(),
            relationships=[],
            learning_effort_hours_estimate=10,
            experience_level="junior",
            affinity_adjustment=10,
        )
        self.assertEqual(result.affinity_adjustment, 0.3)


class TestRecommendationCategories(unittest.TestCase):
    CONFIG = {
        "hype_threshold": 25,
        "learn_now": {
            "signal_min": 75,
            "relevance_min": 65,
            "confidence_min": 0.6,
        },
        "watch": {
            "signal_min": 55,
            "relevance_min": 45,
            "confidence_watch_below": 0.6,
        },
        "later": {"relevance_max": 40},
        "hype_risk": {"relevance_max": 50},
    }

    def test_learn_now(self):
        category = assign_recommendation_category(
            signal_score=80,
            relevance_score=70,
            confidence=0.8,
            hype_score=0,
            config=self.CONFIG,
        )
        self.assertEqual(category, "LEARN_NOW")

    def test_hype_risk_precedes_watch_for_irrelevant_hype(self):
        category = assign_recommendation_category(
            signal_score=80,
            relevance_score=30,
            confidence=0.8,
            hype_score=30,
            config=self.CONFIG,
        )
        self.assertEqual(category, "HYPE_RISK")

    def test_low_relevance_becomes_later(self):
        category = assign_recommendation_category(
            signal_score=20,
            relevance_score=25,
            confidence=0.8,
            hype_score=0,
            config=self.CONFIG,
        )
        self.assertEqual(category, "LATER")


if __name__ == "__main__":
    unittest.main()
