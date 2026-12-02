"""Exports Excel du module comptabilité : journal des écritures, plan
comptable, lettrages d'un compte.

Chaque fonction renvoie le contenu .xlsx (octets) ; les routes se trouvent
dans `router.py` et reprennent les mêmes filtres que les écrans. Les
écritures sont lues en lecture seule, sans effet de bord.
"""

import uuid
from datetime import date
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.exceptions import RessourceIntrouvable, ValidationMetier
from app.modules.comptabilite.models import Compte, Ecriture, Journal, LigneEcriture
from app.modules.comptabilite.repository import RepositoryComptes
from app.modules.comptabilite.service import ServiceComptabilite
from app.shared.export_excel import (
    classeur_vers_bytes,
    ecrire_feuille,
    ecrire_ligne_totaux,
    nouveau_classeur,
)

ZERO = Decimal("0")


def exporter_journal_ecritures(
    db: Session,
    entreprise_id: uuid.UUID,
    *,
    journal_id: uuid.UUID | None = None,
    exercice_id: uuid.UUID | None = None,
    date_debut: date | None = None,
    date_fin: date | None = None,
    statut: str | None = None,
) -> bytes:
    """Une ligne Excel par ligne d'écriture, triée par date puis numéro,
    avec les totaux débit/crédit en bas."""
    if date_debut and date_fin and date_debut > date_fin:
        raise ValidationMetier("La période demandée est inversée.")
    requete = (
        select(Ecriture, LigneEcriture, Journal.code, Compte.numero, Compte.libelle)
        .join(LigneEcriture, LigneEcriture.ecriture_id == Ecriture.id)
        .join(Journal, Journal.id == Ecriture.journal_id)
        .join(Compte, Compte.id == LigneEcriture.compte_id)
        .where(Ecriture.entreprise_id == entreprise_id)
        .order_by(Ecriture.date_ecriture, Ecriture.numero, LigneEcriture.id)
    )
    if journal_id:
        requete = requete.where(Ecriture.journal_id == journal_id)
    if exercice_id:
        requete = requete.where(Ecriture.exercice_id == exercice_id)
    if date_debut:
        requete = requete.where(Ecriture.date_ecriture >= date_debut)
    if date_fin:
        requete = requete.where(Ecriture.date_ecriture <= date_fin)
    if statut:
        requete = requete.where(Ecriture.statut == statut)

    lignes: list[list[object]] = []
    total_debit = total_credit = ZERO
    for ecriture, ligne, code_journal, numero_compte, libelle_compte in db.execute(requete).all():
        total_debit += ligne.debit
        total_credit += ligne.credit
        lignes.append(
            [
                ecriture.date_ecriture,
                code_journal,
                ecriture.numero or "",
                ecriture.reference_piece or "",
                ecriture.libelle,
                numero_compte,
                libelle_compte,
                ligne.libelle or "",
                ligne.debit,
                ligne.credit,
                ligne.code_lettrage or "",
                "Validée" if ecriture.statut == "validee" else "Brouillon",
            ]
        )

    classeur = nouveau_classeur()
    feuille = classeur.create_sheet("Journal")
    ecrire_feuille(
        feuille,
        colonnes=[
            "Date", "Journal", "N° de pièce", "Référence", "Libellé de l'écriture", "Compte",
            "Intitulé du compte", "Libellé de la ligne", "Débit", "Crédit", "Lettre", "Statut",
        ],
        lignes=lignes,
        titre="Journal des écritures",
    )
    ecrire_ligne_totaux(
        feuille,
        ligne=3 + len(lignes) + 2,
        valeurs=["", "", "", "", "", "", "", "Totaux", total_debit, total_credit],
    )
    feuille.column_dimensions["E"].width = 40
    feuille.column_dimensions["G"].width = 40
    return classeur_vers_bytes(classeur)


def exporter_plan_comptable(db: Session, entreprise_id: uuid.UUID) -> bytes:
    comptes = RepositoryComptes(db, entreprise_id).lister(actifs_seulement=False, limite=100_000)
    comptes = sorted(comptes, key=lambda c: c.numero)
    classeur = nouveau_classeur()
    feuille = classeur.create_sheet("Plan comptable")
    ecrire_feuille(
        feuille,
        colonnes=["Numéro", "Libellé", "Classe", "Collectif", "Statut"],
        lignes=[
            [c.numero, c.libelle, c.classe, "Oui" if c.est_collectif else "Non",
             "Actif" if c.actif else "Désactivé"]
            for c in comptes
        ],
        titre=f"Plan comptable — {len(comptes)} compte(s)",
    )
    feuille.column_dimensions["B"].width = 60
    return classeur_vers_bytes(classeur)


def exporter_lettrages(
    db: Session,
    entreprise_id: uuid.UUID,
    *,
    compte_id: uuid.UUID,
    tiers_id: uuid.UUID | None = None,
) -> bytes:
    """Lignes lettrées (regroupées par lettre) puis lignes non lettrées d'un
    compte (écritures validées), avec le solde restant à lettrer."""
    service = ServiceComptabilite(db, entreprise_id)
    compte = db.get(Compte, compte_id)
    if compte is None:
        raise RessourceIntrouvable("Compte introuvable.")
    lignes = service.lister_lignes_lettrage(compte_id, tiers_id=tiers_id, lettrees=None)
    lettrees = sorted((l for l in lignes if l.code_lettrage), key=lambda l: (len(l.code_lettrage), l.code_lettrage, l.date_ecriture))
    non_lettrees = [l for l in lignes if not l.code_lettrage]

    def ligne_excel(l) -> list[object]:
        return [
            l.code_lettrage or "", l.date_ecriture, l.code_journal or "", l.numero or "",
            l.reference_piece or "", l.libelle_ligne or l.libelle_ecriture, l.debit, l.credit,
        ]

    reste = sum((l.debit - l.credit for l in non_lettrees), ZERO)
    classeur = nouveau_classeur()
    feuille = classeur.create_sheet("Lettrage")
    ecrire_feuille(
        feuille,
        colonnes=["Lettre", "Date", "Journal", "N° de pièce", "Référence", "Libellé", "Débit", "Crédit"],
        lignes=[ligne_excel(l) for l in lettrees] + [ligne_excel(l) for l in non_lettrees],
        titre=f"Lettrage du compte {compte.numero} — {compte.libelle}",
    )
    ecrire_ligne_totaux(
        feuille,
        ligne=3 + len(lignes) + 2,
        valeurs=["", "", "", "", "", f"Solde des lignes non lettrées ({len(non_lettrees)})", reste, ""],
    )
    feuille.column_dimensions["F"].width = 45
    return classeur_vers_bytes(classeur)