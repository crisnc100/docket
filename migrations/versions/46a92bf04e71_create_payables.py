"""Route vendor bills separately from property documents."""

import sqlalchemy as sa
from alembic import op

revision = "46a92bf04e71"  # pragma: allowlist secret
down_revision = "b9d4f2a6c8e1"  # pragma: allowlist secret
branch_labels = None
depends_on = None

PREVIOUS = "documents_sandbox_id_mode_run_id_content_hash_upload_key"
CURRENT = "documents_dedup_kind_key"
KEY = ["sandbox_id", "mode", "run_id", "content_hash", "upload"]


def upgrade():
    op.add_column(
        "documents",
        sa.Column("kind", sa.String(), server_default="property", nullable=False),
    )
    op.create_check_constraint(
        "documents_kind_check", "documents", "kind IN ('property', 'payable')"
    )
    op.drop_constraint(PREVIOUS, "documents", "unique")
    op.create_unique_constraint(
        CURRENT, "documents", [*KEY, "kind"], postgresql_nulls_not_distinct=True
    )
    op.create_table(
        "payables",
        sa.Column(
            "document_id",
            sa.Uuid(),
            sa.ForeignKey("documents.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("status", sa.String(), nullable=False),
        sa.Column("reason", sa.String()),
        sa.Column("reading_key", sa.String()),
        sa.Column("event_id", sa.Uuid(), unique=True),
        sa.Column("payload_hash", sa.String(64)),
    )


def downgrade():
    op.execute("DELETE FROM documents WHERE kind = 'payable'")
    op.drop_table("payables")
    op.drop_constraint(CURRENT, "documents", "unique")
    op.create_unique_constraint(PREVIOUS, "documents", KEY, postgresql_nulls_not_distinct=True)
    op.drop_constraint("documents_kind_check", "documents", "check")
    op.drop_column("documents", "kind")
