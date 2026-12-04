"""V7 : inventaires de caisse (décompte physique par coupure).

Revision ID: f4a6b8c0e235
Revises: e3f5a7b9d124
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "f4a6b8c0e235"
down_revision = "e3f5a7b9d124"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "inventaires_caisse",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("entreprise_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("entreprises.id", ondelete="CASCADE"), nullable=False, index=True),
        sa.Column("exercice_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("exercices.id", ondelete="RESTRICT"), nullable=False, index=True),
        sa.Column("compte_comptable_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("comptes.id", ondelete="RESTRICT"), nullable=False, index=True),
        sa.Column("date_inventaire", sa.Date(), nullable=False),
        sa.Column("type_inventaire", sa.String(20), nullable=False),
        sa.Column("solde_theorique", sa.Numeric(18, 2), nullable=False),
        sa.Column("solde_physique", sa.Numeric(18, 2), nullable=False),
        sa.Column("ecart", sa.Numeric(18, 2), nullable=False),
        sa.Column("detail", postgresql.JSONB(), nullable=False),
        sa.Column("commentaire", sa.Text(), nullable=True),
        sa.Column("auteur_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("cree_le", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("modifie_le", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint("solde_physique >= 0", name="ck_inventaires_caisse_physique_positif"),
    )


def downgrade() -> None:
    op.drop_table("inventaires_caisse")