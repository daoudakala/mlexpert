"""Journaux créés automatiquement pour chaque entreprise.

Utilisé à la création d'une entreprise (`ServiceEntreprises.creer_entreprise`)
et par la migration qui rattrape les entreprises existantes. L'opération est
IDEMPOTENTE : un journal par défaut n'est créé que si l'entreprise n'a
encore AUCUN journal de ce type (banque, caisse, achats, ventes, opérations
diverses, report à nouveau), quel que soit son code — une entreprise qui a
déjà « Achat (ACH) » ne reçoit pas « Journal achat (AC) » en double. Un
journal existant n'est jamais modifié.

Seuls les types prévus par `TypeJournal` (et la contrainte CHECK de la table
`journaux`) peuvent être créés ici ; un nouveau type de journal (paie,
immobilisations…) demanderait d'abord une migration sur cette contrainte.
"""

import uuid

import sqlalchemy as sa
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.modules.comptabilite.models import Journal, TypeJournal

# (code, libellé, type)
JOURNAUX_PAR_DEFAUT: tuple[tuple[str, str, TypeJournal], ...] = (
    ("BQ", "Journal banque", TypeJournal.BANQUE),
    ("CA", "Journal caisse", TypeJournal.CAISSE),
    ("AC", "Journal achat", TypeJournal.ACHATS),
    ("VT", "Journal vente", TypeJournal.VENTES),
    ("OD", "Opérations diverses", TypeJournal.OPERATIONS_DIVERSES),
    ("RAN", "Report à nouveau", TypeJournal.A_NOUVEAUX),
)


def creer_journaux_par_defaut(db: Session, entreprise_id: uuid.UUID) -> list[Journal]:
    """Crée les journaux par défaut manquants ; retourne ceux créés."""
    existants = db.execute(
        select(Journal.code, Journal.type_journal).where(Journal.entreprise_id == entreprise_id)
    ).all()
    codes_existants = {code for code, _type in existants}
    types_existants = {type_journal for _code, type_journal in existants}

    # Base en cours de migration : la colonne `est_defaut` n'existe pas encore
    # (migration c7d4f1a9e260 rejouée sur une base neuve, avant c4f6a8b0d126).
    # On insère alors en SQL direct, sans passer par le modèle à jour.
    drapeau_present = sa.inspect(db.get_bind()).has_column("journaux", "est_defaut")

    crees: list[Journal] = []
    for code, libelle, type_journal in JOURNAUX_PAR_DEFAUT:
        if code in codes_existants or type_journal.value in types_existants:
            continue
        if not drapeau_present:
            db.execute(
                sa.text(
                    "INSERT INTO journaux (id, entreprise_id, code, libelle, type_journal, actif, cree_le, modifie_le) "
                    "VALUES (gen_random_uuid(), :e, :c, :l, :t, true, now(), now())"
                ),
                {"e": entreprise_id, "c": code, "l": libelle, "t": type_journal.value},
            )
            continue
        journal = Journal(
            entreprise_id=entreprise_id,
            code=code,
            libelle=libelle,
            type_journal=type_journal.value,
            actif=True,
            est_defaut=True,
        )
        db.add(journal)
        crees.append(journal)
    db.flush()
    return crees