"""V7 : personnalisation des comptes du plan global par entreprise
(libelle propre, masquage reversible).

Revision ID: a5b7c9d1e346
Revises: f4a6b8c0e235
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "a5b7c9d1e346"
down_revision = "f4a6b8c0e235"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "comptes_entreprise",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("entreprise_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("entreprises.id", ondelete="CASCADE"), nullable=False, index=True),
        sa.Column("compte_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("comptes.id", ondelete="CASCADE"), nullable=False, index=True),
        sa.Column("libelle", sa.String(255), nullable=True),
        sa.Column("masque", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("cree_le", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("modifie_le", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("entreprise_id", "compte_id", name="uq_comptes_entreprise_entreprise_compte"),
    )


def downgrade() -> None:
    op.drop_table("comptes_entreprise")