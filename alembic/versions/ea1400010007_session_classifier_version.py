"""Track the RUZ assessment classifier used for each verified Session snapshot."""

import sqlalchemy as sa

from alembic import op

revision = "ea1400010007"
down_revision = "ea1400010006"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column(
        "curriculum_session_snapshots",
        sa.Column("classifier_version", sa.Integer(), nullable=False, server_default="0"),
    )


def downgrade():
    op.drop_column("curriculum_session_snapshots", "classifier_version")
