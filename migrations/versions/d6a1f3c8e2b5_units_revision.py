"""Count each save of a sandbox's units, and match and file an upload against the units it
arrived with"""

import sqlalchemy as sa
from alembic import op

revision = "d6a1f3c8e2b5"  # pragma: allowlist secret
down_revision = "b9d4f2a6c8e1"  # pragma: allowlist secret
branch_labels = None
depends_on = None

FILED_KEY = ["sandbox_id", "mode", "run_id", "content_hash"]
KEY = [*FILED_KEY, "upload"]


def upgrade():
    op.add_column(
        "sandboxes",
        sa.Column("units_revision", sa.Integer(), server_default="0", nullable=False),
    )
    op.add_column("documents", sa.Column("units_revision", sa.Integer(), nullable=True))
    op.execute("UPDATE documents SET units_revision = 0 WHERE upload")
    op.drop_constraint(
        "documents_sandbox_id_mode_run_id_content_hash_upload_key", "documents", "unique"
    )
    op.create_unique_constraint(
        "documents_identity_key",
        "documents",
        [*KEY, "units_revision"],
        postgresql_nulls_not_distinct=True,
    )
    op.add_column("filed_documents", sa.Column("units_revision", sa.Integer(), nullable=True))
    op.execute(
        "UPDATE filed_documents SET units_revision = 0 WHERE document_id IN "
        "(SELECT id FROM documents WHERE upload)"
    )
    op.drop_constraint(
        "filed_documents_sandbox_id_mode_run_id_content_hash_key", "filed_documents", "unique"
    )
    op.create_unique_constraint(
        "filed_documents_identity_key",
        "filed_documents",
        [*FILED_KEY, "units_revision"],
        postgresql_nulls_not_distinct=True,
    )


def downgrade():
    # The old key cannot hold the same upload read against two revisions, so every upload
    # read against saved units goes first; the cascades take their rows.
    op.execute("DELETE FROM documents WHERE upload AND units_revision > 0")
    op.drop_constraint("filed_documents_identity_key", "filed_documents", "unique")
    op.create_unique_constraint(
        "filed_documents_sandbox_id_mode_run_id_content_hash_key",
        "filed_documents",
        FILED_KEY,
        postgresql_nulls_not_distinct=True,
    )
    op.drop_column("filed_documents", "units_revision")
    op.drop_constraint("documents_identity_key", "documents", "unique")
    op.create_unique_constraint(
        "documents_sandbox_id_mode_run_id_content_hash_upload_key",
        "documents",
        KEY,
        postgresql_nulls_not_distinct=True,
    )
    op.drop_column("documents", "units_revision")
    op.drop_column("sandboxes", "units_revision")
