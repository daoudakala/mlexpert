"""Journaux : drapeau « par défaut » et compte de trésorerie lié.

- `est_defaut` : journaux fournis par le système (non supprimables). Les
  journaux déjà existants : le plus ancien de chaque type, par entreprise,
  est considéré comme fourni par défaut ; les autres (créés ensuite) sont
  supprimables s'ils sont vides.
- `compte_tresorerie_id` : compte 5211xx / 5711xx lié à un journal de banque
  ou de caisse créé par l'utilisateur.

Revision ID: c4f6a8b0d126
Revises: a2d4f6b8c015
"""

import sqlalchemy as sa
from alembic import op

revision = "c4f6a8b0d126"
down_revision = "a2d4f6b8c015"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("journaux", sa.Column("est_defaut", sa.Boolean(), nullable=False, server_default=sa.text("false")))
    op.add_column("journaux", sa.Column("compte_tresorerie_id", sa.UUID(), nullable=True))
    op.create_foreign_key(
        "fk_journaux_compte_tresorerie", "journaux", "comptes", ["compte_tresorerie_id"], ["id"], ondelete="SET NULL"
    )
    op.execute(
        sa.text(
            """
            UPDATE journaux SET est_defaut = true
            WHERE id IN (
                SELECT DISTINCT ON (entreprise_id, type_journal) id
                FROM journaux
                ORDER BY entreprise_id, type_journal, cree_le, id
            )
            """
        )
    )


def downgrade() -> None:
    op.drop_constraint("fk_journaux_compte_tresorerie", "journaux", type_="foreignkey")
    op.drop_column("journaux", "compte_tresorerie_id")
    op.drop_column("journaux", "est_defaut")