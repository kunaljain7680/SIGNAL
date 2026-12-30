"""expand the initial reviewed technology catalogue

Revision ID: e8f3b1a9c204
Revises: d7c64fa1920b
Create Date: 2026-12-30
"""
from typing import Sequence, Union
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = "e8f3b1a9c204"
down_revision: Union[str, None] = "d7c64fa1920b"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

TECHNOLOGIES = (
    ("C++", "cpp", "General-purpose systems programming language with broad use in performance-critical software.", ["language", "systems", "backend"], 120),
    ("C#", "c-sharp", "General-purpose language in the .NET ecosystem.", ["language", "backend", "enterprise"], 90),
    ("Kotlin", "kotlin", "Statically typed language commonly used for Android and backend development.", ["language", "mobile", "backend"], 80),
    ("Swift", "swift", "Programming language for Apple platforms and systems software.", ["language", "mobile"], 90),
    ("Ruby", "ruby", "Dynamic, object-oriented programming language used in web development and automation.", ["language", "backend"], 70),
    ("PHP", "php", "Server-side scripting language widely used for web applications.", ["language", "backend", "web"], 70),
    ("Scala", "scala", "JVM language combining object-oriented and functional programming.", ["language", "backend", "data"], 100),
    ("Dart", "dart", "Client-optimized language used by Flutter and other application tooling.", ["language", "mobile", "frontend"], 75),
    ("Elixir", "elixir", "Functional language for scalable, fault-tolerant applications on the BEAM.", ["language", "backend", "distributed"], 100),
    ("JavaScript", "javascript", "Dynamic programming language used across browsers, servers and application runtimes.", ["language", "frontend", "backend"], 60),
    (".NET", "dotnet", "Developer platform and runtime for web, desktop, cloud and service applications.", ["platform", "backend", "enterprise"], 90),
    ("ASP.NET Core", "aspnet-core", "Cross-platform framework for building web APIs and applications on .NET.", ["framework", "backend", "web"], 70),
    ("Express.js", "express-js", "Minimal web framework for Node.js applications and APIs.", ["framework", "backend", "javascript"], 35),
    ("NestJS", "nestjs", "Structured Node.js framework for scalable server-side applications.", ["framework", "backend", "javascript"], 55),
    ("Next.js", "next-js", "React framework for full-stack web applications.", ["framework", "frontend", "javascript"], 55),
    ("Vue.js", "vue-js", "Progressive JavaScript framework for building user interfaces.", ["framework", "frontend", "javascript"], 45),
    ("Angular", "angular", "TypeScript-based web application framework.", ["framework", "frontend", "javascript"], 70),
    ("Svelte", "svelte", "Compiler-based framework for building reactive web interfaces.", ["framework", "frontend", "javascript"], 40),
    ("Laravel", "laravel", "PHP framework for building web applications and APIs.", ["framework", "backend", "web"], 50),
    ("MySQL", "mysql", "Open-source relational database management system.", ["database", "sql"], 45),
    ("SQLite", "sqlite", "Embedded relational database engine.", ["database", "sql", "embedded"], 25),
    ("ClickHouse", "clickhouse", "Column-oriented database for real-time analytics.", ["database", "analytics"], 65),
    ("DuckDB", "duckdb", "In-process analytical database for OLAP workloads.", ["database", "analytics", "data"], 30),
    ("GraphQL", "graphql", "Query language and runtime for APIs.", ["api", "backend", "web"], 45),
    ("gRPC", "grpc", "High-performance remote procedure call framework using Protocol Buffers.", ["api", "backend", "distributed"], 55),
    ("Apache Spark", "apache-spark", "Distributed engine for large-scale data processing and analytics.", ["data", "distributed", "analytics"], 100),
    ("Apache Airflow", "apache-airflow", "Platform for authoring, scheduling and monitoring data workflows.", ["data", "orchestration"], 55),
    ("dbt", "dbt", "Tooling for transforming data in analytics warehouses using SQL.", ["data", "analytics"], 35),
    ("scikit-learn", "scikit-learn", "Python machine-learning library for classical predictive modeling.", ["ai", "machine-learning", "python"], 45),
    ("TensorFlow", "tensorflow", "Machine-learning framework for training and deploying models.", ["ai", "machine-learning"], 85),
    ("JAX", "jax", "Python library for accelerated numerical computing and machine learning research.", ["ai", "machine-learning", "python"], 75),
    ("LlamaIndex", "llamaindex", "Framework for connecting language models with private and external data.", ["ai", "llm", "retrieval"], 40),
    ("Ollama", "ollama", "Tooling for running and managing language models locally.", ["ai", "llm", "inference"], 30),
    ("LiteLLM", "litellm", "Unified interface and proxy for calling multiple language model providers.", ["ai", "llm", "infrastructure"], 30),
    ("OpenTelemetry", "opentelemetry", "Vendor-neutral observability framework for traces, metrics and logs.", ["observability", "platform"], 60),
    ("Prometheus", "prometheus", "Open-source monitoring and alerting toolkit.", ["observability", "devops"], 50),
    ("Grafana", "grafana", "Open-source platform for dashboards and observability visualization.", ["observability", "devops"], 35),
    ("Google Cloud", "google-cloud", "Cloud computing platform and services from Google.", ["cloud", "platform"], 85),
    ("Supabase", "supabase", "Open-source backend platform built around PostgreSQL and related services.", ["backend", "database", "platform"], 35),
    ("Firebase", "firebase", "Application development platform providing backend and client SDK services.", ["backend", "mobile", "platform"], 45),
    ("Cloudflare", "cloudflare", "Internet infrastructure platform for networking, security and edge applications.", ["cloud", "networking", "platform"], 65),
)

ALIASES = (
    ("cpp", "cpp"), ("cpp", "cplusplus"), ("cpp", "c plus plus"), ("cpp", "c++"),
    ("c-sharp", "c sharp"), ("c-sharp", "c#"), ("c-sharp", "csharp"),
    ("kotlin", "kotlin"), ("swift", "swift"), ("ruby", "ruby"), ("php", "php"),
    ("scala", "scala"), ("dart", "dart"), ("elixir", "elixir"),
    ("javascript", "javascript"), ("javascript", "js"), ("javascript", "ecmascript"),
    ("dotnet", "dotnet"), ("dotnet", ".net"), ("aspnet-core", "asp.net core"),
    ("aspnet-core", "aspnet core"), ("express-js", "express"), ("express-js", "expressjs"),
    ("express-js", "express.js"), ("nestjs", "nest.js"), ("next-js", "nextjs"),
    ("next-js", "next.js"), ("vue-js", "vue"), ("vue-js", "vuejs"), ("vue-js", "vue.js"),
    ("angular", "angularjs"), ("svelte", "svelte"), ("laravel", "laravel"),
    ("mysql", "my sql"), ("sqlite", "sqlite3"), ("clickhouse", "click house"),
    ("duckdb", "duck db"), ("graphql", "graph ql"), ("grpc", "g-rpc"),
    ("apache-spark", "spark"), ("apache-spark", "pyspark"),
    ("apache-airflow", "airflow"), ("dbt", "data build tool"),
    ("scikit-learn", "sklearn"), ("scikit-learn", "scikit learn"),
    ("tensorflow", "tf"), ("jax", "jax"), ("llamaindex", "llama index"),
    ("ollama", "ollama"), ("litellm", "lite llm"), ("opentelemetry", "otel"),
    ("prometheus", "prometheus"), ("grafana", "grafana"),
    ("google-cloud", "gcp"), ("google-cloud", "google cloud platform"),
    ("supabase", "supabase"), ("firebase", "google firebase"),
    ("cloudflare", "cloud flare"),
)

def upgrade() -> None:
    technologies_table = sa.table(
        "technologies",
        sa.column("canonical_name", sa.Text),
        sa.column("slug", sa.Text),
        sa.column("description", sa.Text),
        sa.column("domain_tags", postgresql.ARRAY(sa.Text)),
        sa.column("learning_effort_hours_estimate", sa.Integer),
        sa.column("status", sa.Text),
    )
    op.bulk_insert(
        technologies_table,
        [
            {
                "canonical_name": name,
                "slug": slug,
                "description": description,
                "domain_tags": tags,
                "learning_effort_hours_estimate": hours,
                "status": "active",
            }
            for name, slug, description, tags, hours in TECHNOLOGIES
        ],
    )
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
        connection.execute(statement, {"technology_slug": technology_slug, "alias_text": alias_text})

def downgrade() -> None:
    # Preserve reviewed taxonomy data so later user skills/evidence are not orphaned.
    pass
