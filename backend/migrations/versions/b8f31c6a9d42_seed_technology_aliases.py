"""seed conservative deterministic aliases for the curated technology catalogue

Revision ID: b8f31c6a9d42
Revises: a3d97e51c620
Create Date: 2026-12-26
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "b8f31c6a9d42"
down_revision: Union[str, None] = "a3d97e51c620"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, None] = None


ALIASES = (
    ("python", "python"),
    ("python", "py"),
    ("fastapi", "fastapi"),
    ("fastapi", "fast api"),
    ("django", "django"),
    ("flask", "flask"),
    ("node-js", "node.js"),
    ("node-js", "nodejs"),
    ("node-js", "node js"),
    ("go", "go"),
    ("go", "golang"),
    ("rust", "rust"),
    ("java", "java"),
    ("spring-boot", "spring boot"),
    ("spring-boot", "springboot"),
    ("postgresql", "postgresql"),
    ("postgresql", "postgres"),
    ("postgresql", "pgsql"),
    ("redis", "redis"),
    ("mongodb", "mongodb"),
    ("mongodb", "mongo db"),
    ("elasticsearch", "elasticsearch"),
    ("elasticsearch", "elastic search"),
    ("docker", "docker"),
    ("kubernetes", "kubernetes"),
    ("kubernetes", "k8s"),
    ("kubernetes", "kube"),
    ("azure", "azure"),
    ("azure", "microsoft azure"),
    ("aws", "aws"),
    ("aws", "amazon web services"),
    ("terraform", "terraform"),
    ("pytorch", "pytorch"),
    ("pytorch", "torch"),
    ("hugging-face", "hugging face"),
    ("hugging-face", "huggingface"),
    ("langchain", "langchain"),
    ("langgraph", "langgraph"),
    ("vllm", "vllm"),
    ("vllm", "v-llm"),
    ("mcp", "mcp"),
    ("mcp", "model context protocol"),
    ("apache-kafka", "apache kafka"),
    ("apache-kafka", "kafka"),
    ("rabbitmq", "rabbitmq"),
    ("rabbitmq", "rabbit mq"),
    ("react", "react"),
    ("react", "reactjs"),
    ("react", "react.js"),
    ("typescript", "typescript"),
)


def upgrade() -> None:
    statement = sa.text(
        """
        INSERT INTO technology_aliases (technology_id, alias_text)
        SELECT technologies.id, :alias_text
        FROM technologies
        WHERE technologies.slug = :technology_slug
        ON CONFLICT (alias_text) DO NOTHING
        """
    )
    connection = op.get_bind()
    for technology_slug, alias_text in ALIASES:
        connection.execute(
            statement,
            {
                "technology_slug": technology_slug,
                "alias_text": alias_text,
            },
        )


def downgrade() -> None:
    # Alias rows become part of the owner-maintained taxonomy. Do not delete
    # aliases on downgrade because later manual changes may reuse these values.
    pass
