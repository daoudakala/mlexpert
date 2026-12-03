"""Règles métier du module tresorerie.

`ServiceTresorerie` : construit avec `(db, entreprise_id)`, comme
`ServiceComptabilite`. Gère les comptes bancaires, les relevés (+ leurs
lignes) et le rapprochement.

Convention de rapprochement — point le plus délicat du module, à bien
avoir en tête : `LigneReleve.debit`/`credit` suit la convention d'un
relevé bancaire tel qu'il est imprimé (colonne "Débit" = sortie d'argent,
colonne "Crédit" = entrée), alors que `LigneEcriture.debit`/`credit` suit
la convention comptable usuelle sur le compte bancaire lui-même, qui est
un compte d'actif (classe 5) : un débit l'augmente (entrée), un crédit le
diminue (sortie). Les deux conventions sont donc MIROIR l'une de l'autre
sur ce point précis (une entrée bancaire est un crédit côté relevé mais un
débit côté écriture) — c'est la réalité du rapprochement bancaire, pas une
incohérence du modèle. `rapprocher` compare donc :
    (somme crédits relevé - somme débits relevé)
contre :
    (somme débits écriture - somme crédits écriture)
— les deux expriment la même chose : la variation nette de trésorerie sur
les lignes sélectionnées.

`ReleveBancaire` n'a pas d'immuabilité façon `Ecriture` (voir models.py) :
`modifier_releve`/`supprimer_releve` refusent seulement de toucher à une
ligne déjà rapprochée (`code_lettrage` renseigné), pour ne pas casser un
rapprochement existant sans passer par `annuler_rapprochement`.
"""

import uuid
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from sqlalchemy import case, func, select
from sqlalchemy.orm import Session

from app.core.exceptions import Conflit, RessourceIntrouvable, ValidationMetier
from app.modules.comptabilite.models import (
    Compte,
    Ecriture,
    Journal,
    LigneEcriture,
    StatutEcriture,
    TypeJournal,
)
from app.modules.comptabilite.repository import RepositoryComptes, RepositoryJournaux, RepositoryLignesEcriture
from app.modules.exercices.repository import RepositoryExercice
from app.modules.journal_activite.models import TypeAction
from app.modules.journal_activite.service import ServiceJournalActivite
from app.modules.tresorerie.models import CompteBancaire, LigneReleve, ReleveBancaire
from app.modules.tresorerie.repository import (
    RepositoryComptesBancaires,
    RepositoryLignesReleve,
    RepositoryRelevesBancaires,
)

TYPES_JOURNAL_TRESORERIE = ("banque", "caisse")
CLASSE_COMPTE_TRESORERIE = 5


@dataclass
class LigneReleveSaisie:
    """Une ligne de relevé saisie côté appelant (voir `LigneSaisie`,
    l'équivalent côté `comptabilite`, pour le même choix de conception)."""

    date_operation: date
    libelle: str
    debit: Decimal = Decimal("0")
    credit: Decimal = Decimal("0")
    reference: str | None = None


class ServiceTresorerie:
    def __init__(self, db: Session, entreprise_id: uuid.UUID) -> None:
        self.db = db
        self.entreprise_id = entreprise_id
        self.comptes_bancaires = RepositoryComptesBancaires(db, entreprise_id)
        self.releves = RepositoryRelevesBancaires(db, entreprise_id)
        self.lignes_releve = RepositoryLignesReleve(db, entreprise_id)
        self.journaux = RepositoryJournaux(db, entreprise_id)
        self.comptes = RepositoryComptes(db, entreprise_id)
        self.lignes_ecriture = RepositoryLignesEcriture(db, entreprise_id)
        self.journal_activite = ServiceJournalActivite(db)

    # --- Comptes bancaires ---------------------------------------------------

    def creer_compte_bancaire(
        self,
        *,
        auteur_id: uuid.UUID,
        journal_id: uuid.UUID,
        compte_comptable_id: uuid.UUID,
        libelle: str,
        banque: str | None = None,
        numero_compte: str | None = None,
        iban: str | None = None,
        solde_initial: Decimal = Decimal("0"),
    ) -> CompteBancaire:
        journal = self.journaux.obtenir(journal_id)
        if journal is None:
            raise RessourceIntrouvable("Journal introuvable.")
        if journal.type_journal not in TYPES_JOURNAL_TRESORERIE:
            raise ValidationMetier(
                "Un compte bancaire doit être rattaché à un journal de type "
                "banque ou caisse."
            )
        if self.comptes_bancaires.obtenir_par_journal(journal_id) is not None:
            raise Conflit("Ce journal est déjà rattaché à un compte bancaire.")

        compte = self.comptes.obtenir(compte_comptable_id)
        if compte is None:
            raise RessourceIntrouvable("Compte comptable introuvable.")
        if compte.classe != CLASSE_COMPTE_TRESORERIE:
            raise ValidationMetier(
                "Le compte comptable d'un compte bancaire doit être un compte "
                "de trésorerie (classe 5)."
            )

        compte_bancaire = CompteBancaire(
            journal_id=journal_id,
            compte_comptable_id=compte_comptable_id,
            libelle=libelle,
            banque=banque,
            numero_compte=numero_compte,
            iban=iban,
            solde_initial=solde_initial,
        )
        self.comptes_bancaires.ajouter(compte_bancaire)
        self.journal_activite.enregistrer(
            module="tresorerie",
            type_action=TypeAction.CREER,
            utilisateur_id=auteur_id,
            entreprise_id=self.entreprise_id,
            type_objet="CompteBancaire",
            objet_id=compte_bancaire.id,
            description=f"Création du compte bancaire '{libelle}'.",
            valeurs_apres={"libelle": libelle, "journal_id": str(journal_id)},
        )
        return compte_bancaire

    def desactiver_compte_bancaire(self, compte_bancaire_id: uuid.UUID, *, auteur_id: uuid.UUID) -> None:
        compte_bancaire = self._obtenir_compte_bancaire_ou_lever(compte_bancaire_id)
        if not compte_bancaire.actif:
            raise ValidationMetier("Ce compte bancaire est déjà désactivé.")
        compte_bancaire.actif = False
        self.db.flush()
        self.journal_activite.enregistrer(
            module="tresorerie",
            type_action=TypeAction.ARCHIVER,
            utilisateur_id=auteur_id,
            entreprise_id=self.entreprise_id,
            type_objet="CompteBancaire",
            objet_id=compte_bancaire.id,
            description=f"Désactivation du compte bancaire '{compte_bancaire.libelle}'.",
            valeurs_avant={"actif": True},
            valeurs_apres={"actif": False},
        )

    def obtenir_compte_bancaire(self, compte_bancaire_id: uuid.UUID) -> CompteBancaire:
        return self._obtenir_compte_bancaire_ou_lever(compte_bancaire_id)

    def lister_comptes_bancaires(self, *, actifs_seulement: bool = True) -> list[CompteBancaire]:
        return self.comptes_bancaires.lister(actifs_seulement=actifs_seulement)

    def reactiver_compte_bancaire(self, compte_bancaire_id: uuid.UUID, *, auteur_id: uuid.UUID) -> None:
        compte_bancaire = self._obtenir_compte_bancaire_ou_lever(compte_bancaire_id)
        if compte_bancaire.actif:
            raise ValidationMetier("Ce compte bancaire est déjà actif.")
        compte_bancaire.actif = True
        self.db.flush()
        self.journal_activite.enregistrer(
            module="tresorerie",
            type_action=TypeAction.MODIFIER,
            utilisateur_id=auteur_id,
            entreprise_id=self.entreprise_id,
            type_objet="CompteBancaire",
            objet_id=compte_bancaire.id,
            description=f"Réactivation du compte bancaire '{compte_bancaire.libelle}'.",
            valeurs_avant={"actif": False},
            valeurs_apres={"actif": True},
        )

    def modifier_compte_bancaire(
        self,
        compte_bancaire_id: uuid.UUID,
        *,
        auteur_id: uuid.UUID,
        champs: dict,
    ) -> CompteBancaire:
        """Modifie libellé, banque, n° de compte, IBAN, solde initial. Le
        journal et le compte comptable ne changent pas (ils portent déjà
        des écritures)."""
        compte_bancaire = self._obtenir_compte_bancaire_ou_lever(compte_bancaire_id)
        avant = {}
        for cle in ("libelle", "banque", "numero_compte", "iban", "solde_initial"):
            if cle in champs:
                avant[cle] = str(getattr(compte_bancaire, cle))
                setattr(compte_bancaire, cle, champs[cle])
        self.db.flush()
        self.journal_activite.enregistrer(
            module="tresorerie",
            type_action=TypeAction.MODIFIER,
            utilisateur_id=auteur_id,
            entreprise_id=self.entreprise_id,
            type_objet="CompteBancaire",
            objet_id=compte_bancaire.id,
            description=f"Modification du compte bancaire '{compte_bancaire.libelle}'.",
            valeurs_avant=avant,
            valeurs_apres={k: str(v) for k, v in champs.items()},
        )
        return compte_bancaire

    # --- Vue unique : synchronisation avec le plan comptable --------------------

    def synchroniser_depuis_plan(self, *, auteur_id: uuid.UUID) -> int:
        """Rattache automatiquement à un compte bancaire chaque compte de
        banque (52x) ou de caisse (57x) du plan qui n'en a pas encore. Aucun
        paramétrage : le journal est retrouvé (ou créé) tout seul.

        Un compte du catalogue global n'est retenu que s'il porte déjà des
        écritures ; un compte propre à l'entreprise l'est toujours. Les
        comptes « en-têtes » (qui ont des sous-comptes) sont ignorés.
        Idempotent. Retourne le nombre de comptes bancaires créés."""
        enfants = select(Compte.compte_parent_id).where(Compte.compte_parent_id.is_not(None))
        avec_ecritures = (
            select(LigneEcriture.compte_id)
            .join(Ecriture, LigneEcriture.ecriture_id == Ecriture.id)
            .where(Ecriture.entreprise_id == self.entreprise_id)
        )
        deja = select(CompteBancaire.compte_comptable_id).where(
            CompteBancaire.entreprise_id == self.entreprise_id
        )
        requete = (
            select(Compte)
            .where(
                Compte.classe == CLASSE_COMPTE_TRESORERIE,
                Compte.actif.is_(True),
                (Compte.numero.like("52%")) | (Compte.numero.like("57%")),
                func.length(Compte.numero) >= 4,
                Compte.id.not_in(enfants),
                Compte.id.not_in(deja),
                (Compte.entreprise_id == self.entreprise_id)
                | (Compte.entreprise_id.is_(None) & Compte.id.in_(avec_ecritures)),
            )
            .order_by(Compte.numero)
        )
        manquants = list(self.db.scalars(requete).all())
        crees = 0
        for compte in manquants:
            type_journal = (
                TypeJournal.CAISSE.value if compte.numero.startswith("57") else TypeJournal.BANQUE.value
            )
            journal = self._journal_pour_compte(compte, type_journal)
            self.comptes_bancaires.ajouter(
                CompteBancaire(
                    journal_id=journal.id,
                    compte_comptable_id=compte.id,
                    libelle=compte.libelle,
                    solde_initial=Decimal("0"),
                    actif=True,
                )
            )
            crees += 1
        if crees:
            self.db.flush()
            self.journal_activite.enregistrer(
                module="tresorerie",
                type_action=TypeAction.CREER,
                utilisateur_id=auteur_id,
                entreprise_id=self.entreprise_id,
                type_objet="CompteBancaire",
                description=f"Rattachement automatique de {crees} compte(s) de trésorerie du plan comptable.",
                valeurs_apres={"nombre": crees},
            )
        return crees

    def _journal_pour_compte(self, compte: Compte, type_journal: str) -> Journal:
        """Journal de banque/caisse libre à associer à ce compte : celui qui
        pointe déjà sur lui, sinon un journal du bon type sans compte
        bancaire, sinon un nouveau journal."""
        deja_pris = select(CompteBancaire.journal_id).where(
            CompteBancaire.entreprise_id == self.entreprise_id
        )
        base = select(Journal).where(
            Journal.entreprise_id == self.entreprise_id,
            Journal.type_journal == type_journal,
            Journal.id.not_in(deja_pris),
        )
        journal = self.db.scalars(
            base.where(Journal.compte_tresorerie_id == compte.id).order_by(Journal.code)
        ).first()
        if journal is None:
            journal = self.db.scalars(
                base.where(Journal.compte_tresorerie_id.is_(None)).order_by(Journal.code)
            ).first()
            if journal is not None:
                journal.compte_tresorerie_id = compte.id
        if journal is not None:
            return journal

        prefixe = "CA" if type_journal == TypeJournal.CAISSE.value else "BQ"
        codes = set(
            self.db.scalars(select(Journal.code).where(Journal.entreprise_id == self.entreprise_id)).all()
        )
        rang = 1
        while f"{prefixe}{rang}" in codes:
            rang += 1
        journal = Journal(
            entreprise_id=self.entreprise_id,
            code=f"{prefixe}{rang}",
            libelle=compte.libelle,
            type_journal=type_journal,
            actif=True,
            compte_tresorerie_id=compte.id,
        )
        self.db.add(journal)
        self.db.flush()
        return journal

    def lister_resume(
        self,
        *,
        auteur_id: uuid.UUID,
        actifs_seulement: bool = True,
        exercice_id: uuid.UUID | None = None,
    ) -> list[dict]:
        """La vue unique : synchronise puis renvoie chaque compte avec son
        solde à la fin de l'exercice choisi (à défaut l'exercice en cours)
        et son dernier rapprochement dans cet exercice. Chaque exercice ne
        montre que ses propres mouvements ; l'ouverture vient de ses
        écritures « À nouveau »."""
        self.synchroniser_depuis_plan(auteur_id=auteur_id)
        comptes_bancaires = self.comptes_bancaires.lister(actifs_seulement=actifs_seulement)
        if not comptes_bancaires:
            return []

        compte_ids = [c.compte_comptable_id for c in comptes_bancaires]
        exercice = self._exercice_choisi(exercice_id)
        soldes: dict[uuid.UUID, tuple[Decimal, int, Decimal]] = {}
        if exercice is not None:
            requete = (
                select(
                    LigneEcriture.compte_id,
                    func.coalesce(func.sum(LigneEcriture.debit - LigneEcriture.credit), 0),
                    func.coalesce(
                        func.sum(case((Journal.type_journal == TypeJournal.A_NOUVEAUX.value, 1), else_=0)),
                        0,
                    ),
                    # V6 : solde d'ouverture = écritures « À nouveau » seules.
                    func.coalesce(
                        func.sum(
                            case(
                                (
                                    Journal.type_journal == TypeJournal.A_NOUVEAUX.value,
                                    LigneEcriture.debit - LigneEcriture.credit,
                                ),
                                else_=0,
                            )
                        ),
                        0,
                    ),
                )
                .select_from(LigneEcriture)
                .join(Ecriture, LigneEcriture.ecriture_id == Ecriture.id)
                .join(Journal, Ecriture.journal_id == Journal.id)
                .where(
                    Ecriture.entreprise_id == self.entreprise_id,
                    Ecriture.exercice_id == exercice.id,
                    Ecriture.statut == StatutEcriture.VALIDEE.value,
                    LigneEcriture.compte_id.in_(compte_ids),
                )
                .group_by(LigneEcriture.compte_id)
            )
            soldes = {cid: (total, nb_an, ouv) for cid, total, nb_an, ouv in self.db.execute(requete).all()}

        requete_rapp = (
            select(ReleveBancaire.compte_bancaire_id, func.max(LigneReleve.date_operation))
            .join(LigneReleve, LigneReleve.releve_id == ReleveBancaire.id)
            .where(
                ReleveBancaire.entreprise_id == self.entreprise_id,
                LigneReleve.code_lettrage.is_not(None),
            )
            .group_by(ReleveBancaire.compte_bancaire_id)
        )
        if exercice is not None:
            requete_rapp = requete_rapp.where(
                LigneReleve.date_operation >= exercice.date_debut,
                LigneReleve.date_operation <= exercice.date_fin,
            )
        rapprochements = dict(self.db.execute(requete_rapp).all())
        premier_exercice = exercice is None or not any(
            e.date_debut < exercice.date_debut
            for e in RepositoryExercice(self.db, self.entreprise_id).lister()
        )
        numeros = dict(
            self.db.execute(select(Compte.id, Compte.numero).where(Compte.id.in_(compte_ids))).all()
        )
        codes = dict(
            self.db.execute(
                select(Journal.id, Journal.code).where(
                    Journal.id.in_([c.journal_id for c in comptes_bancaires])
                )
            ).all()
        )

        resume: list[dict] = []
        for cb in comptes_bancaires:
            total, nb_an, ouverture_an = soldes.get(cb.compte_comptable_id, (Decimal("0"), 0, Decimal("0")))
            # Le solde initial saisi sur la fiche ne sert qu'au tout premier
            # exercice, et seulement s'il n'a pas déjà son à-nouveau. Les
            # exercices suivants s'ouvrent uniquement par leurs écritures
            # « À nouveau ».
            initial_fiche = cb.solde_initial if (premier_exercice and nb_an == 0) else Decimal("0")
            solde = Decimal(total) + initial_fiche
            # V6 : colonne « Solde initial » = solde d'ouverture au 01/01/N,
            # c'est-à-dire exactement ce qui est compté comme ouverture.
            solde_ouverture = Decimal(ouverture_an) + initial_fiche
            numero = numeros.get(cb.compte_comptable_id)
            resume.append(
                {
                    "id": cb.id,
                    "entreprise_id": cb.entreprise_id,
                    "journal_id": cb.journal_id,
                    "compte_comptable_id": cb.compte_comptable_id,
                    "libelle": cb.libelle,
                    "banque": cb.banque,
                    "numero_compte": cb.numero_compte,
                    "iban": cb.iban,
                    "solde_initial": cb.solde_initial,
                    "actif": cb.actif,
                    "cree_le": cb.cree_le,
                    "numero_compte_comptable": numero,
                    "journal_code": codes.get(cb.journal_id),
                    "type_compte": "caisse" if (numero or "").startswith("57") else "banque",
                    "solde_ouverture": solde_ouverture,
                    "solde_actuel": solde,
                    "dernier_rapprochement": rapprochements.get(cb.id),
                }
            )
        return resume

    def _exercice_choisi(self, exercice_id: uuid.UUID | None):
        if exercice_id is not None:
            exercice = RepositoryExercice(self.db, self.entreprise_id).obtenir(exercice_id)
            if exercice is None:
                raise RessourceIntrouvable("Exercice introuvable.")
            return exercice
        return self._exercice_courant()

    def _exercice_courant(self):
        """Exercice contenant la date du jour, à défaut le plus récent
        commencé, à défaut le dernier."""
        exercices = RepositoryExercice(self.db, self.entreprise_id).lister()
        if not exercices:
            return None
        aujourd_hui = date.today()
        for e in exercices:
            if e.date_debut <= aujourd_hui <= e.date_fin:
                return e
        commences = [e for e in exercices if e.date_debut <= aujourd_hui]
        return commences[-1] if commences else exercices[0]

    # --- Relevés bancaires -----------------------------------------------------

    def creer_releve(
        self,
        *,
        auteur_id: uuid.UUID,
        compte_bancaire_id: uuid.UUID,
        date_debut: date,
        date_fin: date,
        solde_debut: Decimal,
        solde_fin: Decimal,
        lignes: list[LigneReleveSaisie],
        reference: str | None = None,
    ) -> ReleveBancaire:
        self._obtenir_compte_bancaire_ou_lever(compte_bancaire_id)
        if date_fin <= date_debut:
            raise ValidationMetier("La date de fin du relevé doit être postérieure à la date de début.")
        self._valider_lignes(lignes)
        self._verifier_coherence_soldes(solde_debut, solde_fin, lignes)

        releve = ReleveBancaire(
            compte_bancaire_id=compte_bancaire_id,
            date_debut=date_debut,
            date_fin=date_fin,
            solde_debut=solde_debut,
            solde_fin=solde_fin,
            reference=reference,
        )
        self.releves.ajouter(releve)
        self._remplacer_lignes(releve.id, lignes)

        self.journal_activite.enregistrer(
            module="tresorerie",
            type_action=TypeAction.CREER,
            utilisateur_id=auteur_id,
            entreprise_id=self.entreprise_id,
            type_objet="ReleveBancaire",
            objet_id=releve.id,
            description=f"Création du relevé du {date_debut} au {date_fin}.",
            valeurs_apres={"solde_debut": str(solde_debut), "solde_fin": str(solde_fin)},
        )
        return releve

    def modifier_releve(
        self,
        releve_id: uuid.UUID,
        *,
        auteur_id: uuid.UUID,
        solde_debut: Decimal | None = None,
        solde_fin: Decimal | None = None,
        reference: str | None = None,
        lignes: list[LigneReleveSaisie] | None = None,
    ) -> ReleveBancaire:
        releve = self._obtenir_releve_ou_lever(releve_id)

        if lignes is not None:
            self._verifier_aucune_ligne_rapprochee(releve_id)
            self._valider_lignes(lignes)

        nouveau_solde_debut = solde_debut if solde_debut is not None else releve.solde_debut
        nouveau_solde_fin = solde_fin if solde_fin is not None else releve.solde_fin
        lignes_a_verifier = lignes if lignes is not None else None
        if lignes_a_verifier is not None or solde_debut is not None or solde_fin is not None:
            lignes_pour_controle = lignes_a_verifier
            if lignes_pour_controle is None:
                lignes_pour_controle = [
                    LigneReleveSaisie(
                        date_operation=l.date_operation,
                        libelle=l.libelle,
                        debit=l.debit,
                        credit=l.credit,
                        reference=l.reference,
                    )
                    for l in self.lignes_releve.lister_pour_releve(releve_id)
                ]
            self._verifier_coherence_soldes(nouveau_solde_debut, nouveau_solde_fin, lignes_pour_controle)

        if solde_debut is not None:
            releve.solde_debut = solde_debut
        if solde_fin is not None:
            releve.solde_fin = solde_fin
        if reference is not None:
            releve.reference = reference
        if lignes is not None:
            self.lignes_releve.supprimer_pour_releve(releve_id)
            self._remplacer_lignes(releve_id, lignes)
        self.db.flush()

        self.journal_activite.enregistrer(
            module="tresorerie",
            type_action=TypeAction.MODIFIER,
            utilisateur_id=auteur_id,
            entreprise_id=self.entreprise_id,
            type_objet="ReleveBancaire",
            objet_id=releve.id,
            description="Modification d'un relevé bancaire.",
        )
        return releve

    def supprimer_releve(self, releve_id: uuid.UUID, *, auteur_id: uuid.UUID) -> None:
        self._obtenir_releve_ou_lever(releve_id)
        self._verifier_aucune_ligne_rapprochee(releve_id)
        releve = self._obtenir_releve_ou_lever(releve_id)
        self.db.delete(releve)  # les lignes suivent par ondelete=CASCADE
        self.db.flush()
        self.journal_activite.enregistrer(
            module="tresorerie",
            type_action=TypeAction.SUPPRIMER,
            utilisateur_id=auteur_id,
            entreprise_id=self.entreprise_id,
            type_objet="ReleveBancaire",
            objet_id=releve_id,
            description="Suppression d'un relevé bancaire.",
        )

    def obtenir_releve(self, releve_id: uuid.UUID) -> ReleveBancaire:
        return self._obtenir_releve_ou_lever(releve_id)

    def lister_releves(self, compte_bancaire_id: uuid.UUID) -> list[ReleveBancaire]:
        return self.releves.lister_pour_compte(compte_bancaire_id)

    def lister_lignes(self, releve_id: uuid.UUID) -> list[LigneReleve]:
        return self.lignes_releve.lister_pour_releve(releve_id)

    def lister_lignes_non_rapprochees(self, compte_bancaire_id: uuid.UUID) -> list[LigneReleve]:
        return self.lignes_releve.lister_non_rapprochees(compte_bancaire_id)

    def lister_ecritures_candidates(self, compte_bancaire_id: uuid.UUID) -> list:
        """Les lignes d'écriture du compte comptable de ce compte bancaire
        pas encore lettrées — le vivier proposé côté comptable pour un
        rapprochement (voir la note de tête de fichier)."""
        compte_bancaire = self._obtenir_compte_bancaire_ou_lever(compte_bancaire_id)
        return self.lignes_ecriture.lister_non_lettrees_pour_compte(compte_bancaire.compte_comptable_id)

    # --- Rapprochement -----------------------------------------------------

    def rapprocher(
        self,
        *,
        auteur_id: uuid.UUID,
        compte_bancaire_id: uuid.UUID,
        ligne_releve_ids: list[uuid.UUID],
        ligne_ecriture_ids: list[uuid.UUID],
    ) -> str:
        compte_bancaire = self._obtenir_compte_bancaire_ou_lever(compte_bancaire_id)

        if not ligne_releve_ids or not ligne_ecriture_ids:
            raise ValidationMetier("Un rapprochement nécessite au moins une ligne de chaque côté.")

        lignes_releve = self.lignes_releve.obtenir_plusieurs(ligne_releve_ids)
        if len(lignes_releve) != len(set(ligne_releve_ids)):
            raise RessourceIntrouvable("Une ou plusieurs lignes de relevé sont introuvables.")
        lignes_ecriture = self.lignes_ecriture.obtenir_plusieurs(ligne_ecriture_ids)
        if len(lignes_ecriture) != len(set(ligne_ecriture_ids)):
            raise RessourceIntrouvable("Une ou plusieurs lignes d'écriture sont introuvables.")

        releves_concernes = {}
        for ligne in lignes_releve:
            if ligne.code_lettrage is not None:
                raise ValidationMetier("Une ligne de relevé déjà rapprochée ne peut pas l'être à nouveau.")
            if ligne.releve_id not in releves_concernes:
                releves_concernes[ligne.releve_id] = self._obtenir_releve_ou_lever(ligne.releve_id)
            if releves_concernes[ligne.releve_id].compte_bancaire_id != compte_bancaire_id:
                raise ValidationMetier(
                    "Toutes les lignes de relevé doivent appartenir à ce compte bancaire."
                )

        for ligne in lignes_ecriture:
            if ligne.code_lettrage is not None:
                raise ValidationMetier("Une ligne d'écriture déjà lettrée ne peut pas l'être à nouveau.")
            if ligne.compte_id != compte_bancaire.compte_comptable_id:
                raise ValidationMetier(
                    "Toutes les lignes d'écriture doivent porter sur le compte comptable "
                    "de ce compte bancaire."
                )

        # Voir la note de tête de fichier sur la correspondance miroir
        # entre les deux conventions.
        mouvement_releve = sum((l.credit - l.debit for l in lignes_releve), Decimal("0"))
        mouvement_ecriture = sum((l.debit - l.credit for l in lignes_ecriture), Decimal("0"))
        if mouvement_releve != mouvement_ecriture:
            raise ValidationMetier(
                "Le rapprochement n'est pas équilibré : mouvement relevé "
                f"{mouvement_releve} ≠ mouvement écriture {mouvement_ecriture}."
            )

        code = f"RAP{uuid.uuid4().hex[:12].upper()}"
        for ligne in lignes_releve:
            ligne.code_lettrage = code
        for ligne in lignes_ecriture:
            ligne.code_lettrage = code
        self.db.flush()

        self.journal_activite.enregistrer(
            module="tresorerie",
            type_action=TypeAction.VALIDER,
            utilisateur_id=auteur_id,
            entreprise_id=self.entreprise_id,
            type_objet="CompteBancaire",
            objet_id=compte_bancaire.id,
            description=f"Rapprochement bancaire ({code}) : {len(lignes_releve)} ligne(s) de "
            f"relevé, {len(lignes_ecriture)} ligne(s) d'écriture.",
            valeurs_apres={"code_lettrage": code},
        )
        return code

    def annuler_rapprochement(self, code_lettrage: str, *, auteur_id: uuid.UUID) -> None:
        lignes_releve = self.lignes_releve.lister_par_code_lettrage(code_lettrage)
        lignes_ecriture = self.lignes_ecriture.lister_par_code_lettrage(code_lettrage)
        if not lignes_releve and not lignes_ecriture:
            raise RessourceIntrouvable("Aucun rapprochement trouvé pour ce code.")

        for ligne in lignes_releve:
            ligne.code_lettrage = None
        for ligne in lignes_ecriture:
            ligne.code_lettrage = None
        self.db.flush()

        self.journal_activite.enregistrer(
            module="tresorerie",
            type_action=TypeAction.ANNULER,
            utilisateur_id=auteur_id,
            entreprise_id=self.entreprise_id,
            type_objet="CompteBancaire",
            objet_id=None,
            description=f"Annulation du rapprochement {code_lettrage}.",
            valeurs_avant={"code_lettrage": code_lettrage},
        )

    # --- Aides internes -------------------------------------------------------

    def _obtenir_compte_bancaire_ou_lever(self, compte_bancaire_id: uuid.UUID) -> CompteBancaire:
        compte_bancaire = self.comptes_bancaires.obtenir(compte_bancaire_id)
        if compte_bancaire is None:
            raise RessourceIntrouvable("Compte bancaire introuvable.")
        return compte_bancaire

    def _obtenir_releve_ou_lever(self, releve_id: uuid.UUID) -> ReleveBancaire:
        releve = self.releves.obtenir(releve_id)
        if releve is None:
            raise RessourceIntrouvable("Relevé bancaire introuvable.")
        return releve

    def _verifier_aucune_ligne_rapprochee(self, releve_id: uuid.UUID) -> None:
        lignes = self.lignes_releve.lister_pour_releve(releve_id)
        if any(l.code_lettrage is not None for l in lignes):
            raise ValidationMetier(
                "Ce relevé a des lignes déjà rapprochées ; annulez le rapprochement "
                "avant de le modifier ou de le supprimer."
            )

    def _valider_lignes(self, lignes: list[LigneReleveSaisie]) -> None:
        if not lignes:
            raise ValidationMetier("Un relevé doit comporter au moins une ligne.")
        for ligne in lignes:
            if (ligne.debit > 0) == (ligne.credit > 0):
                raise ValidationMetier(
                    "Chaque ligne doit être soit débitrice, soit créditrice (jamais "
                    "les deux, jamais ni l'une ni l'autre)."
                )

    def _verifier_coherence_soldes(
        self, solde_debut: Decimal, solde_fin: Decimal, lignes: list[LigneReleveSaisie]
    ) -> None:
        mouvement = sum((l.credit - l.debit for l in lignes), Decimal("0"))
        if solde_debut + mouvement != solde_fin:
            raise ValidationMetier(
                f"Le solde de fin ({solde_fin}) ne correspond pas au solde de début "
                f"({solde_debut}) plus le mouvement des lignes ({mouvement})."
            )

    def _remplacer_lignes(self, releve_id: uuid.UUID, lignes: list[LigneReleveSaisie]) -> None:
        for ligne in lignes:
            self.lignes_releve.ajouter(
                LigneReleve(
                    releve_id=releve_id,
                    date_operation=ligne.date_operation,
                    libelle=ligne.libelle,
                    reference=ligne.reference,
                    debit=ligne.debit,
                    credit=ligne.credit,
                )
            )