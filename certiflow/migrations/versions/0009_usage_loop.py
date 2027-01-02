"""fix-loop round per model call

Revision ID: 0009
Revises: 0008
Create Date: 2027-01-02 00:00:00
"""
from alembic import op
import sqlalchemy as sa


revision = '0009'
down_revision = '0008'
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table('llm_usage', schema=None) as batch_op:
        batch_op.add_column(sa.Column('loop', sa.Integer(), nullable=True))


def downgrade():
    with op.batch_alter_table('llm_usage', schema=None) as batch_op:
        batch_op.drop_column('loop')
