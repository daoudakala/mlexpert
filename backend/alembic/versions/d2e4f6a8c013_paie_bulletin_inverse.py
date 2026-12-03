"""Paie V6 : bulletin inverse.

Un bulletin validé ne se modifie ni ne se supprime : il se corrige par un
bulletin inverse. Ajoute `bulletin_origine_id` (l'inverse pointe vers le
bulletin corrigé) et `est_annule` (le bulletin corrigé est marqué annulé), et
remplace l'unicité (employé, période) par une unicité limitée aux bulletins
actifs — sinon le bulletin corrigé ne pourrait pas être ressaisi sur la même
période.

Revision ID: d2e4f6a8c013
Revises: c1d3f5b7e892
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "d2e4f6a8c013"
down_revision = "c1d3f5b7e892"
branch_labels = None
depends_on = None

COLONNES_UNIQUES = ["employe_id", "periode_debut", "periode_fin"]


def upgrade() -> None:
    op.add_column(
        "bulletins_paie",
        sa.Column(
            "bulletin_origine_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("bulletins_paie.id", ondelete="RESTRICT"),
            nullable=True,
        ),
    )
    op.add_column(
        "bulletins_paie",
        sa.Column("est_annule", sa.Boolean(), nullable=False, server_default=sa.false()),
    )
    # Retrouve la contrainte d'unicité existante quel que soit son nom.
    inspecteur = sa.inspect(op.get_bind())
    for contrainte in inspecteur.get_unique_constraints("bulletins_paie"):
        if list(contrainte["column_names"]) == COLONNES_UNIQUES:
            op.drop_constraint(contrainte["name"], "bulletins_paie", type_="unique")
    op.create_index(
        "uq_bulletins_paie_actif",
        "bulletins_paie",
        COLONNES_UNIQUES,
        unique=True,
        postgresql_where=sa.text("bulletin_origine_id IS NULL AND est_annule = false"),
    )


def downgrade() -> None:
    op.drop_index("uq_bulletins_paie_actif", table_name="bulletins_paie")
    op.create_unique_constraint(
        "uq_bulletins_paie_employe_id_periode_debut_periode_fin", "bulletins_paie", COLONNES_UNIQUES
    )
    op.drop_column("bulletins_paie", "est_annule")
    op.drop_column("bulletins_paie", "bulletin_origine_id")