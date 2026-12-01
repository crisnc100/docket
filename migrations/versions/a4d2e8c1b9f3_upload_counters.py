"""Count uploads per address and per UTC day"""

import sqlalchemy as sa
from alembic import op

revision = "a4d2e8c1b9f3"  # pragma: allowlist secret
down_revision = "f7c3b9e2a1d6"  # pragma: allowlist secret
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "upload_sends",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("address_hash", sa.String(), nullable=False),
        sa.Column(
            "at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        op.f("ix_upload_sends_address_hash"), "upload_sends", ["address_hash"], unique=False
    )
    op.create_table(
        "upload_counts",
        sa.Column("day", sa.Date(), nullable=False),
        sa.Column("count", sa.Integer(), nullable=False),
        sa.CheckConstraint("count >= 0"),
        sa.PrimaryKeyConstraint("day"),
    )


def downgrade():
    op.drop_table("upload_counts")
    op.drop_index(op.f("ix_upload_sends_address_hash"), table_name="upload_sends")
    op.drop_table("upload_sends")
