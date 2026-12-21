"""add voided_at to confirmations

Revision ID: 0002
Revises: 0001
"""

from alembic import op
import sqlalchemy as sa

revision = '0002'
down_revision = '0001'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column('confirmations', sa.Column('voided_at', sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    op.drop_column('confirmations', 'voided_at')
