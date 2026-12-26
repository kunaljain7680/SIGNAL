"""seed manually curated technology adjacency relationships

Revision ID: c5a71f9d2e40
Revises: b8f31c6a9d42
Create Date: 2026-12-26
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "c5a71f9d2e40"
down_revision: Union[str, None] = "b8f31c6a9d42"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, None] = None


def upgrade() -> None:
    statement = sa.text(
        """
        INSERT INTO technology_relationships (technology_id_a, technology_id_b, relationship_type, strength)
        SELECT a.id, b.id, :type_0, CAST(:strength_0 AS DOUBLE PRECISION)
        FROM technologies AS a
        JOIN technologies AS b ON b.slug = :slug_b_0
        WHERE a.slug = :slug_a_0
UNION ALL
SELECT a.id, b.id, :type_1, CAST(:strength_1 AS DOUBLE PRECISION)
        FROM technologies AS a
        JOIN technologies AS b ON b.slug = :slug_b_1
        WHERE a.slug = :slug_a_1
UNION ALL
SELECT a.id, b.id, :type_2, CAST(:strength_2 AS DOUBLE PRECISION)
        FROM technologies AS a
        JOIN technologies AS b ON b.slug = :slug_b_2
        WHERE a.slug = :slug_a_2
UNION ALL
SELECT a.id, b.id, :type_3, CAST(:strength_3 AS DOUBLE PRECISION)
        FROM technologies AS a
        JOIN technologies AS b ON b.slug = :slug_b_3
        WHERE a.slug = :slug_a_3
UNION ALL
SELECT a.id, b.id, :type_4, CAST(:strength_4 AS DOUBLE PRECISION)
        FROM technologies AS a
        JOIN technologies AS b ON b.slug = :slug_b_4
        WHERE a.slug = :slug_a_4
UNION ALL
SELECT a.id, b.id, :type_5, CAST(:strength_5 AS DOUBLE PRECISION)
        FROM technologies AS a
        JOIN technologies AS b ON b.slug = :slug_b_5
        WHERE a.slug = :slug_a_5
UNION ALL
SELECT a.id, b.id, :type_6, CAST(:strength_6 AS DOUBLE PRECISION)
        FROM technologies AS a
        JOIN technologies AS b ON b.slug = :slug_b_6
        WHERE a.slug = :slug_a_6
UNION ALL
SELECT a.id, b.id, :type_7, CAST(:strength_7 AS DOUBLE PRECISION)
        FROM technologies AS a
        JOIN technologies AS b ON b.slug = :slug_b_7
        WHERE a.slug = :slug_a_7
UNION ALL
SELECT a.id, b.id, :type_8, CAST(:strength_8 AS DOUBLE PRECISION)
        FROM technologies AS a
        JOIN technologies AS b ON b.slug = :slug_b_8
        WHERE a.slug = :slug_a_8
UNION ALL
SELECT a.id, b.id, :type_9, CAST(:strength_9 AS DOUBLE PRECISION)
        FROM technologies AS a
        JOIN technologies AS b ON b.slug = :slug_b_9
        WHERE a.slug = :slug_a_9
UNION ALL
SELECT a.id, b.id, :type_10, CAST(:strength_10 AS DOUBLE PRECISION)
        FROM technologies AS a
        JOIN technologies AS b ON b.slug = :slug_b_10
        WHERE a.slug = :slug_a_10
UNION ALL
SELECT a.id, b.id, :type_11, CAST(:strength_11 AS DOUBLE PRECISION)
        FROM technologies AS a
        JOIN technologies AS b ON b.slug = :slug_b_11
        WHERE a.slug = :slug_a_11
UNION ALL
SELECT a.id, b.id, :type_12, CAST(:strength_12 AS DOUBLE PRECISION)
        FROM technologies AS a
        JOIN technologies AS b ON b.slug = :slug_b_12
        WHERE a.slug = :slug_a_12
UNION ALL
SELECT a.id, b.id, :type_13, CAST(:strength_13 AS DOUBLE PRECISION)
        FROM technologies AS a
        JOIN technologies AS b ON b.slug = :slug_b_13
        WHERE a.slug = :slug_a_13
UNION ALL
SELECT a.id, b.id, :type_14, CAST(:strength_14 AS DOUBLE PRECISION)
        FROM technologies AS a
        JOIN technologies AS b ON b.slug = :slug_b_14
        WHERE a.slug = :slug_a_14
UNION ALL
SELECT a.id, b.id, :type_15, CAST(:strength_15 AS DOUBLE PRECISION)
        FROM technologies AS a
        JOIN technologies AS b ON b.slug = :slug_b_15
        WHERE a.slug = :slug_a_15
        ON CONFLICT DO NOTHING
        """
    )
    connection = op.get_bind()
    connection.execute(
        statement,
        {
            "slug_a_0": "python",
            "slug_b_0": "fastapi",
            "strength_0": 0.9,
            "type_0": "related",
            "slug_a_1": "python",
            "slug_b_1": "django",
            "strength_1": 0.85,
            "type_1": "related",
            "slug_a_2": "python",
            "slug_b_2": "flask",
            "strength_2": 0.85,
            "type_2": "related",
            "slug_a_3": "python",
            "slug_b_3": "pytorch",
            "strength_3": 0.8,
            "type_3": "related",
            "slug_a_4": "pytorch",
            "slug_b_4": "hugging-face",
            "strength_4": 0.85,
            "type_4": "related",
            "slug_a_5": "hugging-face",
            "slug_b_5": "langchain",
            "strength_5": 0.65,
            "type_5": "related",
            "slug_a_6": "langchain",
            "slug_b_6": "langgraph",
            "strength_6": 0.8,
            "type_6": "related",
            "slug_a_7": "langgraph",
            "slug_b_7": "mcp",
            "strength_7": 0.7,
            "type_7": "related",
            "slug_a_8": "docker",
            "slug_b_8": "kubernetes",
            "strength_8": 0.8,
            "type_8": "related",
            "slug_a_9": "java",
            "slug_b_9": "spring-boot",
            "strength_9": 0.9,
            "type_9": "related",
            "slug_a_10": "react",
            "slug_b_10": "typescript",
            "strength_10": 0.85,
            "type_10": "related",
            "slug_a_11": "aws",
            "slug_b_11": "terraform",
            "strength_11": 0.75,
            "type_11": "related",
            "slug_a_12": "azure",
            "slug_b_12": "terraform",
            "strength_12": 0.75,
            "type_12": "related",
            "slug_a_13": "python",
            "slug_b_13": "postgresql",
            "strength_13": 0.55,
            "type_13": "related",
            "slug_a_14": "python",
            "slug_b_14": "redis",
            "strength_14": 0.35,
            "type_14": "related",
            "slug_a_15": "postgresql",
            "slug_b_15": "redis",
            "strength_15": 0.35,
            "type_15": "related",
        },
    )


def downgrade() -> None:
    # Relationship rows are manually maintained taxonomy data; preserve them.
    pass
