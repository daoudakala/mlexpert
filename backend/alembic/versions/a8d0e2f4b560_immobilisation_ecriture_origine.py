"""Immobilisations : lien durable vers l'écriture d'origine.

`immobilisations.ecriture_acquisition_id` retient l'écriture d'où la fiche a
été reprise automatiquement. Contrairement à `ligne_acquisition_id` (remis à
NULL si les lignes de l'écriture sont remplacées), il permet de retrouver la
fiche et d'éviter les doublons quand l'écriture est modifiée.

Les fiches déjà reprises sont complétées depuis leur ligne d'acquisition.

Revision ID: a8d0e2f4b560
Revises: f7c9d1e3a459
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "a8d0e2f4b560"
down_revision = "f7c9d1e3a459"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "immobilisations",
        sa.Column("ecriture_acquisition_id", postgresql.UUID(as_uuid=True), nullable=True),
    )
    op.create_foreign_key(
        "fk_immobilisations_ecriture_acquisition_id",
        "immobilisations",
        "ecritures",
        ["ecriture_acquisition_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_index(
        "ix_immobilisations_ecriture_acquisition_id", "immobilisations", ["ecriture_acquisition_id"]
    )
    op.execute(
        """
        UPDATE immobilisations i
        SET ecriture_acquisition_id = l.ecriture_id
        FROM lignes_ecriture l
        WHERE i.ligne_acquisition_id = l.id AND i.ecriture_acquisition_id IS NULL
        """
    )


def downgrade() -> None:
    op.drop_index("ix_immobilisations_ecriture_acquisition_id", table_name="immobilisations")
    op.drop_constraint("fk_immobilisations_ecriture_acquisition_id", "immobilisations", type_="foreignkey")
    op.drop_column("immobilisations", "ecriture_acquisition_id")