"""Exercices : réparer le lien `exercice_precedent_id`.

Un ancien défaut de l'écran de création pouvait lier un exercice à un exercice
plus RÉCENT (N et N-1 inversés dans le tableau de bord, report à nouveau
impossible). Pour chaque exercice, le lien est recalculé par les dates : le
dernier exercice de la même entreprise qui se termine avant son début (aucun
lien s'il n'y en a pas). Ne modifie que les liens qui diffèrent.

Revision ID: e6b8c0d2f348
Revises: d5a7b9c1e237
"""

import sqlalchemy as sa
from alembic import op

revision = "e6b8c0d2f348"
down_revision = "d5a7b9c1e237"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        sa.text(
            """
            UPDATE exercices e
            SET exercice_precedent_id = p.id
            FROM (
                SELECT e2.id AS exercice_id,
                       (SELECT x.id FROM exercices x
                        WHERE x.entreprise_id = e2.entreprise_id AND x.date_fin < e2.date_debut
                        ORDER BY x.date_fin DESC LIMIT 1) AS id
                FROM exercices e2
            ) p
            WHERE e.id = p.exercice_id
              AND e.exercice_precedent_id IS DISTINCT FROM p.id
            """
        )
    )


def downgrade() -> None:
    pass