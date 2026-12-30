"""expand curated adjacency for the expanded technology catalogue

Revision ID: b7d2f8a41c60
Revises: a62d8e41c9f3
Create Date: 2026-12-31
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "b7d2f8a41c60"
down_revision: Union[str, None] = "a62d8e41c9f3"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


# Conservative, manually reviewed learning adjacencies. These are not claims
# that two technologies are interchangeable; they describe useful next steps.
RELATIONSHIPS = (
    ("python", "scikit-learn", 0.95),
    ("python", "tensorflow", 0.85),
    ("python", "jax", 0.85),
    ("pytorch", "tensorflow", 0.65),
    ("pytorch", "jax", 0.60),
    ("hugging-face", "llamaindex", 0.70),
    ("hugging-face", "ollama", 0.60),
    ("hugging-face", "litellm", 0.55),
    ("langchain", "llamaindex", 0.65),
    ("langchain", "ollama", 0.65),
    ("langchain", "litellm", 0.65),
    ("langgraph", "llamaindex", 0.60),
    ("vllm", "ollama", 0.65),
    ("vllm", "litellm", 0.70),
    ("langchain", "vllm", 0.50),
    ("javascript", "node-js", 0.95),
    ("javascript", "typescript", 0.90),
    ("javascript", "react", 0.85),
    ("javascript", "next-js", 0.75),
    ("javascript", "vue-js", 0.75),
    ("javascript", "angular", 0.75),
    ("javascript", "svelte", 0.70),
    ("javascript", "express-js", 0.90),
    ("javascript", "nestjs", 0.85),
    ("typescript", "nestjs", 0.85),
    ("typescript", "angular", 0.90),
    ("typescript", "next-js", 0.80),
    ("java", "kotlin", 0.80),
    ("java", "scala", 0.65),
    ("kotlin", "spring-boot", 0.70),
    ("c-sharp", "dotnet", 0.95),
    ("dotnet", "aspnet-core", 0.95),
    ("php", "laravel", 0.95),
    ("cpp", "rust", 0.55),
    ("cpp", "go", 0.45),
    ("postgresql", "mysql", 0.75),
    ("postgresql", "sqlite", 0.65),
    ("postgresql", "duckdb", 0.60),
    ("postgresql", "clickhouse", 0.55),
    ("duckdb", "clickhouse", 0.55),
    ("apache-spark", "apache-airflow", 0.75),
    ("apache-spark", "dbt", 0.55),
    ("apache-airflow", "dbt", 0.75),
    ("opentelemetry", "prometheus", 0.85),
    ("opentelemetry", "grafana", 0.75),
    ("prometheus", "grafana", 0.95),
    ("docker", "prometheus", 0.45),
    ("kubernetes", "prometheus", 0.55),
    ("google-cloud", "terraform", 0.80),
    ("cloudflare", "google-cloud", 0.45),
    ("supabase", "postgresql", 0.95),
    ("supabase", "firebase", 0.55),
    ("firebase", "google-cloud", 0.55),
    ("azure", "dotnet", 0.80),
)


def upgrade() -> None:
    statement = sa.text(
        """
        INSERT INTO technology_relationships
            (technology_id_a, technology_id_b, relationship_type, strength)
        SELECT a.id, b.id, 'related', CAST(:strength AS DOUBLE PRECISION)
        FROM technologies AS a
        JOIN technologies AS b ON b.slug = :slug_b
        WHERE a.slug = :slug_a
        ON CONFLICT DO NOTHING
        """
    )
    connection = op.get_bind()
    for slug_a, slug_b, strength in RELATIONSHIPS:
        connection.execute(
            statement,
            {"slug_a": slug_a, "slug_b": slug_b, "strength": strength},
        )


def downgrade() -> None:
    # Relationship rows are reviewed taxonomy knowledge. Preserve them rather
    # than deleting a row that may also have been maintained by an owner.
    pass
