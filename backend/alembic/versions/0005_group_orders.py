"""group orders: share links, who added which dish

Only adds: two tables and one nullable column. The old version of the app keeps working with it.

Revision ID: 0005
Revises: 0004
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql
# Same as 0001: block Supabase's web API path to these tables.
TABLES = ("group_orders", "cart_additions")

revision = '0005'
down_revision = '0004'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table('group_orders',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('user_id', sa.Integer(), nullable=False),
    sa.Column('token_hash', sa.Text(), nullable=False),
    sa.Column('expires_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('closed_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('window_start', sa.DateTime(timezone=True), nullable=False),
    sa.Column('window_requests', sa.Integer(), server_default=sa.text('0'), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.ForeignKeyConstraint(['user_id'], ['users.id'], name=op.f('fk_group_orders_user_id'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_group_orders')),
    sa.UniqueConstraint('token_hash', name=op.f('uq_group_orders_token_hash'))
    )
    op.create_index(op.f('ix_group_orders_user_id'), 'group_orders', ['user_id'], unique=False)
    op.create_table('cart_additions',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('group_id', sa.Integer(), nullable=False),
    sa.Column('cart_id', sa.Integer(), nullable=False),
    sa.Column('dish_id', sa.Text(), nullable=False),
    sa.Column('name', sa.Text(), nullable=False),
    sa.Column('qty', sa.Integer(), nullable=False),
    sa.CheckConstraint('qty > 0', name=op.f('ck_cart_additions_qty')),
    sa.ForeignKeyConstraint(['cart_id', 'dish_id'], ['cart_items.cart_id', 'cart_items.dish_id'], name=op.f('fk_cart_additions_cart_id'), ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['group_id'], ['group_orders.id'], name=op.f('fk_cart_additions_group_id'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_cart_additions'))
    )
    op.create_index(op.f('ix_cart_additions_cart_id'), 'cart_additions', ['cart_id'], unique=False)
    op.create_index(op.f('ix_cart_additions_group_id'), 'cart_additions', ['group_id'], unique=False)
    op.add_column('order_items', sa.Column('added_by', postgresql.JSONB(astext_type=sa.Text()), nullable=True))
    for table in TABLES:
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")


def downgrade() -> None:
    op.drop_column('order_items', 'added_by')
    op.drop_table('cart_additions')
    op.drop_table('group_orders')
