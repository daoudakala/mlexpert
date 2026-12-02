"""Balance auxiliaire : comptes de tiers (clients 41, fournisseurs 40).

Pour chaque compte collectif, une ligne par tiers avec à-nouveaux, mouvements
et solde (débit/crédit), puis un sous-total par compte collectif et un total
général. Les lignes d'un compte de tiers sans tiers affecté apparaissent sous
« Sans tiers (non affecté) », de sorte que les totaux concordent avec la
balance générale. Filtrable par période, rôle (client/fournisseur/tous) et
recherche (code ou nom), exportable en Excel.
"""

import uuid
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal

from sqlalchemy.orm import Session

from app.core.exceptions import RessourceIntrouvable, ValidationMetier
from app.modules.dashboards.balance import TotauxBalance, _ajouter, _valeurs
from app.modules.dashboards.repository import RepositoryReporting
from app.modules.entreprises.models import Entreprise
from app.modules.exercices.models import Exercice
from app.modules.exercices.repository import RepositoryExercice
from app.shared.export_excel import (
    classeur_vers_bytes,
    ecrire_feuille,
    ecrire_ligne_totaux,
    nouveau_classeur,
)

ZERO = Decimal("0")
ROLES = ("client", "fournisseur", "tous")
LIBELLE_SANS_TIERS = "Sans tiers (non affecté)"


@dataclass
class LigneBalanceAuxiliaire:
    tiers_id: uuid.UUID | None
    code: str
    nom: str
    a_nouveau_debit: Decimal
    a_nouveau_credit: Decimal
    mouvement_debit: Decimal
    mouvement_credit: Decimal
    solde_debit: Decimal
    solde_credit: Decimal


@dataclass
class GroupeCompteAuxiliaire:
    compte_id: uuid.UUID
    numero: str
    libelle: str
    lignes: list[LigneBalanceAuxiliaire] = field(default_factory=list)
    totaux: TotauxBalance = field(default_factory=TotauxBalance)


@dataclass
class BalanceAuxiliaire:
    exercice_id: uuid.UUID
    date_debut: date
    date_fin: date
    role: str
    groupes: list[GroupeCompteAuxiliaire] = field(default_factory=list)
    totaux: TotauxBalance = field(default_factory=TotauxBalance)


LigneBrute = tuple[
    uuid.UUID, str, str, uuid.UUID | None, str | None, str | None,
    Decimal, Decimal, Decimal, Decimal,
]


def construire_balance_auxiliaire(
    lignes_brutes: list[LigneBrute],
    *,
    exercice_id: uuid.UUID,
    date_debut: date,
    date_fin: date,
    role: str,
    recherche: str | None = None,
) -> BalanceAuxiliaire:
    """Regroupe par compte collectif puis par tiers. Une ligne entièrement à
    zéro est omise ; `recherche` filtre sur code ou nom du tiers."""
    balance = BalanceAuxiliaire(
        exercice_id=exercice_id, date_debut=date_debut, date_fin=date_fin, role=role
    )
    terme = (recherche or "").strip().lower()
    groupes: dict[uuid.UUID, GroupeCompteAuxiliaire] = {}

    for compte_id, numero, libelle, tiers_id, code, nom, an_d, an_c, mv_d, mv_c in lignes_brutes:
        if an_d == an_c == mv_d == mv_c == ZERO:
            continue
        code_txt = code or ""
        nom_txt = nom if tiers_id is not None else LIBELLE_SANS_TIERS
        if terme and terme not in code_txt.lower() and terme not in (nom_txt or "").lower():
            continue
        net = (an_d - an_c) + (mv_d - mv_c)
        ligne = LigneBalanceAuxiliaire(
            tiers_id=tiers_id,
            code=code_txt,
            nom=nom_txt or "",
            a_nouveau_debit=an_d,
            a_nouveau_credit=an_c,
            mouvement_debit=mv_d,
            mouvement_credit=mv_c,
            solde_debit=net if net > 0 else ZERO,
            solde_credit=-net if net < 0 else ZERO,
        )
        groupe = groupes.get(compte_id)
        if groupe is None:
            groupe = GroupeCompteAuxiliaire(compte_id=compte_id, numero=numero, libelle=libelle)
            groupes[compte_id] = groupe
            balance.groupes.append(groupe)
        groupe.lignes.append(ligne)
        _ajouter(groupe.totaux, ligne)  # type: ignore[arg-type]
        _ajouter(balance.totaux, ligne)  # type: ignore[arg-type]

    for groupe in balance.groupes:
        groupe.lignes.sort(key=lambda l: (l.tiers_id is None, l.code, l.nom))
    return balance


class ServiceBalanceAuxiliaire:
    def __init__(self, db: Session, entreprise_id: uuid.UUID) -> None:
        self.reporting = RepositoryReporting(db, entreprise_id)
        self.exercices = RepositoryExercice(db, entreprise_id)

    def balance_auxiliaire(
        self,
        exercice_id: uuid.UUID,
        *,
        date_debut: date | None = None,
        date_fin: date | None = None,
        role: str = "tous",
        recherche: str | None = None,
    ) -> BalanceAuxiliaire:
        exercice = self.exercices.obtenir(exercice_id)
        if exercice is None:
            raise RessourceIntrouvable("Exercice introuvable.")
        if role not in ROLES:
            raise ValidationMetier("Le rôle doit être « client », « fournisseur » ou « tous ».")
        debut = max(date_debut, exercice.date_debut) if date_debut else exercice.date_debut
        fin = min(date_fin, exercice.date_fin) if date_fin else exercice.date_fin
        if debut > fin:
            raise ValidationMetier("La période demandée est en dehors de l'exercice ou inversée.")
        brutes = self.reporting.totaux_balance_auxiliaire(
            exercice_id, date_debut=debut, date_fin=fin, role=role
        )
        return construire_balance_auxiliaire(
            brutes, exercice_id=exercice_id, date_debut=debut, date_fin=fin,
            role=role, recherche=recherche,
        )


ENTETES_EXPORT = [
    "Compte collectif",
    "Code tiers",
    "Nom du tiers",
    "À nouveau débit",
    "À nouveau crédit",
    "Mouvements débit",
    "Mouvements crédit",
    "Solde débit",
    "Solde crédit",
]
TITRES_ROLE = {"client": "clients", "fournisseur": "fournisseurs", "tous": "clients et fournisseurs"}


def exporter_balance_auxiliaire(
    *, entreprise: Entreprise, exercice: Exercice, balance: BalanceAuxiliaire
) -> bytes:
    classeur = nouveau_classeur()
    feuille = classeur.create_sheet("Balance auxiliaire")
    titre = (
        f"{entreprise.raison_sociale} — Balance auxiliaire {TITRES_ROLE[balance.role]} du "
        f"{balance.date_debut:%d/%m/%Y} au {balance.date_fin:%d/%m/%Y} "
        f"(exercice {exercice.date_debut:%Y}-{exercice.date_fin:%Y})"
    )
    lignes = []
    for g in balance.groupes:
        for l in g.lignes:
            lignes.append([
                f"{g.numero} {g.libelle}", l.code, l.nom, l.a_nouveau_debit, l.a_nouveau_credit,
                l.mouvement_debit, l.mouvement_credit, l.solde_debit, l.solde_credit,
            ])
    ecrire_feuille(feuille, colonnes=ENTETES_EXPORT, lignes=lignes, titre=titre)

    ligne = 3 + len(lignes) + 2
    for g in balance.groupes:
        ecrire_ligne_totaux(feuille, ligne=ligne, valeurs=[f"Total {g.numero}", "", g.libelle, *_valeurs(g.totaux)])
        ligne += 1
    ecrire_ligne_totaux(feuille, ligne=ligne + 1, valeurs=["Total général", "", "", *_valeurs(balance.totaux)])
    feuille.column_dimensions["A"].width = 38
    feuille.column_dimensions["C"].width = 40
    return classeur_vers_bytes(classeur)