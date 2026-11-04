"""add ingestion fields and audit logs

Revision ID: 3c9a1f5e7d21
Revises: b7dc7f8b6952
Create Date: 2026-10-24 20:10:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '3c9a1f5e7d21'
down_revision: Union[str, Sequence[str], None] = 'b7dc7f8b6952'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    # New NOT NULL columns need a server default so existing rows are valid.
    op.add_column(
        'documents',
        sa.Column('content_hash', sa.String(length=64), nullable=True),
    )
    op.add_column(
        'documents',
        sa.Column(
            'ingestion_status',
            sa.String(length=20),
            nullable=False,
            server_default='pending',
        ),
    )
    op.add_column(
        'documents',
        sa.Column('ingestion_error', sa.Text(), nullable=True),
    )
    op.add_column(
        'documents',
        sa.Column(
            'chunk_count',
            sa.Integer(),
            nullable=False,
            server_default='0',
        ),
    )
    # The model supplies these values in Python, so drop the server defaults
    # again to keep the database schema identical to the model.
    op.alter_column('documents', 'ingestion_status', server_default=None)
    op.alter_column('documents', 'chunk_count', server_default=None)

    op.create_index(
        op.f('ix_documents_content_hash'),
        'documents',
        ['content_hash'],
        unique=False,
    )
    op.create_index(
        op.f('ix_documents_ingestion_status'),
        'documents',
        ['ingestion_status'],
        unique=False,
    )

    op.create_table(
        'audit_logs',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('user_id', sa.Integer(), nullable=True),
        sa.Column('action', sa.String(length=50), nullable=False),
        sa.Column('resource_type', sa.String(length=50), nullable=True),
        sa.Column('resource_id', sa.String(length=100), nullable=True),
        sa.Column('details', sa.JSON(), nullable=True),
        sa.Column('created_at', sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(['user_id'], ['users.id'], ondelete='SET NULL'),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index(op.f('ix_audit_logs_action'), 'audit_logs', ['action'], unique=False)
    op.create_index(op.f('ix_audit_logs_created_at'), 'audit_logs', ['created_at'], unique=False)
    op.create_index(op.f('ix_audit_logs_user_id'), 'audit_logs', ['user_id'], unique=False)


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_index(op.f('ix_audit_logs_user_id'), table_name='audit_logs')
    op.drop_index(op.f('ix_audit_logs_created_at'), table_name='audit_logs')
    op.drop_index(op.f('ix_audit_logs_action'), table_name='audit_logs')
    op.drop_table('audit_logs')

    op.drop_index(op.f('ix_documents_ingestion_status'), table_name='documents')
    op.drop_index(op.f('ix_documents_content_hash'), table_name='documents')
    op.drop_column('documents', 'chunk_count')
    op.drop_column('documents', 'ingestion_error')
    op.drop_column('documents', 'ingestion_status')
    op.drop_column('documents', 'content_hash')
