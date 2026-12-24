"""delivery address on confirmations and orders

Only adds two nullable columns. Older rows keep NULL, and the old version of the app keeps working with it.

Revision ID: 0006
Revises: 0005
"""

from alembic import op
import sqlalchemy as sa

revision = '0006'
down_revision = '0005'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column('confirmations', sa.Column('delivery_address', sa.Text(), nullable=True))
    op.add_column('orders', sa.Column('delivery_address', sa.Text(), nullable=True))


def downgrade() -> None:
    op.drop_column('orders', 'delivery_address')
    op.drop_column('confirmations', 'delivery_address')
