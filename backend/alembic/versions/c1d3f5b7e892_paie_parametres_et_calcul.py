"""Paie : paramètres par entreprise et calcul automatique du bulletin.

- table `parametres_paie` (taux, plafonds, barème ITS, réductions pour
  charges de famille) ;
- `bulletins_paie.charges_employeur` et `bulletins_paie.calcul` (copie figée
  du calcul détaillé, nulle pour les bulletins saisis à la main).

Revision ID: c1d3f5b7e892
Revises: b9e1f3a5c671
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "c1d3f5b7e892"
down_revision = "b9e1f3a5c671"
branch_labels = None
depends_on = None

TAUX = [
    "cnps_retraite_salarie",
    "cnps_retraite_employeur",
    "prestations_familiales",
    "maternite",
    "accident_travail",
    "part_patronale_is",
    "taxe_apprentissage",
    "taxe_formation_continue",
]
PLAFONDS = ["plafond_retraite", "plafond_pf_maternite_at", "plafond_exoneration_transport"]


def upgrade() -> None:
    colonnes = [
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "entreprise_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("entreprises.id", ondelete="CASCADE"),
            nullable=False,
            index=True,
        ),
    ]
    colonnes += [sa.Column(c, sa.Numeric(7, 4), nullable=False) for c in TAUX]
    colonnes += [sa.Column(c, sa.Numeric(14, 2), nullable=False) for c in PLAFONDS]
    colonnes += [
        sa.Column("bareme_its", postgresql.JSONB(), nullable=False),
        sa.Column("reduction_parts", postgresql.JSONB(), nullable=False),
        sa.Column("cree_le", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("modifie_le", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("entreprise_id", name="uq_parametres_paie_entreprise_id"),
    ]
    op.create_table("parametres_paie", *colonnes)

    op.add_column(
        "bulletins_paie",
        sa.Column("charges_employeur", sa.Numeric(14, 2), nullable=False, server_default="0"),
    )
    op.add_column("bulletins_paie", sa.Column("calcul", postgresql.JSONB(), nullable=True))


def downgrade() -> None:
    op.drop_column("bulletins_paie", "calcul")
    op.drop_column("bulletins_paie", "charges_employeur")
    op.drop_table("parametres_paie")