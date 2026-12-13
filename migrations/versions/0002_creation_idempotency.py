"""Persist user/operation-scoped request creation identities."""
from alembic import op
import sqlalchemy as sa

revision='0002'
down_revision='0001'
branch_labels=None
depends_on=None


def upgrade():
    op.create_table('creation_operations',
        sa.Column('owner',sa.String(),primary_key=True),
        sa.Column('operation',sa.String(),primary_key=True),
        sa.Column('idem_key',sa.String(),primary_key=True),
        sa.Column('payload_hash',sa.String(),nullable=False),
        sa.Column('response',sa.Text()),
        sa.Column('created',sa.String(),nullable=False))


def downgrade():
    op.drop_table('creation_operations')
