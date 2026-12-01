"""Keep an upload apart from a sample of the same bytes"""

import sqlalchemy as sa
from alembic import op

revision = "b9d4f2a6c8e1"  # pragma: allowlist secret
down_revision = "a4d2e8c1b9f3"  # pragma: allowlist secret
branch_labels = None
depends_on = None

KEY = ["sandbox_id", "mode", "run_id", "content_hash"]


def upgrade():
    op.add_column(
        "documents",
        sa.Column("upload", sa.Boolean(), server_default=sa.false(), nullable=False),
    )
    op.execute(
        "UPDATE documents SET upload = true WHERE id IN "
        "(SELECT document_id FROM document_sources WHERE source = 'upload')"
    )
    op.drop_constraint("documents_sandbox_id_mode_run_id_content_hash_key", "documents", "unique")
    op.create_unique_constraint(
        "documents_sandbox_id_mode_run_id_content_hash_upload_key",
        "documents",
        [*KEY, "upload"],
        postgresql_nulls_not_distinct=True,
    )


def downgrade():
    # The old key cannot hold an upload beside a sample of the same bytes, so uploads go
    # first; the cascades take their rows.
    op.execute("DELETE FROM documents WHERE upload")
    op.drop_constraint(
        "documents_sandbox_id_mode_run_id_content_hash_upload_key", "documents", "unique"
    )
    op.create_unique_constraint(
        "documents_sandbox_id_mode_run_id_content_hash_key",
        "documents",
        KEY,
        postgresql_nulls_not_distinct=True,
    )
    op.drop_column("documents", "upload")
