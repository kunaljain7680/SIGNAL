"""align normalized events with the resolution pipeline and add Phase 3 entities

Revision ID: b91e26c4d8f0
Revises: f3c9b8a7d2e1
Create Date: 2026-12-26
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "b91e26c4d8f0"
down_revision: Union[str, None] = "f3c9b8a7d2e1"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # pgvector is an architectural dependency for event and technology embeddings.
    op.execute("CREATE EXTENSION IF NOT EXISTS vector")

    # Preserve all existing Phase 1/2 technology assignments while adopting the
    # nullable resolution field required by the locked architecture.
    op.alter_column(
        "normalized_events",
        "technology_id",
        new_column_name="resolved_technology_id",
        existing_type=sa.UUID(),
        nullable=True,
    )
    op.add_column(
        "normalized_events",
        sa.Column("technology_mention_text", sa.Text(), nullable=True),
    )
    op.execute(
        """
        UPDATE normalized_events AS normalized
        SET technology_mention_text = technology.canonical_name
        FROM technologies AS technology
        WHERE normalized.resolved_technology_id = technology.id
          AND normalized.technology_mention_text IS NULL
        """
    )
    op.alter_column(
        "normalized_events",
        "technology_mention_text",
        existing_type=sa.Text(),
        nullable=False,
    )

    op.add_column(
        "normalized_events",
        sa.Column("resolution_confidence", sa.Float(), nullable=True),
    )
    op.add_column(
        "normalized_events",
        sa.Column("resolution_method", sa.Text(), nullable=True),
    )
    op.execute(
        """
        UPDATE normalized_events
        SET resolution_confidence = 1.0,
            resolution_method = 'legacy_resolved'
        WHERE resolved_technology_id IS NOT NULL
        """
    )

    # Keep the DDL explicit so migrations also work when Alembic is run against
    # a PostgreSQL server with the pgvector extension installed.
    op.execute(
        "ALTER TABLE normalized_events "
        "ADD COLUMN summary_embedding vector(768)"
    )
    op.execute(
        "ALTER TABLE technologies "
        "ADD COLUMN description_embedding vector(768)"
    )
    op.create_index(
        "idx_technologies_domain_tags",
        "technologies",
        ["domain_tags"],
        postgresql_using="gin",
    )

    op.create_table(
        "evidence_clusters",
        sa.Column(
            "id",
            sa.UUID(),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("technology_id", sa.UUID(), nullable=False),
        sa.Column("canonical_summary", sa.Text(), nullable=True),
        sa.Column(
            "first_seen_at",
            sa.DateTime(timezone=True),
            nullable=True,
        ),
        sa.Column(
            "last_seen_at",
            sa.DateTime(timezone=True),
            nullable=True,
        ),
        sa.Column(
            "source_count",
            sa.Integer(),
            server_default=sa.text("1"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["technology_id"],
            ["technologies.id"],
            name="fk_evidence_clusters_technology_id",
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.add_column(
        "normalized_events",
        sa.Column("evidence_cluster_id", sa.UUID(), nullable=True),
    )
    op.create_foreign_key(
        "fk_normalized_events_evidence_cluster_id",
        "normalized_events",
        "evidence_clusters",
        ["evidence_cluster_id"],
        ["id"],
        ondelete="SET NULL",
    )

    op.create_table(
        "technology_relationships",
        sa.Column(
            "id",
            sa.UUID(),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("technology_id_a", sa.UUID(), nullable=False),
        sa.Column("technology_id_b", sa.UUID(), nullable=False),
        sa.Column(
            "relationship_type",
            sa.Text(),
            nullable=False,
        ),
        sa.Column(
            "strength",
            sa.Float(),
            server_default=sa.text("1.0"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "relationship_type IN ('related', 'successor', 'part_of')",
            name="check_technology_relationship_type",
        ),
        sa.CheckConstraint(
            "strength >= 0.0 AND strength <= 1.0",
            name="check_technology_relationship_strength",
        ),
        sa.ForeignKeyConstraint(
            ["technology_id_a"],
            ["technologies.id"],
            name="fk_technology_relationships_a",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["technology_id_b"],
            ["technologies.id"],
            name="fk_technology_relationships_b",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "technology_id_a",
            "technology_id_b",
            "relationship_type",
            name="uq_technology_relationship",
        ),
    )

    op.create_table(
        "technology_candidates",
        sa.Column(
            "id",
            sa.UUID(),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("mention_key", sa.Text(), nullable=False),
        sa.Column("mention_text", sa.Text(), nullable=False),
        sa.Column("suggested_canonical_name", sa.Text(), nullable=True),
        sa.Column("is_known_alias", sa.Boolean(), nullable=False),
        sa.Column("is_new_technology", sa.Boolean(), nullable=False),
        sa.Column("is_noise", sa.Boolean(), nullable=False),
        sa.Column("confidence", sa.Float(), nullable=False),
        sa.Column("reasoning", sa.Text(), nullable=True),
        sa.Column(
            "status",
            sa.Text(),
            server_default=sa.text("'pending'"),
            nullable=False,
        ),
        sa.Column(
            "first_normalized_event_id",
            sa.UUID(),
            nullable=True,
        ),
        sa.Column(
            "occurrence_count",
            sa.Integer(),
            server_default=sa.text("1"),
            nullable=False,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "reviewed_at",
            sa.DateTime(timezone=True),
            nullable=True,
        ),
        sa.CheckConstraint(
            "status IN ('pending', 'approved', 'rejected', 'merged')",
            name="check_technology_candidate_status",
        ),
        sa.CheckConstraint(
            "confidence >= 0.0 AND confidence <= 1.0",
            name="check_technology_candidate_confidence",
        ),
        sa.CheckConstraint(
            "occurrence_count >= 1",
            name="check_technology_candidate_occurrence_count",
        ),
        sa.ForeignKeyConstraint(
            ["first_normalized_event_id"],
            ["normalized_events.id"],
            name="fk_technology_candidates_normalized_event",
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("mention_key", name="uq_technology_candidate_mention_key"),
    )
    op.create_index(
        "idx_technology_candidates_status",
        "technology_candidates",
        ["status", "updated_at"],
    )

    op.create_index(
        "idx_norm_unresolved",
        "normalized_events",
        ["resolved_technology_id"],
        postgresql_where=sa.text("resolved_technology_id IS NULL"),
    )
    op.execute(
        "CREATE INDEX idx_norm_embedding ON normalized_events "
        "USING hnsw (summary_embedding vector_cosine_ops)"
    )

    # Canonical names are valid exact aliases. Add only unambiguous common
    # spellings; fuzzy matching remains suggestion-only when ambiguous.
    op.execute(
        """
        INSERT INTO technology_aliases (technology_id, alias_text)
        SELECT id, canonical_name
        FROM technologies
        ON CONFLICT (alias_text) DO NOTHING
        """
    )
    op.execute(
        """
        INSERT INTO technology_aliases (technology_id, alias_text)
        SELECT technology.id, aliases.alias_text
        FROM (VALUES
            ('FastAPI', 'Fast API'),
            ('Node.js', 'NodeJS'),
            ('Node.js', 'Node JS'),
            ('Spring Boot', 'SpringBoot'),
            ('PostgreSQL', 'Postgres'),
            ('MongoDB', 'Mongo DB'),
            ('Elasticsearch', 'Elastic Search'),
            ('Kubernetes', 'K8s'),
            ('AWS', 'Amazon Web Services'),
            ('PyTorch', 'Py Torch'),
            ('Hugging Face', 'HuggingFace'),
            ('LangChain', 'Lang Chain'),
            ('LangGraph', 'Lang Graph'),
            ('Apache Kafka', 'Kafka'),
            ('RabbitMQ', 'Rabbit MQ'),
            ('React', 'React.js'),
            ('React', 'ReactJS')
        ) AS aliases(canonical_name, alias_text)
        JOIN technologies AS technology
          ON lower(technology.canonical_name) = lower(aliases.canonical_name)
        ON CONFLICT (alias_text) DO NOTHING
        """
    )


def downgrade() -> None:
    # Do not silently discard unresolved state when rolling back to the old
    # NOT NULL technology_id schema.
    op.execute(
        """
        DO $$
        BEGIN
            IF EXISTS (
                SELECT 1 FROM normalized_events
                WHERE resolved_technology_id IS NULL
            ) THEN
                RAISE EXCEPTION
                    'Cannot downgrade: normalized_events contains unresolved rows';
            END IF;
        END
        $$;
        """
    )

    op.drop_index("idx_norm_embedding", table_name="normalized_events")
    op.drop_index("idx_norm_unresolved", table_name="normalized_events")
    op.drop_index(
        "idx_technology_candidates_status",
        table_name="technology_candidates",
    )
    op.drop_table("technology_candidates")
    op.drop_table("technology_relationships")
    op.drop_constraint(
        "fk_normalized_events_evidence_cluster_id",
        "normalized_events",
        type_="foreignkey",
    )
    op.drop_column("normalized_events", "evidence_cluster_id")
    op.drop_table("evidence_clusters")
    op.execute("ALTER TABLE normalized_events DROP COLUMN summary_embedding")
    op.execute("ALTER TABLE technologies DROP COLUMN description_embedding")
    op.drop_column("normalized_events", "resolution_method")
    op.drop_column("normalized_events", "resolution_confidence")
    op.drop_column("normalized_events", "technology_mention_text")
    op.alter_column(
        "normalized_events",
        "resolved_technology_id",
        new_column_name="technology_id",
        existing_type=sa.UUID(),
        nullable=False,
    )
