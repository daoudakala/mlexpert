"""Règles métier du module comptabilite.

Deux services pour la partie référentiel, à l'image de ses deux niveaux
(voir models.py et repository.py) :

- `ServicePlanComptableGlobal` : gère le référentiel partagé (comptes
  globaux). Construit avec `db` seul, comme `ServiceDroits` — ce n'est
  pas une ressource d'une entreprise, mais de la plateforme, réservée à
  l'administration (cahier, Annexe B).
- `ServiceComptabilite` : le plan comptable applicable, les journaux ET
  les écritures d'UNE entreprise. Construit avec `(db, entreprise_id)`,
  comme `ServiceExercices`.

Attribut `journal_activite` plutôt que `journal` (utilisé ailleurs, ex.
`ServiceExercices.journal`) : ici "journal" désigne déjà un objet métier
du module (`Journal`), le nommer pareil pour le service d'audit aurait
prêté à confusion.

Partie transactionnelle (`Ecriture`/`LigneEcriture`) : une écriture se
crée toujours avec la totalité de ses lignes en un seul appel (pas de
saisie ligne à ligne côté service) — c'est ce qui permet de vérifier
l'équilibre débit/crédit dès la création, pas seulement à la validation.
`valider_ecriture` attribue le numéro séquentiel (par journal et par
exercice) et rend l'écriture immuable : `modifier_ecriture` et
`supprimer_ecriture` refusent ensuite toute action dessus. Corriger une
écriture validée passe par `extourner_ecriture`, qui crée une NOUVELLE
écriture en brouillon avec les mêmes lignes, débit et crédit inversés —
à valider séparément, comme n'importe quelle écriture.

Limite connue, assumée à ce stade : `valider_ecriture` calcule le
prochain numéro en comptant les écritures déjà validées, sans verrou
explicite sur la ligne — deux validations strictement simultanées sur le
même journal/exercice pourraient en théorie calculer le même numéro.
Une vraie séquence en base (ou un verrou `SELECT ... FOR UPDATE`) serait
nécessaire avant une mise en production ; non fait ici pour rester dans
la portée de cette étape.
"""

import calendar
import re
import uuid
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.exceptions import AccesRefuse, Conflit, RessourceIntrouvable, ValidationMetier
from app.modules.comptabilite.import_utils import analyser_fichier, analyser_fichier_ecritures
from app.modules.comptabilite.models import (
    Compte,
    Ecriture,
    EcritureRecurrente,
    Journal,
    LigneEcriture,
    LigneEcritureRecurrente,
    LigneModeleEcriture,
    ModeleEcriture,
    PeriodiciteRecurrence,
    StatutEcriture,
    TypeJournal,
)
from app.modules.comptabilite.repository import (
    RepositoryComptes,
    RepositoryComptesGlobal,
    RepositoryEcritures,
    RepositoryEcrituresRecurrentes,
    RepositoryJournaux,
    RepositoryLignesEcriture,
    RepositoryLignesEcritureRecurrente,
    RepositoryLignesModeleEcriture,
    RepositoryModelesEcriture,
)
from app.modules.dashboards.repository import RepositoryReporting
from app.modules.entreprises.repository import RepositoryEntreprises
from app.modules.exercices.models import Exercice, StatutExercice, StatutPeriode
from app.modules.exercices.repository import RepositoryExercice, RepositoryPeriode
from app.modules.journal_activite.models import TypeAction
from app.modules.journal_activite.service import ServiceJournalActivite
from app.modules.tiers.models import Tiers
from app.modules.tiers.repository import RepositoryTiers


@dataclass
class LigneSaisie:
    """Une ligne saisie côté appelant, avant qu'elle devienne une
    `LigneEcriture` en base. Exactement un des deux montants doit être
    strictement positif, l'autre à zéro (voir `_valider_lignes`)."""

    compte_id: uuid.UUID
    debit: Decimal = Decimal("0")
    credit: Decimal = Decimal("0")
    tiers_id: uuid.UUID | None = None
    libelle: str | None = None
    date_echeance: date | None = None


@dataclass
class LigneModeleSaisie:
    """Une ligne de modèle saisie côté appelant (voir `ModeleEcriture` :
    compte + sens figés, jamais de montant)."""

    compte_id: uuid.UUID
    sens: str  # "debit" ou "credit", voir `SensLigne`
    libelle: str | None = None


@dataclass
class MontantLigneModele:
    """Le montant renseigné pour une ligne de modèle au moment de
    l'appliquer (voir `ServiceComptabilite.appliquer_modele`). Un montant
    à zéro (ou une ligne absente de la liste) omet simplement cette ligne
    dans l'écriture générée — utile pour un modèle dont certaines lignes
    ne concernent pas toutes les occurrences (ex. une charge optionnelle)."""

    ligne_modele_id: uuid.UUID
    montant: Decimal


@dataclass
class LigneEcritureRecurrenteSaisie:
    """Une ligne de récurrence saisie côté appelant (voir
    `EcritureRecurrente` : compte, sens ET montant sont figés, à la
    différence d'une ligne de modèle)."""

    compte_id: uuid.UUID
    sens: str  # "debit" ou "credit", voir `SensLigne`
    montant: Decimal
    libelle: str | None = None


@dataclass
class EcheanceIgnoree:
    """Une occurrence que `generer_echeances` n'a pas pu créer (exercice
    clôturé, compte désactivé...) — reportée plutôt que fatale pour les
    échéances suivantes, même philosophie que `EcritureImportIgnoree`."""

    date_echeance: date
    raison: str


@dataclass
class ResultatGenerationEcheances:
    ecritures_creees: list[Ecriture] = field(default_factory=list)
    ignorees: list[EcheanceIgnoree] = field(default_factory=list)


def _localiser_lignes(lignes) -> str:
    """« Ligne 4 » ou « Lignes 4, 5, 9 » : où se trouve le groupe fautif
    dans le fichier importé."""
    numeros = sorted({l.numero_ligne for l in lignes if getattr(l, "numero_ligne", 0)})
    if not numeros:
        return "Lignes du fichier"
    return ("Ligne " if len(numeros) == 1 else "Lignes ") + ", ".join(str(n) for n in numeros)


def _decimal_importee(valeur: str) -> Decimal:
    """Un montant tel qu'il arrive d'un fichier importé : chaîne vide ou
    blanche -> zéro (une ligne de débit n'a pas de valeur en colonne
    crédit, et réciproquement). Tolère les espaces (y compris insécables)
    comme séparateur de milliers, et la virgule OU le point comme séparateur
    décimal : « 1 234,56 », « 1.234,56 », « 1,234.56 » et « 1234.56 » donnent
    tous 1234.56 (quand les deux signes sont présents, le dernier est le
    séparateur décimal)."""
    nettoyee = (valeur or "").replace("\u00a0", "").replace("\u202f", "").replace(" ", "").strip()
    if not nettoyee:
        return Decimal("0")
    if "," in nettoyee and "." in nettoyee:
        if nettoyee.rfind(",") > nettoyee.rfind("."):
            nettoyee = nettoyee.replace(".", "").replace(",", ".")
        else:
            nettoyee = nettoyee.replace(",", "")
    else:
        nettoyee = nettoyee.replace(",", ".")
    try:
        return Decimal(nettoyee)
    except InvalidOperation:
        raise ValidationMetier(f"Montant invalide : '{valeur}'.")


def _ajouter_mois(une_date: date, mois: int, *, jour_ancre: int) -> date:
    """Avance `une_date` de `mois` mois, en revenant à `jour_ancre` (le
    jour du mois de la date de DÉBUT de la récurrence) chaque fois que le
    mois cible le permet, et en se repliant sur le dernier jour du mois
    sinon (ex. jour_ancre=31, avril -> 30/04, mais le mois suivant qui a
    31 jours revient bien au 31, jamais de dérive cumulative vers un jour
    plus petit). Jamais de `ValueError` sur un mois plus court. Pas de
    dépendance à `python-dateutil` : la bibliothèque est installée dans
    l'environnement mais n'est déclarée dans aucun manifeste du projet et
    n'est utilisée nulle part ailleurs dans `app/` — pour ne pas
    introduire une dépendance incohérente avec le reste du code, ce
    calcul reste fait à la main avec `calendar.monthrange`."""
    mois_total = une_date.month - 1 + mois
    annee = une_date.year + mois_total // 12
    mois_resultat = mois_total % 12 + 1
    dernier_jour_du_mois = calendar.monthrange(annee, mois_resultat)[1]
    jour = min(jour_ancre, dernier_jour_du_mois)
    return date(annee, mois_resultat, jour)


def _prochaine_echeance(date_actuelle: date, periodicite: str, *, jour_ancre: int) -> date:
    if periodicite == PeriodiciteRecurrence.MENSUELLE.value:
        return _ajouter_mois(date_actuelle, 1, jour_ancre=jour_ancre)
    if periodicite == PeriodiciteRecurrence.TRIMESTRIELLE.value:
        return _ajouter_mois(date_actuelle, 3, jour_ancre=jour_ancre)
    if periodicite == PeriodiciteRecurrence.ANNUELLE.value:
        return _ajouter_mois(date_actuelle, 12, jour_ancre=jour_ancre)
    raise ValidationMetier(f"Périodicité de récurrence inconnue : '{periodicite}'.")


def _valider_classe(classe: int) -> None:
    if not 1 <= classe <= 9:
        raise ValidationMetier("La classe d'un compte doit être comprise entre 1 et 9.")


def _valider_coherence_collectif(*, est_collectif: bool, lettrable: bool) -> None:
    if est_collectif and not lettrable:
        raise ValidationMetier("Un compte collectif doit être lettrable.")


def _prefixe_significatif(numero: str) -> str:
    """Le plan SYSCOHADA complète souvent un numéro avec des zéros de
    bourrage à droite pour atteindre une largeur fixe (ex. "411000" pour
    "Clients" : seul "411" est significatif). Un sous-compte ("411001")
    ne préfixe donc jamais littéralement le numéro complet de son parent
    — il préfixe son radical, une fois les zéros de fin retirés. C'est ce
    radical qui sert de test de filiation, pas le numéro brut."""
    radical = numero.rstrip("0")
    return radical or numero  # cas limite "000..." : rien à retirer


def _valider_parent(repository, parent_id: uuid.UUID | None, *, numero: str, classe: int) -> Compte | None:
    """Résout et valide un `compte_parent_id` optionnel. `repository` est
    `RepositoryComptesGlobal` (référentiel global : un parent ne peut être
    qu'un autre compte global, son `.obtenir()` filtre déjà là-dessus) ou
    `RepositoryComptes` (une entreprise : un parent peut être global ou une
    extension de la MÊME entreprise — même filtre déjà appliqué par
    `.obtenir()`). Pas de détection de cycle nécessaire : le parent doit
    déjà exister en base, un compte ne peut donc jamais devenir son propre
    ancêtre."""
    if parent_id is None:
        return None
    parent = repository.obtenir(parent_id)
    if parent is None:
        raise RessourceIntrouvable("Compte parent introuvable.")
    if parent.classe != classe:
        raise ValidationMetier(
            f"Le compte parent {parent.numero} appartient à la classe {parent.classe} ; "
            "un sous-compte doit rester dans la même classe."
        )
    prefixe = _prefixe_significatif(parent.numero)
    if numero == parent.numero or not numero.startswith(prefixe):
        raise ValidationMetier(
            f"Le numéro d'un sous-compte doit commencer par le radical du numéro de son "
            f"compte parent ({parent.numero}, soit « {prefixe} »)."
        )
    return parent


def _meilleur_parent(comptes_connus: dict[str, Compte], numero: str) -> Compte | None:
    """Pendant un import, aucune colonne ne désigne le parent : il est
    déduit du numéro lui-même — le compte déjà connu dont le numéro est,
    une fois ses zéros de fin retirés (voir `_prefixe_significatif`), le
    plus long préfixe de `numero` (ex. pour "4111002", "411100" est
    préféré à "411" s'il existe déjà)."""
    meilleur: Compte | None = None
    for candidat_numero, candidat in comptes_connus.items():
        if candidat_numero == numero or len(candidat_numero) > len(numero):
            continue
        if numero.startswith(_prefixe_significatif(candidat_numero)):
            if meilleur is None or len(candidat_numero) > len(meilleur.numero):
                meilleur = candidat
    return meilleur


@dataclass
class CompteImportIgnore:
    numero: str
    libelle: str
    raison: str


@dataclass
class ResultatImportComptes:
    comptes_crees: list[Compte]
    ignores: list[CompteImportIgnore]


@dataclass
class EcritureImportIgnoree:
    journal: str
    date: str
    piece: str
    raison: str


@dataclass
class ResultatImportEcritures:
    ecritures_creees: list[Ecriture]
    ignorees: list[EcritureImportIgnoree]


@dataclass
class LigneLettrage:
    """Une ligne d'écriture enrichie des informations de l'écriture
    porteuse (date, numéro, référence, libellé) — ce que l'écran de
    lettrage manuel affiche pour que l'utilisateur reconnaisse quelle
    facture/paiement correspond à quelle ligne (section 8.2 du cahier)."""

    id: uuid.UUID
    ecriture_id: uuid.UUID
    date_ecriture: date
    numero: str | None
    reference_piece: str | None
    libelle_ecriture: str
    libelle_ligne: str | None
    debit: Decimal
    credit: Decimal
    tiers_id: uuid.UUID | None
    code_lettrage: str | None
    code_journal: str | None = None


@dataclass
class ResultatCloture:
    exercice: Exercice
    exercice_suivant: Exercice | None = None
    a_nouveaux_generes: bool = False
    avertissement: str | None = None


class ServicePlanComptableGlobal:
    def __init__(self, db: Session) -> None:
        self.db = db
        self.comptes = RepositoryComptesGlobal(db)
        self.journal_activite = ServiceJournalActivite(db)

    def creer_compte(
        self,
        *,
        auteur_id: uuid.UUID,
        numero: str,
        libelle: str,
        classe: int,
        lettrable: bool = False,
        est_collectif: bool = False,
        compte_parent_id: uuid.UUID | None = None,
    ) -> Compte:
        _valider_classe(classe)
        _valider_coherence_collectif(est_collectif=est_collectif, lettrable=lettrable)
        if self.comptes.obtenir_par_numero(numero) is not None:
            raise Conflit(f"Le compte {numero} existe déjà dans le référentiel global.")
        parent = _valider_parent(self.comptes, compte_parent_id, numero=numero, classe=classe)

        compte = Compte(
            numero=numero,
            libelle=libelle,
            classe=classe,
            lettrable=lettrable,
            est_collectif=est_collectif,
            compte_parent_id=parent.id if parent else None,
        )
        self.comptes.ajouter(compte)
        self.journal_activite.enregistrer(
            module="comptabilite",
            type_action=TypeAction.CREER,
            utilisateur_id=auteur_id,
            type_objet="Compte",
            objet_id=compte.id,
            description=f"Création du compte global {numero} — {libelle}.",
            valeurs_apres={"numero": numero, "libelle": libelle, "classe": classe},
        )
        return compte

    def desactiver_compte(self, compte_id: uuid.UUID, *, auteur_id: uuid.UUID) -> None:
        compte = self._obtenir_ou_lever(compte_id)
        if not compte.actif:
            raise ValidationMetier("Ce compte est déjà désactivé.")
        compte.actif = False
        self.db.flush()
        self.journal_activite.enregistrer(
            module="comptabilite",
            type_action=TypeAction.ARCHIVER,
            utilisateur_id=auteur_id,
            type_objet="Compte",
            objet_id=compte.id,
            description=f"Désactivation du compte global {compte.numero}.",
            valeurs_avant={"actif": True},
            valeurs_apres={"actif": False},
        )

    def obtenir_compte(self, compte_id: uuid.UUID) -> Compte:
        return self._obtenir_ou_lever(compte_id)

    def lister_comptes(
        self,
        *,
        actifs_seulement: bool = True,
        recherche: str | None = None,
        classe: int | None = None,
        limite: int = 1000,
        decalage: int = 0,
    ) -> list[Compte]:
        return self.comptes.lister(
            actifs_seulement=actifs_seulement,
            recherche=recherche,
            classe=classe,
            limite=limite,
            decalage=decalage,
        )

    def _obtenir_ou_lever(self, compte_id: uuid.UUID) -> Compte:
        compte = self.comptes.obtenir(compte_id)
        if compte is None:
            raise RessourceIntrouvable("Compte introuvable dans le référentiel global.")
        return compte


class ServiceComptabilite:
    def __init__(self, db: Session, entreprise_id: uuid.UUID) -> None:
        self.db = db
        self.entreprise_id = entreprise_id
        self.comptes = RepositoryComptes(db, entreprise_id)
        self.comptes_globaux = RepositoryComptesGlobal(db)
        self.journaux = RepositoryJournaux(db, entreprise_id)
        self.ecritures = RepositoryEcritures(db, entreprise_id)
        self.lignes_ecriture = RepositoryLignesEcriture(db, entreprise_id)
        self.modeles = RepositoryModelesEcriture(db, entreprise_id)
        self.lignes_modele = RepositoryLignesModeleEcriture(db, entreprise_id)
        self.recurrentes = RepositoryEcrituresRecurrentes(db, entreprise_id)
        self.lignes_recurrentes = RepositoryLignesEcritureRecurrente(db, entreprise_id)
        self.exercices = RepositoryExercice(db, entreprise_id)
        self.periodes = RepositoryPeriode(db, entreprise_id)
        # Vrai uniquement pendant la génération/régénération du report à
        # nouveau (voir `generer_a_nouveaux`) : seule voie autorisée à écrire
        # dans le journal RAN.
        self._ran_interne = False
        self.tiers = RepositoryTiers(db, entreprise_id)
        self.entreprises = RepositoryEntreprises(db)
        self.journal_activite = ServiceJournalActivite(db)

    # --- Plan comptable (lecture + extensions) -----------------------------

    def lister_comptes(
        self,
        *,
        actifs_seulement: bool = True,
        recherche: str | None = None,
        classe: int | None = None,
        limite: int = 1000,
        decalage: int = 0,
    ) -> list[Compte]:
        """Le plan comptable applicable : comptes globaux + extensions de
        cette entreprise. `recherche` filtre sur le numéro OU le libellé
        (`ILIKE`, insensible à la casse), `classe` sur la classe SYSCOHADA
        exacte (1 à 9 — pas de validation de la borne ici, un filtre hors
        borne renvoie simplement une liste vide) — utilisés par l'écran de
        recherche du plan comptable ; `limite`/`decalage` en pagination
        simple (page suivante/précédente, pas de total — même choix que
        `journal_activite`). Les appelants qui veulent la liste complète
        (listes déroulantes de choix de compte ailleurs dans l'app)
        n'ont rien à changer : tous ces paramètres restent optionnels,
        avec les mêmes valeurs par défaut qu'avant."""
        return self.comptes.lister(
            actifs_seulement=actifs_seulement,
            recherche=recherche,
            classe=classe,
            limite=limite,
            decalage=decalage,
        )

    def lister_extensions(self, *, actifs_seulement: bool = True) -> list[Compte]:
        return self.comptes.lister_extensions(actifs_seulement=actifs_seulement)

    def lister_comptes_collectifs(self) -> list[Compte]:
        """Utilisé par le futur module `tiers` pour proposer les comptes
        collectifs éligibles (411, 401...)."""
        return self.comptes.lister_comptes_collectifs()

    def obtenir_compte(self, compte_id: uuid.UUID) -> Compte:
        return self._obtenir_compte_ou_lever(compte_id)

    def creer_extension_compte(
        self,
        *,
        auteur_id: uuid.UUID,
        numero: str,
        libelle: str,
        classe: int,
        lettrable: bool = False,
        est_collectif: bool = False,
        compte_parent_id: uuid.UUID | None = None,
    ) -> Compte:
        """Une extension propre à cette entreprise, en plus du référentiel
        partagé (cahier : le plan SYSCOHADA peut être étendu localement).
        `compte_parent_id` en fait, en plus, un sous-compte au sens strict
        (hiérarchie, voir models.py) — un parent global ou une extension
        de cette même entreprise, jamais d'une autre."""
        _valider_classe(classe)
        _valider_coherence_collectif(est_collectif=est_collectif, lettrable=lettrable)

        # Vérification portée par le service, pas par la base (voir la
        # note de models.py) : un numéro déjà pris globalement ne peut pas
        # être réutilisé comme extension.
        if self.comptes_globaux.obtenir_par_numero(numero) is not None:
            raise Conflit(f"Le compte {numero} existe déjà dans le référentiel global.")
        if self.comptes.obtenir_par_numero_extension(numero) is not None:
            raise Conflit(f"Le compte {numero} existe déjà pour cette entreprise.")
        parent = _valider_parent(self.comptes, compte_parent_id, numero=numero, classe=classe)

        compte = Compte(
            numero=numero,
            libelle=libelle,
            classe=classe,
            lettrable=lettrable,
            est_collectif=est_collectif,
            compte_parent_id=parent.id if parent else None,
        )
        self.comptes.ajouter(compte)
        self.journal_activite.enregistrer(
            module="comptabilite",
            type_action=TypeAction.CREER,
            utilisateur_id=auteur_id,
            entreprise_id=self.entreprise_id,
            type_objet="Compte",
            objet_id=compte.id,
            description=f"Création du sous-compte {numero} — {libelle}.",
            valeurs_apres={"numero": numero, "libelle": libelle, "classe": classe},
        )
        return compte

    def importer_comptes(
        self, *, auteur_id: uuid.UUID, contenu: bytes, nom_fichier: str
    ) -> ResultatImportComptes:
        """Import en masse d'un plan comptable (CSV ou Excel, deux
        colonnes : numéro, libellé — voir `import_utils.py`), comme autant
        d'extensions de cette entreprise. La classe est déduite du premier
        chiffre du numéro ; `lettrable`/`est_collectif` restent à `False`
        (absents du format d'import) et se corrigent ensuite compte par
        compte via `creer_extension_compte` si besoin — il n'existe pas de
        route de modification d'un compte existant (voir models.py).

        Une ligne invalide (numéro/libellé manquant, numéro hors 1-9, ou
        déjà pris) est ignorée et reportée, jamais fatale pour le reste du
        fichier. Les lignes sont traitées des numéros les plus courts aux
        plus longs, pour que le parent d'un compte soit toujours déjà créé
        — qu'il préexistait ou qu'il vienne d'être importé — au moment où
        on en a besoin (voir `_meilleur_parent`)."""
        lignes = analyser_fichier(contenu, nom_fichier)
        lignes_triees = sorted(lignes, key=lambda l: (len(l.numero), l.numero))

        comptes_connus: dict[str, Compte] = {
            c.numero: c for c in self.comptes.lister(actifs_seulement=False, limite=100_000)
        }
        comptes_crees: list[Compte] = []
        ignores: list[CompteImportIgnore] = []

        for ligne in lignes_triees:
            numero = ligne.numero.strip()
            libelle = ligne.libelle.strip()
            if not numero or not libelle:
                ignores.append(
                    CompteImportIgnore(numero=numero, libelle=libelle, raison="Numéro ou libellé manquant.")
                )
                continue
            if not numero[0].isdigit() or not (1 <= int(numero[0]) <= 9):
                ignores.append(
                    CompteImportIgnore(
                        numero=numero,
                        libelle=libelle,
                        raison="Le numéro doit commencer par un chiffre de 1 à 9 (classe SYSCOHADA).",
                    )
                )
                continue
            if numero in comptes_connus:
                ignores.append(
                    CompteImportIgnore(numero=numero, libelle=libelle, raison=f"Le compte {numero} existe déjà.")
                )
                continue

            classe = int(numero[0])
            parent = _meilleur_parent(comptes_connus, numero)
            compte = Compte(
                numero=numero,
                libelle=libelle,
                classe=classe,
                lettrable=False,
                est_collectif=False,
                compte_parent_id=parent.id if parent else None,
            )
            self.comptes.ajouter(compte)
            comptes_connus[numero] = compte
            comptes_crees.append(compte)

        self.journal_activite.enregistrer(
            module="comptabilite",
            type_action=TypeAction.CREER,
            utilisateur_id=auteur_id,
            entreprise_id=self.entreprise_id,
            type_objet="Compte",
            description=(
                f"Import du plan comptable depuis « {nom_fichier} » : "
                f"{len(comptes_crees)} compte(s) créé(s), {len(ignores)} ignoré(s)."
            ),
            valeurs_apres={"crees": len(comptes_crees), "ignores": len(ignores)},
        )
        return ResultatImportComptes(comptes_crees=comptes_crees, ignores=ignores)

    def importer_ecritures(
        self, *, auteur_id: uuid.UUID, contenu: bytes, nom_fichier: str
    ) -> ResultatImportEcritures:
        """Import en masse d'écritures (CSV ou Excel — format exact :
        journal, date, pièce, compte, libellé, débit, crédit par ligne,
        voir `import_utils.py`). Les lignes qui partagent le même triplet
        (journal, date, pièce) forment une écriture ; l'exercice se
        résout automatiquement depuis la date (`obtenir_pour_date`), pas
        de colonne dédiée. Chaque groupe est délégué à `creer_ecriture`,
        qui réapplique tous ses contrôles habituels (exercice ouvert,
        compte actif, équilibre débit/crédit...) — un groupe invalide est
        ignoré et reporté, jamais fatal pour le reste du fichier, même
        philosophie que `importer_comptes`."""
        lignes = analyser_fichier_ecritures(contenu, nom_fichier)

        groupes: dict[tuple[str, str, str], list] = {}
        for ligne in lignes:
            cle = (ligne.journal.strip().upper(), ligne.date.strip(), ligne.piece.strip())
            groupes.setdefault(cle, []).append(ligne)

        comptes_connus = {
            c.numero: c for c in self.comptes.lister(actifs_seulement=False, limite=100_000)
        }
        journaux_connus = {j.code.upper(): j for j in self.journaux.lister()}

        ecritures_creees: list[Ecriture] = []
        ignorees: list[EcritureImportIgnoree] = []

        for (code_journal, date_brute, piece), lignes_groupe in groupes.items():
            try:
                if not piece:
                    raise ValidationMetier(
                        "Pièce manquante (sert à regrouper les lignes d'une même écriture)."
                    )
                journal = journaux_connus.get(code_journal)
                if journal is None:
                    raise ValidationMetier(f"Journal '{code_journal}' introuvable pour cette entreprise.")
                if not journal.actif:
                    raise ValidationMetier(f"Le journal '{code_journal}' est désactivé.")
                try:
                    date_ecriture = date.fromisoformat(date_brute)
                except ValueError:
                    raise ValidationMetier(f"Date invalide : '{date_brute}' (attendu AAAA-MM-JJ).")
                exercice = self.exercices.obtenir_pour_date(date_ecriture)
                if exercice is None:
                    raise ValidationMetier(f"Aucun exercice ne couvre la date {date_brute}.")

                lignes_saisies: list[LigneSaisie] = []
                libelle_ecriture: str | None = None
                for ligne in lignes_groupe:
                    numero = ligne.compte.strip()
                    compte = comptes_connus.get(numero)
                    if compte is None:
                        raise ValidationMetier(f"compte '{numero}' introuvable (ligne {ligne.numero_ligne}).")
                    libelle_ligne = ligne.libelle.strip() or None
                    if libelle_ecriture is None and libelle_ligne:
                        libelle_ecriture = libelle_ligne
                    lignes_saisies.append(
                        LigneSaisie(
                            compte_id=compte.id,
                            debit=_decimal_importee(ligne.debit),
                            credit=_decimal_importee(ligne.credit),
                            libelle=libelle_ligne,
                        )
                    )

                ecriture = self.creer_ecriture(
                    auteur_id=auteur_id,
                    journal_id=journal.id,
                    exercice_id=exercice.id,
                    date_ecriture=date_ecriture,
                    libelle=libelle_ecriture or piece,
                    reference_piece=piece,
                    lignes=lignes_saisies,
                )
                ecritures_creees.append(ecriture)
            except (ValidationMetier, RessourceIntrouvable) as erreur:
                ignorees.append(
                    EcritureImportIgnoree(
                        journal=code_journal,
                        date=date_brute,
                        piece=piece,
                        raison=f"{_localiser_lignes(lignes_groupe)} : {erreur}",
                    )
                )

        self.journal_activite.enregistrer(
            module="comptabilite",
            type_action=TypeAction.CREER,
            utilisateur_id=auteur_id,
            entreprise_id=self.entreprise_id,
            type_objet="Ecriture",
            description=(
                f"Import d'écritures depuis « {nom_fichier} » : "
                f"{len(ecritures_creees)} écriture(s) créée(s), {len(ignorees)} ignorée(s)."
            ),
            valeurs_apres={"creees": len(ecritures_creees), "ignorees": len(ignorees)},
        )
        return ResultatImportEcritures(ecritures_creees=ecritures_creees, ignorees=ignorees)

    def comptes_utilises(self, compte_ids: list[uuid.UUID]) -> set[uuid.UUID]:
        """Parmi `compte_ids`, ceux qui portent au moins une ligne d'écriture
        (brouillon ou validée). Un seul aller-retour base."""
        if not compte_ids:
            return set()
        lignes = self.db.scalars(
            select(LigneEcriture.compte_id)
            .where(
                LigneEcriture.entreprise_id == self.entreprise_id,
                LigneEcriture.compte_id.in_(compte_ids),
            )
            .distinct()
        )
        return set(lignes)

    def modifier_extension_compte(
        self,
        compte_id: uuid.UUID,
        *,
        auteur_id: uuid.UUID,
        libelle: str | None = None,
        lettrable: bool | None = None,
        est_collectif: bool | None = None,
    ) -> Compte:
        """V6 : un compte n'est modifiable que s'il ne porte AUCUNE écriture.
        Seules les extensions de l'entreprise sont modifiables (jamais le
        référentiel global). Numéro et classe restent figés : pour les
        changer, supprimer le compte (jamais utilisé) puis le recréer."""
        compte = self._obtenir_compte_ou_lever(compte_id)
        if self.comptes_utilises([compte.id]):
            raise ValidationMetier("Ce compte comporte des écritures et ne peut être modifié")
        if compte.entreprise_id is None:
            return self._modifier_compte_global(
                compte, auteur_id=auteur_id, libelle=libelle, lettrable=lettrable, est_collectif=est_collectif
            )
        nouveau_lettrable = compte.lettrable if lettrable is None else lettrable
        nouveau_collectif = compte.est_collectif if est_collectif is None else est_collectif
        _valider_coherence_collectif(est_collectif=nouveau_collectif, lettrable=nouveau_lettrable)
        avant = {"libelle": compte.libelle, "lettrable": compte.lettrable, "est_collectif": compte.est_collectif}
        if libelle is not None:
            compte.libelle = libelle.strip()
        compte.lettrable = nouveau_lettrable
        compte.est_collectif = nouveau_collectif
        self.db.flush()
        self.journal_activite.enregistrer(
            module="comptabilite",
            type_action=TypeAction.MODIFIER,
            utilisateur_id=auteur_id,
            entreprise_id=self.entreprise_id,
            type_objet="Compte",
            objet_id=compte.id,
            description=f"Modification du compte {compte.numero}.",
            valeurs_avant=avant,
            valeurs_apres={
                "libelle": compte.libelle,
                "lettrable": compte.lettrable,
                "est_collectif": compte.est_collectif,
            },
        )
        return compte

    def desactiver_extension_compte(self, compte_id: uuid.UUID, *, auteur_id: uuid.UUID) -> None:
        """Ne peut désactiver qu'une extension de CETTE entreprise, jamais
        un compte du référentiel global (voir `_obtenir_extension_ou_lever`)."""
        compte = self._obtenir_extension_ou_lever(compte_id)
        if not compte.actif:
            raise ValidationMetier("Ce compte est déjà désactivé.")
        compte.actif = False
        self.db.flush()
        self.journal_activite.enregistrer(
            module="comptabilite",
            type_action=TypeAction.ARCHIVER,
            utilisateur_id=auteur_id,
            entreprise_id=self.entreprise_id,
            type_objet="Compte",
            objet_id=compte.id,
            description=f"Désactivation du sous-compte {compte.numero}.",
            valeurs_avant={"actif": True},
            valeurs_apres={"actif": False},
        )

    def supprimer_extension_compte(self, compte_id: uuid.UUID, *, auteur_id: uuid.UUID) -> None:
        """Suppression définitive d'une extension de CETTE entreprise (jamais
        d'un compte du référentiel global). Refusée dès que le compte est
        utilisé quelque part : une ligne d'écriture (brouillon ou validée),
        un sous-compte, un tiers (compte de regroupement), un modèle
        d'écriture ou une écriture récurrente. Dans ce cas, la seule option
        est la désactivation, qui conserve l'historique."""
        compte = self._obtenir_compte_ou_lever(compte_id)

        def _compter(requete) -> int:
            return int(self.db.scalar(requete) or 0)

        nb_lignes = _compter(
            select(func.count(LigneEcriture.id)).where(
                LigneEcriture.entreprise_id == self.entreprise_id,
                LigneEcriture.compte_id == compte.id,
            )
        )
        if nb_lignes:
            raise ValidationMetier("Ce compte comporte des écritures et ne peut être supprimé")
        if _compter(select(func.count(Compte.id)).where(
                Compte.compte_parent_id == compte.id, Compte.entreprise_id == self.entreprise_id
            )):
            raise ValidationMetier(
                f"Le compte {compte.numero} possède des sous-comptes : supprimez-les d'abord."
            )
        if _compter(
            select(func.count(Tiers.id)).where(
                Tiers.entreprise_id == self.entreprise_id,
                (Tiers.compte_collectif_client_id == compte.id)
                | (Tiers.compte_collectif_fournisseur_id == compte.id),
            )
        ):
            raise ValidationMetier(
                f"Le compte {compte.numero} est le compte de regroupement d'un ou plusieurs tiers."
            )
        if _compter(
            select(func.count(LigneModeleEcriture.id)).where(LigneModeleEcriture.compte_id == compte.id)
        ) or _compter(
            select(func.count(LigneEcritureRecurrente.id)).where(
                LigneEcritureRecurrente.compte_id == compte.id
            )
        ):
            raise ValidationMetier(
                f"Le compte {compte.numero} est utilisé dans un modèle d'écriture ou une "
                "écriture récurrente."
            )

        if compte.entreprise_id is None:
            # V7 : compte du référentiel global — jamais supprimé (partagé), mais
            # masqué pour cette entreprise seulement (réversible : `reafficher`).
            self._masquer_compte_global(compte, auteur_id=auteur_id)
            return

        numero, libelle = compte.numero, compte.libelle
        self.db.delete(compte)
        self.db.flush()
        self.journal_activite.enregistrer(
            module="comptabilite",
            type_action=TypeAction.SUPPRIMER,
            utilisateur_id=auteur_id,
            entreprise_id=self.entreprise_id,
            type_objet="Compte",
            objet_id=compte_id,
            description=f"Suppression du compte {numero} — {libelle}.",
            valeurs_avant={"numero": numero, "libelle": libelle},
        )

    # --- V7 : comptes du référentiel global, personnalisés par entreprise ---

    def personnalisations(self, comptes: list[Compte]) -> dict[uuid.UUID, object]:
        """Personnalisations de l'entreprise pour ces comptes (libellé propre,
        masquage) — appliquées à l'affichage par la couche API, jamais sur
        l'objet `Compte` partagé lui-même."""
        ids = [c.id for c in comptes if c.entreprise_id is None]
        return self.comptes.personnalisations(ids)

    def _modifier_compte_global(
        self,
        compte: Compte,
        *,
        auteur_id: uuid.UUID,
        libelle: str | None,
        lettrable: bool | None,
        est_collectif: bool | None,
    ) -> Compte:
        """Renomme un compte du référentiel POUR CETTE ENTREPRISE seulement.
        Le compte global n'est pas touché. Seul le libellé est personnalisable :
        lettrable / collectif pilotent des règles communes (lettrage, tiers)."""
        if (lettrable is not None and lettrable != compte.lettrable) or (
            est_collectif is not None and est_collectif != compte.est_collectif
        ):
            raise ValidationMetier(
                "Pour un compte du plan comptable global, seul le libellé peut être modifié."
            )
        perso = self.comptes.obtenir_ou_creer_personnalisation(compte.id)
        avant = {"libelle": perso.libelle or compte.libelle}
        if libelle is not None:
            nouveau = libelle.strip()
            # Revenir au libellé du référentiel supprime la personnalisation du libellé.
            perso.libelle = None if nouveau == compte.libelle else nouveau
        self.db.flush()
        self.journal_activite.enregistrer(
            module="comptabilite",
            type_action=TypeAction.MODIFIER,
            utilisateur_id=auteur_id,
            entreprise_id=self.entreprise_id,
            type_objet="Compte",
            objet_id=compte.id,
            description=f"Libellé personnalisé du compte {compte.numero} pour cette entreprise.",
            valeurs_avant=avant,
            valeurs_apres={"libelle": perso.libelle or compte.libelle},
        )
        return compte

    def _masquer_compte_global(self, compte: Compte, *, auteur_id: uuid.UUID) -> None:
        perso = self.comptes.obtenir_ou_creer_personnalisation(compte.id)
        if perso.masque:
            raise ValidationMetier("Ce compte est déjà supprimé du plan comptable de l'entreprise.")
        perso.masque = True
        self.db.flush()
        self.journal_activite.enregistrer(
            module="comptabilite",
            type_action=TypeAction.ARCHIVER,
            utilisateur_id=auteur_id,
            entreprise_id=self.entreprise_id,
            type_objet="Compte",
            objet_id=compte.id,
            description=f"Retrait du compte {compte.numero} du plan comptable de l'entreprise.",
            valeurs_avant={"masque": False},
            valeurs_apres={"masque": True},
        )

    def reafficher_compte_global(self, compte_id: uuid.UUID, *, auteur_id: uuid.UUID) -> Compte:
        """Annule le masquage d'un compte global pour cette entreprise."""
        compte = self._obtenir_compte_ou_lever(compte_id)
        if compte.entreprise_id is not None:
            raise ValidationMetier("Seuls les comptes du plan comptable global peuvent être réaffichés.")
        perso = self.comptes.obtenir_personnalisation(compte.id)
        if perso is None or not perso.masque:
            raise ValidationMetier("Ce compte n'est pas masqué.")
        perso.masque = False
        self.db.flush()
        self.journal_activite.enregistrer(
            module="comptabilite",
            type_action=TypeAction.MODIFIER,
            utilisateur_id=auteur_id,
            entreprise_id=self.entreprise_id,
            type_objet="Compte",
            objet_id=compte.id,
            description=f"Réaffichage du compte {compte.numero} dans le plan comptable de l'entreprise.",
            valeurs_avant={"masque": True},
            valeurs_apres={"masque": False},
        )
        return compte

    def _verifier_compte_utilisable(self, compte: Compte) -> None:
        """Un compte désactivé OU masqué par l'entreprise n'accepte plus de
        nouvelle ligne (écriture, modèle, récurrence)."""
        if not compte.actif:
            raise ValidationMetier(f"Le compte {compte.numero} est désactivé.")
        if compte.entreprise_id is None and self.comptes.est_masque(compte.id):
            raise ValidationMetier(
                f"Le compte {compte.numero} a été supprimé du plan comptable de l'entreprise."
            )

    # --- Journaux ------------------------------------------------------------

    def creer_journal(
        self,
        *,
        auteur_id: uuid.UUID,
        code: str,
        libelle: str,
        type_journal: TypeJournal,
    ) -> Journal:
        if self.journaux.obtenir_par_code(code) is not None:
            raise Conflit(f"Le journal {code} existe déjà pour cette entreprise.")

        journal = Journal(code=code, libelle=libelle, type_journal=type_journal.value, est_defaut=False)
        # Un journal de banque ou de caisse a son compte de trésorerie : créé
        # sous la racine 5211 (banque) ou 5711 (caisse) puis lié au journal.
        if type_journal in (TypeJournal.BANQUE, TypeJournal.CAISSE):
            compte = self._creer_compte_tresorerie(auteur_id=auteur_id, type_journal=type_journal, libelle=libelle)
            journal.compte_tresorerie_id = compte.id
        self.journaux.ajouter(journal)
        self.journal_activite.enregistrer(
            module="comptabilite",
            type_action=TypeAction.CREER,
            utilisateur_id=auteur_id,
            entreprise_id=self.entreprise_id,
            type_objet="Journal",
            objet_id=journal.id,
            description=f"Création du journal {code} — {libelle}.",
            valeurs_apres={
                "code": code,
                "libelle": libelle,
                "type_journal": type_journal.value,
                "compte_tresorerie_id": str(journal.compte_tresorerie_id) if journal.compte_tresorerie_id else None,
            },
        )
        return journal

    def _creer_compte_tresorerie(
        self, *, auteur_id: uuid.UUID, type_journal: TypeJournal, libelle: str
    ) -> Compte:
        """Premier numéro libre 521101…521199 (banque) ou 571101…571199 (caisse),
        sous-compte du 521100 / 571100 du plan s'il existe."""
        racine = "5211" if type_journal == TypeJournal.BANQUE else "5711"
        parent = self.comptes_globaux.obtenir_par_numero(f"{racine}00")
        for rang in range(1, 100):
            numero = f"{racine}{rang:02d}"
            if (
                self.comptes_globaux.obtenir_par_numero(numero) is None
                and self.comptes.obtenir_par_numero_extension(numero) is None
            ):
                return self.creer_extension_compte(
                    auteur_id=auteur_id,
                    numero=numero,
                    libelle=libelle[:150].upper(),
                    classe=5,
                    compte_parent_id=parent.id if parent is not None else None,
                )
        raise ValidationMetier(f"Plus aucun numéro de compte libre sous {racine}.")

    def reactiver_journal(self, journal_id: uuid.UUID, *, auteur_id: uuid.UUID) -> None:
        journal = self._obtenir_journal_ou_lever(journal_id)
        if journal.actif:
            raise ValidationMetier("Ce journal est déjà actif.")
        journal.actif = True
        self.db.flush()
        self.journal_activite.enregistrer(
            module="comptabilite",
            type_action=TypeAction.ANNULER,
            utilisateur_id=auteur_id,
            entreprise_id=self.entreprise_id,
            type_objet="Journal",
            objet_id=journal.id,
            description=f"Réactivation du journal {journal.code}.",
            valeurs_avant={"actif": False},
            valeurs_apres={"actif": True},
        )

    def supprimer_journal(self, journal_id: uuid.UUID, *, auteur_id: uuid.UUID) -> None:
        """Seuls les journaux créés par l'utilisateur, sans aucune écriture
        (brouillon ou validée), peuvent être supprimés. Le compte de
        trésorerie créé avec le journal est supprimé aussi s'il n'est pas
        utilisé ; sinon il est conservé."""
        journal = self._obtenir_journal_ou_lever(journal_id)
        if journal.est_defaut or journal.type_journal == TypeJournal.A_NOUVEAUX.value:
            raise ValidationMetier(
                f"Le journal {journal.code} est un journal par défaut : il ne peut pas être "
                "supprimé (seulement désactivé)."
            )
        if self.ecritures.lister(journal_id=journal.id, limite=1):
            raise ValidationMetier(
                f"Le journal {journal.code} contient des écritures : suppression refusée."
            )
        code, libelle, compte_id = journal.code, journal.libelle, journal.compte_tresorerie_id
        try:
            with self.db.begin_nested():
                self.db.delete(journal)
                self.db.flush()
        except IntegrityError:
            raise ValidationMetier(
                f"Le journal {code} est encore utilisé (modèle d'écriture, écriture récurrente, "
                "compte bancaire…) : désactive-le plutôt."
            ) from None
        self.journal_activite.enregistrer(
            module="comptabilite",
            type_action=TypeAction.SUPPRIMER,
            utilisateur_id=auteur_id,
            entreprise_id=self.entreprise_id,
            type_objet="Journal",
            objet_id=journal_id,
            description=f"Suppression du journal {code} — {libelle}.",
            valeurs_avant={"code": code, "libelle": libelle},
        )
        if compte_id is not None:
            try:
                with self.db.begin_nested():
                    self.supprimer_extension_compte(compte_id, auteur_id=auteur_id)
            except ValidationMetier:
                pass  # compte utilisé ailleurs : conservé

    def numero_compte(self, compte_id: uuid.UUID | None) -> str | None:
        if compte_id is None:
            return None
        compte = self.comptes.obtenir(compte_id)
        return compte.numero if compte is not None else None

    def desactiver_journal(self, journal_id: uuid.UUID, *, auteur_id: uuid.UUID) -> None:
        journal = self._obtenir_journal_ou_lever(journal_id)
        if not journal.actif:
            raise ValidationMetier("Ce journal est déjà désactivé.")
        journal.actif = False
        self.db.flush()
        self.journal_activite.enregistrer(
            module="comptabilite",
            type_action=TypeAction.ARCHIVER,
            utilisateur_id=auteur_id,
            entreprise_id=self.entreprise_id,
            type_objet="Journal",
            objet_id=journal.id,
            description=f"Désactivation du journal {journal.code}.",
            valeurs_avant={"actif": True},
            valeurs_apres={"actif": False},
        )

    def obtenir_journal(self, journal_id: uuid.UUID) -> Journal:
        return self._obtenir_journal_ou_lever(journal_id)

    def lister_journaux(self, *, actifs_seulement: bool = True) -> list[Journal]:
        journaux = self.journaux.lister()
        if actifs_seulement:
            journaux = [j for j in journaux if j.actif]
        return journaux

    # --- Écritures : création et modification (brouillon uniquement) -------

    # --- Modèles d'écriture (saisie par modèle) -----------------------------

    def creer_modele(
        self,
        *,
        auteur_id: uuid.UUID,
        code: str,
        libelle: str,
        journal_id: uuid.UUID,
        lignes: list[LigneModeleSaisie],
    ) -> ModeleEcriture:
        self._obtenir_journal_ou_lever(journal_id)
        if self.modeles.obtenir_par_code(code) is not None:
            raise Conflit(f"Le modèle {code} existe déjà pour cette entreprise.")
        self._valider_lignes_modele(lignes)

        modele = ModeleEcriture(code=code, libelle=libelle, journal_id=journal_id)
        self.modeles.ajouter(modele)
        self._remplacer_lignes_modele(modele.id, lignes)

        self.journal_activite.enregistrer(
            module="comptabilite",
            type_action=TypeAction.CREER,
            utilisateur_id=auteur_id,
            entreprise_id=self.entreprise_id,
            type_objet="ModeleEcriture",
            objet_id=modele.id,
            description=f"Création du modèle d'écriture '{code}'.",
            valeurs_apres={"code": code, "libelle": libelle},
        )
        return modele

    def modifier_modele(
        self,
        modele_id: uuid.UUID,
        *,
        auteur_id: uuid.UUID,
        code: str | None = None,
        libelle: str | None = None,
        journal_id: uuid.UUID | None = None,
        actif: bool | None = None,
        lignes: list[LigneModeleSaisie] | None = None,
    ) -> ModeleEcriture:
        modele = self._obtenir_modele_ou_lever(modele_id)

        if code is not None and code != modele.code:
            if self.modeles.obtenir_par_code(code) is not None:
                raise Conflit(f"Le modèle {code} existe déjà pour cette entreprise.")
            modele.code = code
        if libelle is not None:
            modele.libelle = libelle
        if journal_id is not None:
            self._obtenir_journal_ou_lever(journal_id)
            modele.journal_id = journal_id
        if actif is not None:
            modele.actif = actif
        if lignes is not None:
            self._valider_lignes_modele(lignes)
            self.lignes_modele.supprimer_pour_modele(modele_id)
            self._remplacer_lignes_modele(modele_id, lignes)
        self.db.flush()

        self.journal_activite.enregistrer(
            module="comptabilite",
            type_action=TypeAction.MODIFIER,
            utilisateur_id=auteur_id,
            entreprise_id=self.entreprise_id,
            type_objet="ModeleEcriture",
            objet_id=modele.id,
            description=f"Modification du modèle d'écriture '{modele.code}'.",
        )
        return modele

    def obtenir_modele(self, modele_id: uuid.UUID) -> ModeleEcriture:
        return self._obtenir_modele_ou_lever(modele_id)

    def lister_modeles(self, *, actifs_seulement: bool = True) -> list[ModeleEcriture]:
        return self.modeles.lister(actifs_seulement=actifs_seulement)

    def lister_lignes_modele(self, modele_id: uuid.UUID) -> list[LigneModeleEcriture]:
        return self.lignes_modele.lister_pour_modele(modele_id)

    def appliquer_modele(
        self,
        modele_id: uuid.UUID,
        *,
        auteur_id: uuid.UUID,
        exercice_id: uuid.UUID,
        date_ecriture: date,
        libelle: str | None = None,
        reference_piece: str | None = None,
        montants: list[MontantLigneModele],
    ) -> Ecriture:
        """Génère une écriture brouillon à partir d'un modèle : le compte
        et le sens de chaque ligne viennent du modèle, seul le montant est
        fourni ici. Réutilise `creer_ecriture` (donc tous ses contrôles :
        exercice ouvert, compte actif, équilibre débit/crédit...) plutôt
        que de dupliquer la logique de création."""
        modele = self._obtenir_modele_ou_lever(modele_id)
        if not modele.actif:
            raise ValidationMetier(f"Le modèle {modele.code} est désactivé.")

        lignes_modele = self.lignes_modele.lister_pour_modele(modele_id)
        montants_par_ligne = {m.ligne_modele_id: m.montant for m in montants}

        lignes: list[LigneSaisie] = []
        for ligne_modele in lignes_modele:
            montant = montants_par_ligne.get(ligne_modele.id)
            if montant is None or montant == 0:
                continue
            if montant < 0:
                raise ValidationMetier("Le montant d'une ligne de modèle ne peut pas être négatif.")
            if ligne_modele.sens == "debit":
                lignes.append(
                    LigneSaisie(compte_id=ligne_modele.compte_id, debit=montant, libelle=ligne_modele.libelle)
                )
            else:
                lignes.append(
                    LigneSaisie(compte_id=ligne_modele.compte_id, credit=montant, libelle=ligne_modele.libelle)
                )

        if len(lignes) < 2:
            raise ValidationMetier(
                "Au moins deux lignes avec un montant renseigné sont nécessaires pour "
                "appliquer ce modèle."
            )

        return self.creer_ecriture(
            auteur_id=auteur_id,
            journal_id=modele.journal_id,
            exercice_id=exercice_id,
            date_ecriture=date_ecriture,
            libelle=libelle or modele.libelle,
            reference_piece=reference_piece,
            lignes=lignes,
        )

    def _valider_lignes_modele(self, lignes: list[LigneModeleSaisie]) -> None:
        if len(lignes) < 2:
            raise ValidationMetier("Un modèle doit avoir au moins deux lignes.")
        for ligne in lignes:
            if ligne.sens not in ("debit", "credit"):
                raise ValidationMetier("Le sens d'une ligne de modèle doit être 'debit' ou 'credit'.")
            compte = self._obtenir_compte_ou_lever(ligne.compte_id)
            self._verifier_compte_utilisable(compte)

    def _remplacer_lignes_modele(self, modele_id: uuid.UUID, lignes: list[LigneModeleSaisie]) -> None:
        for ligne in lignes:
            self.lignes_modele.ajouter(
                LigneModeleEcriture(
                    modele_id=modele_id,
                    compte_id=ligne.compte_id,
                    sens=ligne.sens,
                    libelle=ligne.libelle,
                )
            )

    def _obtenir_modele_ou_lever(self, modele_id: uuid.UUID) -> ModeleEcriture:
        modele = self.modeles.obtenir(modele_id)
        if modele is None:
            raise RessourceIntrouvable("Modèle d'écriture introuvable.")
        return modele

    # --- Écritures récurrentes (cahier, section 8.4) -------------------------

    def creer_ecriture_recurrente(
        self,
        *,
        auteur_id: uuid.UUID,
        code: str,
        libelle: str,
        journal_id: uuid.UUID,
        periodicite: PeriodiciteRecurrence,
        date_debut: date,
        date_fin: date | None = None,
        reference_piece: str | None = None,
        lignes: list[LigneEcritureRecurrenteSaisie],
    ) -> EcritureRecurrente:
        self._obtenir_journal_ou_lever(journal_id)
        if self.recurrentes.obtenir_par_code(code) is not None:
            raise Conflit(f"L'écriture récurrente {code} existe déjà pour cette entreprise.")
        if date_fin is not None and date_fin < date_debut:
            raise ValidationMetier("La date de fin ne peut pas être antérieure à la date de début.")
        self._valider_lignes_recurrentes(lignes)

        recurrente = EcritureRecurrente(
            code=code,
            libelle=libelle,
            journal_id=journal_id,
            periodicite=periodicite.value,
            reference_piece=reference_piece,
            date_debut=date_debut,
            date_fin=date_fin,
            prochaine_echeance=date_debut,
        )
        self.recurrentes.ajouter(recurrente)
        self._remplacer_lignes_recurrentes(recurrente.id, lignes)

        self.journal_activite.enregistrer(
            module="comptabilite",
            type_action=TypeAction.CREER,
            utilisateur_id=auteur_id,
            entreprise_id=self.entreprise_id,
            type_objet="EcritureRecurrente",
            objet_id=recurrente.id,
            description=f"Création de l'écriture récurrente '{code}'.",
            valeurs_apres={"code": code, "libelle": libelle, "periodicite": periodicite.value},
        )
        return recurrente

    def modifier_ecriture_recurrente(
        self,
        ecriture_recurrente_id: uuid.UUID,
        *,
        auteur_id: uuid.UUID,
        code: str | None = None,
        libelle: str | None = None,
        journal_id: uuid.UUID | None = None,
        periodicite: PeriodiciteRecurrence | None = None,
        date_fin: date | None = None,
        reference_piece: str | None = None,
        actif: bool | None = None,
        lignes: list[LigneEcritureRecurrenteSaisie] | None = None,
    ) -> EcritureRecurrente:
        """Mise à jour partielle. `date_debut` n'est volontairement pas
        modifiable ici (voir la note de `EcritureRecurrente` dans
        models.py) : une récurrence qui a déjà pu générer des occurrences
        ne doit pas pouvoir revenir dans le passé — seule `prochaine_
        echeance` avance, via `generer_echeances`."""
        recurrente = self._obtenir_ecriture_recurrente_ou_lever(ecriture_recurrente_id)

        if code is not None and code != recurrente.code:
            if self.recurrentes.obtenir_par_code(code) is not None:
                raise Conflit(f"L'écriture récurrente {code} existe déjà pour cette entreprise.")
            recurrente.code = code
        if libelle is not None:
            recurrente.libelle = libelle
        if journal_id is not None:
            self._obtenir_journal_ou_lever(journal_id)
            recurrente.journal_id = journal_id
        if periodicite is not None:
            recurrente.periodicite = periodicite.value
        if reference_piece is not None:
            recurrente.reference_piece = reference_piece
        if date_fin is not None:
            if date_fin < recurrente.date_debut:
                raise ValidationMetier(
                    "La date de fin ne peut pas être antérieure à la date de début."
                )
            recurrente.date_fin = date_fin
        if actif is not None:
            recurrente.actif = actif
        if lignes is not None:
            self._valider_lignes_recurrentes(lignes)
            self.lignes_recurrentes.supprimer_pour_ecriture_recurrente(ecriture_recurrente_id)
            self._remplacer_lignes_recurrentes(ecriture_recurrente_id, lignes)
        self.db.flush()

        self.journal_activite.enregistrer(
            module="comptabilite",
            type_action=TypeAction.MODIFIER,
            utilisateur_id=auteur_id,
            entreprise_id=self.entreprise_id,
            type_objet="EcritureRecurrente",
            objet_id=recurrente.id,
            description=f"Modification de l'écriture récurrente '{recurrente.code}'.",
        )
        return recurrente

    def obtenir_ecriture_recurrente(self, ecriture_recurrente_id: uuid.UUID) -> EcritureRecurrente:
        return self._obtenir_ecriture_recurrente_ou_lever(ecriture_recurrente_id)

    def lister_ecritures_recurrentes(self, *, actifs_seulement: bool = True) -> list[EcritureRecurrente]:
        return self.recurrentes.lister(actifs_seulement=actifs_seulement)

    def lister_lignes_ecriture_recurrente(
        self, ecriture_recurrente_id: uuid.UUID
    ) -> list[LigneEcritureRecurrente]:
        return self.lignes_recurrentes.lister_pour_ecriture_recurrente(ecriture_recurrente_id)

    def generer_echeances(
        self,
        ecriture_recurrente_id: uuid.UUID,
        *,
        auteur_id: uuid.UUID,
        jusquau: date,
    ) -> ResultatGenerationEcheances:
        """Génère une occurrence brouillon par échéance due (`prochaine_
        echeance <= jusquau`), en réutilisant `creer_ecriture` pour chacune
        (donc tous ses contrôles : exercice ouvert, compte actif,
        équilibre...) — même principe de délégation qu'`appliquer_modele`.

        `prochaine_echeance` avance à CHAQUE passage, succès ou échec : une
        échéance qui tombe sur un exercice clôturé (par exemple) ne doit
        jamais bloquer indéfiniment les échéances suivantes — elle est
        seulement reportée dans `ignorees`, jamais retentée automatiquement
        (même philosophie que `importer_ecritures`). Un garde-fou borne le
        nombre d'itérations pour ne jamais boucler indéfiniment sur une
        récurrence mal configurée (périodicité incohérente, `jusquau` très
        éloigné)."""
        recurrente = self._obtenir_ecriture_recurrente_ou_lever(ecriture_recurrente_id)
        if not recurrente.actif:
            raise ValidationMetier(f"L'écriture récurrente {recurrente.code} est désactivée.")

        lignes_recurrence = self.lignes_recurrentes.lister_pour_ecriture_recurrente(ecriture_recurrente_id)
        if len(lignes_recurrence) < 2:
            raise ValidationMetier(
                "L'écriture récurrente doit comporter au moins deux lignes pour générer "
                "une occurrence."
            )

        resultat = ResultatGenerationEcheances()
        iterations = 0
        while (
            recurrente.prochaine_echeance <= jusquau
            and (recurrente.date_fin is None or recurrente.prochaine_echeance <= recurrente.date_fin)
            and iterations < 500
        ):
            iterations += 1
            date_echeance = recurrente.prochaine_echeance
            try:
                exercice = self.exercices.obtenir_pour_date(date_echeance)
                if exercice is None:
                    raise ValidationMetier(f"Aucun exercice ne couvre la date {date_echeance}.")

                lignes_saisies = [
                    LigneSaisie(
                        compte_id=ligne.compte_id,
                        debit=ligne.montant if ligne.sens == "debit" else Decimal("0"),
                        credit=ligne.montant if ligne.sens == "credit" else Decimal("0"),
                        libelle=ligne.libelle,
                    )
                    for ligne in lignes_recurrence
                ]
                ecriture = self.creer_ecriture(
                    auteur_id=auteur_id,
                    journal_id=recurrente.journal_id,
                    exercice_id=exercice.id,
                    date_ecriture=date_echeance,
                    libelle=recurrente.libelle,
                    reference_piece=recurrente.reference_piece,
                    lignes=lignes_saisies,
                )
                resultat.ecritures_creees.append(ecriture)
            except (ValidationMetier, RessourceIntrouvable) as erreur:
                resultat.ignorees.append(EcheanceIgnoree(date_echeance=date_echeance, raison=str(erreur)))
            finally:
                # Avance toujours, même en cas d'échec — voir la docstring.
                # L'ancre reste `date_debut.day` (jamais le jour de la
                # dernière occurrence, voir `_ajouter_mois`), pour ne
                # jamais dériver définitivement vers un jour plus petit
                # après un mois court.
                recurrente.prochaine_echeance = _prochaine_echeance(
                    date_echeance, recurrente.periodicite, jour_ancre=recurrente.date_debut.day
                )

        self.db.flush()
        self.journal_activite.enregistrer(
            module="comptabilite",
            type_action=TypeAction.CREER,
            utilisateur_id=auteur_id,
            entreprise_id=self.entreprise_id,
            type_objet="EcritureRecurrente",
            objet_id=recurrente.id,
            description=(
                f"Génération des échéances de '{recurrente.code}' jusqu'au {jusquau} : "
                f"{len(resultat.ecritures_creees)} écriture(s) créée(s), "
                f"{len(resultat.ignorees)} ignorée(s)."
            ),
            valeurs_apres={
                "creees": len(resultat.ecritures_creees),
                "ignorees": len(resultat.ignorees),
            },
        )
        return resultat

    def _valider_lignes_recurrentes(self, lignes: list[LigneEcritureRecurrenteSaisie]) -> None:
        if len(lignes) < 2:
            raise ValidationMetier("Une écriture récurrente doit avoir au moins deux lignes.")
        for ligne in lignes:
            if ligne.sens not in ("debit", "credit"):
                raise ValidationMetier("Le sens d'une ligne récurrente doit être 'debit' ou 'credit'.")
            if ligne.montant <= 0:
                raise ValidationMetier("Le montant d'une ligne récurrente doit être strictement positif.")
            compte = self._obtenir_compte_ou_lever(ligne.compte_id)
            self._verifier_compte_utilisable(compte)
        total_debit = sum((l.montant for l in lignes if l.sens == "debit"), Decimal("0"))
        total_credit = sum((l.montant for l in lignes if l.sens == "credit"), Decimal("0"))
        if total_debit != total_credit:
            raise ValidationMetier(
                "L'écriture récurrente n'est pas équilibrée : total débit "
                f"{total_debit} ≠ total crédit {total_credit}."
            )

    def _remplacer_lignes_recurrentes(
        self, ecriture_recurrente_id: uuid.UUID, lignes: list[LigneEcritureRecurrenteSaisie]
    ) -> None:
        for ligne in lignes:
            self.lignes_recurrentes.ajouter(
                LigneEcritureRecurrente(
                    ecriture_recurrente_id=ecriture_recurrente_id,
                    compte_id=ligne.compte_id,
                    sens=ligne.sens,
                    montant=ligne.montant,
                    libelle=ligne.libelle,
                )
            )

    def _obtenir_ecriture_recurrente_ou_lever(
        self, ecriture_recurrente_id: uuid.UUID
    ) -> EcritureRecurrente:
        recurrente = self.recurrentes.obtenir(ecriture_recurrente_id)
        if recurrente is None:
            raise RessourceIntrouvable("Écriture récurrente introuvable.")
        return recurrente

    # --- Écritures ------------------------------------------------------------

    def creer_ecriture(
        self,
        *,
        auteur_id: uuid.UUID,
        journal_id: uuid.UUID,
        exercice_id: uuid.UUID,
        date_ecriture: date,
        libelle: str,
        lignes: list[LigneSaisie],
        reference_piece: str | None = None,
    ) -> Ecriture:
        journal = self._obtenir_journal_ou_lever(journal_id)
        if not journal.actif:
            raise ValidationMetier("Ce journal est désactivé.")
        self._verifier_ran_non_modifiable(journal)
        exercice = self._obtenir_exercice_ou_lever(exercice_id)
        self._verifier_exercice_ouvert(exercice)
        self._verifier_date_dans_exercice(date_ecriture, exercice)
        self._verifier_mois_ouvert(journal, date_ecriture, exercice_id)
        self._valider_lignes(lignes)

        ecriture = Ecriture(
            journal_id=journal_id,
            exercice_id=exercice_id,
            date_ecriture=date_ecriture,
            libelle=libelle,
            reference_piece=reference_piece,
            statut=StatutEcriture.BROUILLON.value,
        )
        self.ecritures.ajouter(ecriture)
        self._remplacer_lignes(ecriture.id, lignes, date_ecriture=date_ecriture)

        self.journal_activite.enregistrer(
            module="comptabilite",
            type_action=TypeAction.CREER,
            utilisateur_id=auteur_id,
            entreprise_id=self.entreprise_id,
            type_objet="Ecriture",
            objet_id=ecriture.id,
            description=f"Création de l'écriture '{libelle}' (brouillon).",
            valeurs_apres={"journal_id": str(journal_id), "libelle": libelle},
        )
        return ecriture

    def creer_ecriture_validee(
        self,
        *,
        auteur_id: uuid.UUID,
        journal_id: uuid.UUID,
        date_ecriture: date,
        libelle: str,
        lignes: list[LigneSaisie],
        exercice_id: uuid.UUID | None = None,
        reference_piece: str | None = None,
    ) -> Ecriture:
        """Saisie manuelle « en une étape » : crée l'écriture ET la valide
        immédiatement (plus d'étape brouillon pour l'utilisateur).

        - `exercice_id` est facultatif : à défaut, l'exercice qui couvre
          `date_ecriture` est retrouvé automatiquement (même règle que
          l'import d'écritures).
        - Une ligne sans libellé reprend celui de l'écriture, pour que le
          libellé soit uniforme sur toutes les lignes.
        - Le numéro de pièce est attribué par le logiciel (numéro
          séquentiel de la validation) ; il remplace `reference_piece`
          seulement si l'utilisateur n'en a pas fourni.

        Réservé à la saisie manuelle : l'import, les modèles, les
        récurrentes et la duplication continuent d'utiliser `creer_ecriture`
        (brouillon) — leur comportement ne change pas."""
        if exercice_id is None:
            exercice = self.exercices.obtenir_pour_date(date_ecriture)
            if exercice is None:
                raise ValidationMetier(
                    f"Aucun exercice ne couvre la date {date_ecriture.isoformat()}."
                )
            exercice_id = exercice.id

        lignes_uniformes = [
            LigneSaisie(
                compte_id=ligne.compte_id,
                debit=ligne.debit,
                credit=ligne.credit,
                tiers_id=ligne.tiers_id,
                libelle=ligne.libelle or libelle,
                date_echeance=ligne.date_echeance,
            )
            for ligne in lignes
        ]
        ecriture = self.creer_ecriture(
            auteur_id=auteur_id,
            journal_id=journal_id,
            exercice_id=exercice_id,
            date_ecriture=date_ecriture,
            libelle=libelle,
            lignes=lignes_uniformes,
            reference_piece=reference_piece,
        )
        ecriture = self.valider_ecriture(ecriture.id, auteur_id=auteur_id)
        if not ecriture.reference_piece:
            ecriture.reference_piece = ecriture.numero
            self.db.flush()
        return ecriture

    def modifier_ecriture(
        self,
        ecriture_id: uuid.UUID,
        *,
        auteur_id: uuid.UUID,
        date_ecriture: date | None = None,
        libelle: str | None = None,
        reference_piece: str | None = None,
        lignes: list[LigneSaisie] | None = None,
    ) -> Ecriture:
        ecriture = self._obtenir_ecriture_ou_lever(ecriture_id)
        self._verifier_brouillon(ecriture)
        self._verifier_exercice_ouvert(self._obtenir_exercice_ou_lever(ecriture.exercice_id))
        journal = self._obtenir_journal_ou_lever(ecriture.journal_id)
        self._verifier_ran_non_modifiable(journal)

        if date_ecriture is not None or lignes is not None:
            exercice = self._obtenir_exercice_ou_lever(ecriture.exercice_id)
            date_cible = date_ecriture or ecriture.date_ecriture
            self._verifier_date_dans_exercice(date_cible, exercice)
            self._verifier_mois_ouvert(journal, date_cible, ecriture.exercice_id)
        if lignes is not None:
            self._valider_lignes(lignes)

        if date_ecriture is not None:
            ecriture.date_ecriture = date_ecriture
        if libelle is not None:
            ecriture.libelle = libelle
        if reference_piece is not None:
            ecriture.reference_piece = reference_piece
        if lignes is not None:
            self.lignes_ecriture.supprimer_pour_ecriture(ecriture_id)
            self._remplacer_lignes(ecriture_id, lignes, date_ecriture=ecriture.date_ecriture)
        self.db.flush()

        self.journal_activite.enregistrer(
            module="comptabilite",
            type_action=TypeAction.MODIFIER,
            utilisateur_id=auteur_id,
            entreprise_id=self.entreprise_id,
            type_objet="Ecriture",
            objet_id=ecriture.id,
            description=f"Modification de l'écriture '{ecriture.libelle}' (brouillon).",
        )
        return ecriture

    def supprimer_ecriture(self, ecriture_id: uuid.UUID, *, auteur_id: uuid.UUID) -> None:
        ecriture = self._obtenir_ecriture_ou_lever(ecriture_id)
        self._verifier_brouillon(ecriture)
        self._verifier_exercice_ouvert(self._obtenir_exercice_ou_lever(ecriture.exercice_id))
        self._verifier_ran_non_modifiable(self._obtenir_journal_ou_lever(ecriture.journal_id))
        self.db.delete(ecriture)  # les lignes suivent par ondelete=CASCADE
        self.db.flush()
        self.journal_activite.enregistrer(
            module="comptabilite",
            type_action=TypeAction.SUPPRIMER,
            utilisateur_id=auteur_id,
            entreprise_id=self.entreprise_id,
            type_objet="Ecriture",
            objet_id=ecriture_id,
            description="Suppression d'une écriture en brouillon.",
        )

    # --- À-nouveaux (cahier, section 7.2) -----------------------------------

    CODE_JOURNAL_A_NOUVEAUX = "AN"
    # Seuls les comptes de bilan se reportent — les comptes de gestion
    # (classes 6/7) sont soldés par la clôture, jamais reportés : ouvrir
    # l'exercice N avec un solde de charges/produits de N-1 n'aurait pas
    # de sens comptable.
    CLASSES_BILAN = (1, 2, 3, 4, 5)

    def generer_a_nouveaux(
        self,
        exercice_id: uuid.UUID,
        *,
        auteur_id: uuid.UUID,
        regenerer: bool = False,  # conservé pour compatibilité : on écrase toujours
        motif: str | None = None,  # conservé pour compatibilité : plus exigé
    ) -> Ecriture:
        """Voir `_generer_a_nouveaux`. V6 : si des à-nouveaux existent déjà pour
        l'exercice, ils sont SUPPRIMÉS puis recréés à partir des soldes de
        clôture de l'exercice précédent (plus de motif, plus d'extourne)."""
        self._ran_interne = True
        try:
            return self._generer_a_nouveaux(exercice_id, auteur_id=auteur_id)
        finally:
            self._ran_interne = False

    def _journal_a_nouveaux(self, *, creer: bool = True) -> Journal | None:
        """Le journal des à-nouveaux de l'entreprise : UN SEUL, identifié par son
        TYPE (`a_nouveaux`) et non par son seul code — une entreprise dont le
        journal par défaut avait un autre code ne se retrouve plus avec un
        second journal créé à côté. S'il y en a plusieurs (anciennes données),
        on prend celui de code « AN », sinon le premier. Créé à la demande
        (code « AN », libellé « À nouveau ») s'il n'existe pas."""
        candidats = [j for j in self.journaux.lister() if j.type_journal == TypeJournal.A_NOUVEAUX.value]
        if candidats:
            candidats.sort(key=lambda j: (j.code != self.CODE_JOURNAL_A_NOUVEAUX, j.code))
            return candidats[0]
        if not creer:
            return None
        journal = Journal(
            code=self.CODE_JOURNAL_A_NOUVEAUX,
            libelle="À nouveau",
            type_journal=TypeJournal.A_NOUVEAUX.value,
            est_defaut=True,
        )
        self.journaux.ajouter(journal)
        return journal

    def _supprimer_a_nouveaux_existants(
        self, exercice: Exercice, journal: Journal, *, auteur_id: uuid.UUID
    ) -> int:
        """Supprime (définitivement) les écritures d'à-nouveaux de l'exercice.
        Les lettrages portés par leurs lignes sont annulés pour TOUT le groupe
        de même lettre (sinon les lignes restantes seraient lettrées sans
        contrepartie). Renvoie le nombre d'écritures supprimées."""
        anciennes = self.ecritures.lister(journal_id=journal.id, exercice_id=exercice.id, limite=10000)
        if not anciennes:
            return 0
        self._verifier_exercice_ouvert(exercice)
        lettres: set[tuple[uuid.UUID, str]] = set()
        for ancienne in anciennes:
            for ligne in self.lignes_ecriture.lister_pour_ecriture(ancienne.id):
                if ligne.code_lettrage:
                    lettres.add((ligne.compte_id, ligne.code_lettrage))
        for compte_id, code in lettres:
            for ligne in self.lignes_ecriture.lister_par_code_lettrage(code):
                if ligne.compte_id == compte_id:
                    ligne.code_lettrage = None
        self.db.flush()
        for ancienne in anciennes:
            self.db.delete(ancienne)  # les lignes suivent par ondelete=CASCADE
        self.db.flush()
        self.journal_activite.enregistrer(
            module="comptabilite",
            type_action=TypeAction.SUPPRIMER,
            utilisateur_id=auteur_id,
            entreprise_id=self.entreprise_id,
            type_objet="Ecriture",
            description=(
                f"Suppression de {len(anciennes)} écriture(s) d'à-nouveaux de l'exercice "
                f"{exercice.date_debut} avant régénération."
            ),
            valeurs_apres={"exercice_id": str(exercice.id), "ecritures_supprimees": len(anciennes)},
        )
        return len(anciennes)

    def _generer_a_nouveaux(self, exercice_id: uuid.UUID, *, auteur_id: uuid.UUID) -> Ecriture:
        """Crée et valide une écriture qui reporte, compte par compte, le
        solde de clôture des comptes de bilan de l'exercice précédent vers
        l'exercice `exercice_id`, dans le journal des à-nouveaux (« AN »), créé
        à la demande. Si des à-nouveaux existent déjà pour cet exercice, ils
        sont d'abord supprimés (V6 : « supprime et récrée »).

        Refuse si l'exercice précédent n'est pas défini ou pas clôturé, ou si
        l'exercice cible est clôturé."""
        exercice = self._obtenir_exercice_ou_lever(exercice_id)
        precedent = self._trouver_exercice_precedent(exercice)
        if precedent is None:
            raise ValidationMetier("Cet exercice n'a pas d'exercice précédent défini.")
        if exercice.exercice_precedent_id != precedent.id:
            exercice.exercice_precedent_id = precedent.id
            self.db.flush()
        if precedent.statut != StatutExercice.CLOTURE.value:
            raise ValidationMetier(
                "L'exercice précédent doit être clôturé avant de générer les à-nouveaux."
            )
        self._verifier_exercice_ouvert(exercice)

        journal = self._journal_a_nouveaux()
        regenere = self._supprimer_a_nouveaux_existants(exercice, journal, auteur_id=auteur_id) > 0

        reporting = RepositoryReporting(self.db, self.entreprise_id)
        # Solde (débit - crédit) de chaque compte de bilan à reporter.
        soldes: dict[uuid.UUID, Decimal] = {}
        for compte_id, _numero, _libelle, classe, total_debit, total_credit in reporting.totaux_par_compte(
            precedent.id
        ):
            if classe not in self.CLASSES_BILAN:
                continue
            solde = total_debit - total_credit
            if solde != 0:
                soldes[compte_id] = solde

        # Les comptes de gestion (6/7) ne sont pas reportés : les soldes des
        # classes 1 à 5 ne s'équilibrent donc plus entre eux, et l'écart EST le
        # résultat de l'exercice. Il est versé en 1301 (bénéfice, au crédit)
        # ou en 1309 (perte, au débit) — résultat en instance d'affectation —
        # soit 130100 / 130900 dans le plan à 6 chiffres.
        ecart = sum(soldes.values(), Decimal("0"))
        if ecart != 0:
            numero_resultat = "130100" if ecart > 0 else "130900"
            compte_resultat = self._compte_par_numero_ou_lever(numero_resultat)
            soldes[compte_resultat.id] = soldes.get(compte_resultat.id, Decimal("0")) - ecart

        lignes: list[LigneSaisie] = []
        for compte_id, solde in soldes.items():
            if solde > 0:
                lignes.append(LigneSaisie(compte_id=compte_id, debit=solde, libelle="À-nouveau"))
            elif solde < 0:
                lignes.append(LigneSaisie(compte_id=compte_id, credit=-solde, libelle="À-nouveau"))

        if len(lignes) < 2:
            raise ValidationMetier(
                "Aucun solde de bilan à reporter depuis l'exercice précédent."
            )

        ecriture = self.creer_ecriture(
            auteur_id=auteur_id,
            journal_id=journal.id,
            exercice_id=exercice_id,
            date_ecriture=exercice.date_debut,
            libelle=(
                f"À-nouveaux — report de l'exercice {precedent.date_debut.year}"
                + (" (régénéré)" if regenere else "")
            ),
            lignes=lignes,
        )
        return self.valider_ecriture(ecriture.id, auteur_id=auteur_id)

    # --- Clôture d'exercice (cahier, section 7.2) ----------------------------

    def cloturer_exercice(
        self,
        exercice_id: uuid.UUID,
        *,
        auteur_id: uuid.UUID,
        creer_exercice_suivant: bool = True,
        generer_a_nouveaux: bool = True,
    ) -> "ResultatCloture":
        """Clôture l'exercice : contrôle qu'aucune écriture n'est en brouillon et
        que les écritures validées sont équilibrées (hors classe 9), clôture les
        mois de travail encore ouverts, passe l'exercice à « Clôturé », puis
        — si demandé — crée l'exercice suivant (s'il n'existe pas) et y génère
        les à-nouveaux (soldes des classes 1 à 5). Tout se fait dans la
        transaction de l'appelant : une erreur annule l'ensemble."""
        exercice = self._obtenir_exercice_ou_lever(exercice_id)
        if exercice.statut == StatutExercice.CLOTURE.value:
            raise ValidationMetier("Cet exercice est déjà clôturé.")

        brouillons = self.ecritures.lister(exercice_id=exercice_id, statut=StatutEcriture.BROUILLON.value)
        if brouillons:
            raise ValidationMetier(
                f"{len(brouillons)} écriture(s) sont encore en brouillon : valide-les ou "
                "supprime-les avant de clôturer l'exercice."
            )
        reporting = RepositoryReporting(self.db, self.entreprise_id)
        total_debit = Decimal("0")
        total_credit = Decimal("0")
        for _id, numero, _lib, classe, debit, credit in reporting.totaux_par_compte(exercice_id):
            if classe == 9:
                continue
            total_debit += debit
            total_credit += credit
        if total_debit != total_credit:
            raise ValidationMetier(
                "Les écritures de l'exercice ne sont pas équilibrées : total débit "
                f"{total_debit} ≠ total crédit {total_credit}. Corrige avant de clôturer."
            )

        for periode in self.periodes.lister_pour_exercice(exercice_id):
            if periode.statut == StatutPeriode.OUVERTE.value:
                periode.statut = StatutPeriode.CLOTUREE.value
        exercice.statut = StatutExercice.CLOTURE.value
        self.db.flush()
        self.journal_activite.enregistrer(
            module="exercices",
            type_action=TypeAction.VALIDER,
            utilisateur_id=auteur_id,
            entreprise_id=self.entreprise_id,
            type_objet="Exercice",
            objet_id=exercice.id,
            description="Clôture de l'exercice.",
            valeurs_avant={"statut": StatutExercice.OUVERT.value},
            valeurs_apres={"statut": StatutExercice.CLOTURE.value},
        )

        suivant = self._trouver_exercice_suivant(exercice)
        if suivant is None and creer_exercice_suivant:
            suivant = self._creer_exercice_suivant(exercice, auteur_id=auteur_id)
        elif suivant is not None and suivant.exercice_precedent_id is None:
            suivant.exercice_precedent_id = exercice.id
            self.db.flush()
        if suivant is not None:
            self._assurer_mois_de_travail(suivant, auteur_id=auteur_id)

        resultat = ResultatCloture(exercice=exercice, exercice_suivant=suivant)
        if not generer_a_nouveaux:
            return resultat
        if suivant is None:
            resultat.avertissement = (
                "Aucun exercice suivant : crée-le, puis génère les à-nouveaux depuis la liste des exercices."
            )
            return resultat
        # V6 : des à-nouveaux déjà présents sont écrasés (supprimés puis recréés).
        # Point de sauvegarde : si la régénération échoue, l'ancien report
        # reste intact et la clôture, elle, est conservée.
        savepoint = self.db.begin_nested()
        try:
            self.generer_a_nouveaux(suivant.id, auteur_id=auteur_id)
            savepoint.commit()
            resultat.a_nouveaux_generes = True
        except ValidationMetier as erreur:
            savepoint.rollback()
            resultat.avertissement = f"À-nouveaux non générés : {erreur}"
        return resultat

    def _trouver_exercice_suivant(self, exercice: Exercice) -> Exercice | None:
        """Exercice déjà créé qui suit celui-ci : celui qui lui est lié, sinon
        le premier qui commence après sa fin (on ne recrée jamais un exercice
        qui existe déjà)."""
        candidats = self.exercices.lister(limite=1000)
        for autre in candidats:
            if autre.exercice_precedent_id == exercice.id and autre.date_debut > exercice.date_fin:
                return autre
        suivants = [a for a in candidats if a.date_debut > exercice.date_fin]
        return min(suivants, key=lambda a: a.date_debut) if suivants else None

    def _trouver_exercice_precedent(self, exercice: Exercice) -> Exercice | None:
        """Exercice qui précède dans le temps : le dernier qui finit avant le
        début de celui-ci. Se fie aux dates, jamais au seul lien enregistré
        (un lien erroné inverserait N et N-1)."""
        avant = [a for a in self.exercices.lister(limite=1000) if a.date_fin < exercice.date_debut]
        return max(avant, key=lambda a: a.date_fin) if avant else None

    def _compte_par_numero_ou_lever(self, numero: str) -> Compte:
        compte = self.comptes_globaux.obtenir_par_numero(numero) or self.comptes.obtenir_par_numero_extension(numero)
        if compte is None:
            raise ValidationMetier(
                f"Le compte {numero} (résultat en instance d'affectation) est introuvable dans le plan "
                "comptable : il est nécessaire pour reporter le résultat de l'exercice."
            )
        return compte

    def _creer_exercice_suivant(self, exercice: Exercice, *, auteur_id: uuid.UUID) -> Exercice:
        """Même durée en mois que l'exercice clôturé, à compter du lendemain."""
        debut = exercice.date_fin + timedelta(days=1)
        duree = (exercice.date_fin.year - exercice.date_debut.year) * 12 + (
            exercice.date_fin.month - exercice.date_debut.month
        ) + 1
        index = debut.year * 12 + (debut.month - 1) + duree - 1
        annee, mois = divmod(index, 12)
        fin = date(annee, mois + 1, calendar.monthrange(annee, mois + 1)[1])
        suivant = Exercice(
            date_debut=debut,
            date_fin=fin,
            statut=StatutExercice.OUVERT.value,
            exercice_precedent_id=exercice.id,
        )
        self.exercices.ajouter(suivant)
        self.journal_activite.enregistrer(
            module="exercices",
            type_action=TypeAction.CREER,
            utilisateur_id=auteur_id,
            entreprise_id=self.entreprise_id,
            type_objet="Exercice",
            objet_id=suivant.id,
            description=f"Création automatique de l'exercice {debut} → {fin} à la clôture du précédent.",
            valeurs_apres={"date_debut": str(debut), "date_fin": str(fin)},
        )
        return suivant

    def _assurer_mois_de_travail(self, exercice: Exercice, *, auteur_id: uuid.UUID) -> None:
        """Crée les mois de travail manquants (idempotent) : un exercice
        suivant, créé à la main ou automatiquement, a toujours ses 12 mois."""
        from app.modules.exercices.service import ServiceExercices  # import local : évite un cycle

        ServiceExercices(self.db, self.entreprise_id).generer_periodes_mensuelles(
            exercice.id, auteur_id=auteur_id
        )

    # --- Écritures : validation, immuabilité, extourne ----------------------

    def valider_ecriture(self, ecriture_id: uuid.UUID, *, auteur_id: uuid.UUID) -> Ecriture:
        ecriture = self._obtenir_ecriture_ou_lever(ecriture_id)
        if ecriture.statut == StatutEcriture.VALIDEE.value:
            raise ValidationMetier("Cette écriture est déjà validée.")

        lignes = self.lignes_ecriture.lister_pour_ecriture(ecriture.id)
        self._verifier_equilibre(lignes)

        exercice = self._obtenir_exercice_ou_lever(ecriture.exercice_id)
        self._verifier_exercice_ouvert(exercice)
        journal = self._obtenir_journal_ou_lever(ecriture.journal_id)
        self._verifier_mois_ouvert(journal, ecriture.date_ecriture, ecriture.exercice_id)

        # Voir la note de tête de fichier sur la limite de concurrence de
        # ce calcul de numéro.
        compteur = self.ecritures.compter_validees(
            journal_id=ecriture.journal_id, exercice_id=ecriture.exercice_id
        )
        numero = f"{journal.code}-{exercice.date_debut.year}-{compteur + 1:05d}"

        ecriture.statut = StatutEcriture.VALIDEE.value
        ecriture.numero = numero
        self.db.flush()
        self.journal_activite.enregistrer(
            module="comptabilite",
            type_action=TypeAction.VALIDER,
            utilisateur_id=auteur_id,
            entreprise_id=self.entreprise_id,
            type_objet="Ecriture",
            objet_id=ecriture.id,
            description=f"Validation de l'écriture {numero}.",
            valeurs_avant={"statut": StatutEcriture.BROUILLON.value},
            valeurs_apres={"statut": StatutEcriture.VALIDEE.value, "numero": numero},
        )
        # V7 : une extourne validée d'une écriture de stock remet aussi le STOCK à
        # jour (mouvement inverse). Import local : pas de dépendance au chargement.
        if ecriture.ecriture_extournee_id is not None:
            from app.modules.stocks.service import ServiceStocks

            ServiceStocks(self.db, self.entreprise_id).repercuter_extourne(ecriture, auteur_id=auteur_id)
        return ecriture

    def dupliquer_ecriture(
        self,
        ecriture_id: uuid.UUID,
        *,
        auteur_id: uuid.UUID,
        date_ecriture: date,
        exercice_id: uuid.UUID | None = None,
        libelle: str | None = None,
    ) -> Ecriture:
        """Copie les lignes d'une écriture (brouillon ou validée) vers une
        NOUVELLE écriture en brouillon, sur le même journal — l'originale
        n'est jamais modifiée. "Contrôlée" : pas une copie aveugle, cette
        méthode ne fait que rassembler les lignes d'origine et délègue
        ensuite à `creer_ecriture`, qui réapplique TOUS ses contrôles sur
        la cible (exercice ouvert, date dans l'exercice, compte toujours
        actif, équilibre) — une duplication peut donc être refusée si,
        par exemple, un compte utilisé a été désactivé depuis, ou si
        l'exercice cible est clôturé.

        `exercice_id` est optionnel : par défaut, le même exercice que
        l'originale ; le fournir permet de dupliquer vers un autre
        exercice (utile en tout début de nouvel exercice, en attendant
        les écritures récurrentes — cahier, section 8.3)."""
        originale = self._obtenir_ecriture_ou_lever(ecriture_id)
        lignes_originales = self.lignes_ecriture.lister_pour_ecriture(originale.id)
        lignes = [
            LigneSaisie(
                compte_id=ligne.compte_id,
                debit=ligne.debit,
                credit=ligne.credit,
                tiers_id=ligne.tiers_id,
                libelle=ligne.libelle,
            )
            for ligne in lignes_originales
        ]
        return self.creer_ecriture(
            auteur_id=auteur_id,
            journal_id=originale.journal_id,
            exercice_id=exercice_id or originale.exercice_id,
            date_ecriture=date_ecriture,
            libelle=libelle or f"Copie de « {originale.libelle} »",
            reference_piece=originale.reference_piece,
            lignes=lignes,
        )

    def extourner_ecriture(
        self,
        ecriture_id: uuid.UUID,
        *,
        auteur_id: uuid.UUID,
        date_ecriture: date,
        libelle: str | None = None,
    ) -> Ecriture:
        """Crée une NOUVELLE écriture en brouillon, lignes inversées,
        référençant l'originale via `ecriture_extournee_id` — l'originale
        elle-même n'est jamais modifiée (voir models.py). La nouvelle
        écriture doit ensuite être validée séparément, comme toute
        écriture (voir `valider_ecriture`)."""
        originale = self._obtenir_ecriture_ou_lever(ecriture_id)
        if originale.statut != StatutEcriture.VALIDEE.value:
            raise ValidationMetier(
                "Seule une écriture validée peut être extournée ; une écriture en "
                "brouillon se modifie ou se supprime directement."
            )

        journal = self._obtenir_journal_ou_lever(originale.journal_id)
        self._verifier_ran_non_modifiable(journal)
        exercice = self._obtenir_exercice_ou_lever(originale.exercice_id)
        self._verifier_exercice_ouvert(exercice)
        self._verifier_date_dans_exercice(date_ecriture, exercice)
        self._verifier_mois_ouvert(journal, date_ecriture, originale.exercice_id)

        lignes_originales = self.lignes_ecriture.lister_pour_ecriture(originale.id)
        nouvelle = Ecriture(
            journal_id=originale.journal_id,
            exercice_id=originale.exercice_id,
            date_ecriture=date_ecriture,
            libelle=libelle or f"Extourne de l'écriture {originale.numero}",
            reference_piece=originale.reference_piece,
            statut=StatutEcriture.BROUILLON.value,
            ecriture_extournee_id=originale.id,
        )
        self.ecritures.ajouter(nouvelle)
        for ligne in lignes_originales:
            self.lignes_ecriture.ajouter(
                LigneEcriture(
                    ecriture_id=nouvelle.id,
                    compte_id=ligne.compte_id,
                    tiers_id=ligne.tiers_id,
                    libelle=ligne.libelle,
                    debit=ligne.credit,
                    credit=ligne.debit,
                )
            )

        self.journal_activite.enregistrer(
            module="comptabilite",
            type_action=TypeAction.ANNULER,
            utilisateur_id=auteur_id,
            entreprise_id=self.entreprise_id,
            type_objet="Ecriture",
            objet_id=nouvelle.id,
            description=f"Extourne de l'écriture {originale.numero} (brouillon à valider).",
            valeurs_avant={"ecriture_extournee_id": str(originale.id)},
        )
        return nouvelle

    def obtenir_ecriture(self, ecriture_id: uuid.UUID) -> Ecriture:
        return self._obtenir_ecriture_ou_lever(ecriture_id)

    def lister_lignes(self, ecriture_id: uuid.UUID) -> list[LigneEcriture]:
        return self.lignes_ecriture.lister_pour_ecriture(ecriture_id)

    def lister_ecritures(
        self,
        *,
        journal_id: uuid.UUID | None = None,
        exercice_id: uuid.UUID | None = None,
        statut: str | None = None,
    ) -> list[Ecriture]:
        return self.ecritures.lister(journal_id=journal_id, exercice_id=exercice_id, statut=statut)

    def lister_extournant(self, ecriture_id: uuid.UUID) -> list[Ecriture]:
        return self.ecritures.lister_extournant(ecriture_id)

    # --- Lettrage manuel (cahier, section 8.2) ------------------------------
    # Rapproche entre elles des lignes d'un même compte (compte général, ou
    # compte collectif de tiers comme 411/401 — tiers alors obligatoire) qui
    # s'annulent — typiquement une facture et son règlement. Même principe
    # que le rapprochement bancaire de `tresorerie` (même colonne
    # `code_lettrage`, même convention de code aléatoire), mais ICI les deux
    # côtés du rapprochement sont des lignes d'écriture entre elles, pas une
    # ligne d'écriture face à une ligne de relevé.

    def lister_lignes_lettrage(
        self,
        compte_id: uuid.UUID,
        *,
        tiers_id: uuid.UUID | None = None,
        lettrees: bool | None = None,
    ) -> list[LigneLettrage]:
        # V6 : tout compte général peut être lettré (plus d'exigence du
        # drapeau « lettrable », absent des plans importés) ; seuls les
        # comptes de gestion (classes 6 et 7) n'ont pas de sens ici.
        compte = self._obtenir_compte_ou_lever(compte_id)
        self._verifier_compte_lettrable(compte)
        resultats = self.lignes_ecriture.lister_pour_lettrage(
            compte_id, tiers_id=tiers_id, lettrees=lettrees
        )
        # Code du journal de chaque écriture (une seule requête) : le lettrage
        # exige des lignes d'au moins deux journaux différents.
        ids_ecritures = {ligne.ecriture_id for ligne, *_ in resultats}
        codes_journaux: dict[uuid.UUID, str] = {}
        if ids_ecritures:
            codes_journaux = {
                ecriture_id: code
                for ecriture_id, code in self.db.execute(
                    select(Ecriture.id, Journal.code)
                    .join(Journal, Journal.id == Ecriture.journal_id)
                    .where(Ecriture.id.in_(ids_ecritures))
                ).all()
            }
        return [
            LigneLettrage(
                id=ligne.id,
                ecriture_id=ligne.ecriture_id,
                date_ecriture=date_ecriture,
                numero=numero,
                reference_piece=reference_piece,
                libelle_ecriture=libelle_ecriture,
                libelle_ligne=ligne.libelle,
                debit=ligne.debit,
                credit=ligne.credit,
                tiers_id=ligne.tiers_id,
                code_lettrage=ligne.code_lettrage,
                code_journal=codes_journaux.get(ligne.ecriture_id),
            )
            for ligne, date_ecriture, numero, reference_piece, libelle_ecriture in resultats
        ]

    @staticmethod
    def _verifier_compte_lettrable(compte: Compte) -> None:
        if compte.classe in (6, 7):
            raise ValidationMetier(
                f"Le compte {compte.numero} est un compte de gestion (classe {compte.classe}) : "
                "il ne se lettre pas."
            )

    @staticmethod
    def _lettre_depuis_rang(rang: int) -> str:
        """0 -> A, 25 -> Z, 26 -> AA, 27 -> AB... (numérotation « Excel »)."""
        lettre = ""
        rang += 1
        while rang > 0:
            rang, reste = divmod(rang - 1, 26)
            lettre = chr(ord("A") + reste) + lettre
        return lettre

    def _lettres_utilisees(self, compte_id: uuid.UUID) -> set[str]:
        """Lettres déjà prises sur CE compte (une lettre est unique par compte et
        redevient libre si son lettrage est annulé)."""
        return set(
            self.db.scalars(
                select(LigneEcriture.code_lettrage)
                .where(
                    LigneEcriture.entreprise_id == self.entreprise_id,
                    LigneEcriture.compte_id == compte_id,
                    LigneEcriture.code_lettrage.isnot(None),
                )
                .distinct()
            ).all()
        )

    def prochaine_lettre(self, compte_id: uuid.UUID) -> str:
        """Aperçu (lecture seule) de la lettre automatique pour ce compte."""
        self._obtenir_compte_ou_lever(compte_id)
        return self._prochaine_lettre(compte_id)

    def _prochaine_lettre(self, compte_id: uuid.UUID) -> str:
        """Première lettre libre pour CE compte. Les anciens codes aléatoires
        (« LET… ») sont ignorés."""
        utilisees = self._lettres_utilisees(compte_id)
        rang = 0
        while self._lettre_depuis_rang(rang) in utilisees:
            rang += 1
        return self._lettre_depuis_rang(rang)

    def lettrer(
        self,
        *,
        auteur_id: uuid.UUID,
        ligne_ecriture_ids: list[uuid.UUID],
        code_lettrage: str | None = None,
    ) -> str:
        if len(ligne_ecriture_ids) < 2:
            raise ValidationMetier("Le lettrage nécessite au moins deux lignes.")
        lignes = self.lignes_ecriture.obtenir_plusieurs(ligne_ecriture_ids)
        if len(lignes) != len(set(ligne_ecriture_ids)):
            raise RessourceIntrouvable("Une ou plusieurs lignes d'écriture sont introuvables.")

        premiere = lignes[0]
        compte = self._obtenir_compte_ou_lever(premiere.compte_id)
        self._verifier_compte_lettrable(compte)

        journaux_distincts: set[uuid.UUID] = set()
        for ligne in lignes:
            if ligne.code_lettrage is not None:
                raise ValidationMetier("Une ligne déjà lettrée ne peut pas l'être à nouveau.")
            if ligne.compte_id != premiere.compte_id:
                raise ValidationMetier("Toutes les lignes doivent porter sur le même compte.")
            # Un compte collectif (411, 401...) porte les comptes de
            # plusieurs tiers à la fois : interdire de lettrer la facture
            # d'un client contre le règlement d'un autre.
            if compte.est_collectif and ligne.tiers_id != premiere.tiers_id:
                raise ValidationMetier(
                    "Toutes les lignes doivent porter sur le même tiers (compte collectif)."
                )
            ecriture = self._obtenir_ecriture_ou_lever(ligne.ecriture_id)
            if ecriture.statut != StatutEcriture.VALIDEE.value:
                raise ValidationMetier(
                    "Seules les lignes d'écritures validées peuvent être lettrées — une "
                    "écriture en brouillon reste modifiable."
                )
            journaux_distincts.add(ecriture.journal_id)

        if len(journaux_distincts) < 2:
            raise ValidationMetier(
                "Le lettrage doit rapprocher des lignes d'au moins deux journaux différents "
                "(par exemple une facture en journal d'achats et son règlement en banque)."
            )

        solde = sum((ligne.debit - ligne.credit for ligne in lignes), Decimal("0"))
        if solde != 0:
            raise ValidationMetier(f"Le lettrage n'est pas équilibré : solde {solde} ≠ 0.")

        if code_lettrage and code_lettrage.strip():
            # V7 : lettre choisie par la personne (A, B… AA) — unique PAR COMPTE.
            code = code_lettrage.strip().upper()
            if not re.fullmatch(r"[A-Z]{1,3}", code):
                raise ValidationMetier(
                    "La lettre de lettrage doit comporter de 1 à 3 lettres de l'alphabet (ex. A, B, AA)."
                )
            if code in self._lettres_utilisees(compte.id):
                raise ValidationMetier(
                    f"La lettre {code} est déjà utilisée sur le compte {compte.numero} : "
                    "choisissez-en une autre ou laissez le choix automatique."
                )
        else:
            code = self._prochaine_lettre(compte.id)
        for ligne in lignes:
            ligne.code_lettrage = code
        self.db.flush()

        self.journal_activite.enregistrer(
            module="comptabilite",
            type_action=TypeAction.VALIDER,
            utilisateur_id=auteur_id,
            entreprise_id=self.entreprise_id,
            type_objet="Compte",
            objet_id=compte.id,
            description=f"Lettrage manuel ({code}) du compte {compte.numero} : {len(lignes)} ligne(s).",
            valeurs_apres={"code_lettrage": code},
        )
        return code

    def delettrer(
        self, code_lettrage: str, *, auteur_id: uuid.UUID, compte_id: uuid.UUID | None = None
    ) -> None:
        """Annule un lettrage. Une lettre n'étant unique que PAR COMPTE, le
        compte est obligatoire dès que le code existe sur plusieurs comptes."""
        lignes = self.lignes_ecriture.lister_par_code_lettrage(code_lettrage)
        if compte_id is not None:
            lignes = [l for l in lignes if l.compte_id == compte_id]
        if not lignes:
            raise RessourceIntrouvable("Aucun lettrage trouvé pour ce code.")
        if len({l.compte_id for l in lignes}) > 1:
            raise ValidationMetier(
                f"Le code « {code_lettrage} » existe sur plusieurs comptes : précisez le compte."
            )
        compte_id = lignes[0].compte_id
        for ligne in lignes:
            ligne.code_lettrage = None
        self.db.flush()

        self.journal_activite.enregistrer(
            module="comptabilite",
            type_action=TypeAction.ANNULER,
            utilisateur_id=auteur_id,
            entreprise_id=self.entreprise_id,
            type_objet="Compte",
            objet_id=compte_id,
            description=f"Annulation du lettrage {code_lettrage}.",
            valeurs_avant={"code_lettrage": code_lettrage},
        )

    def lettrage_automatique(
        self,
        compte_id: uuid.UUID,
        *,
        auteur_id: uuid.UUID,
        tiers_id: uuid.UUID | None = None,
    ) -> list[str]:
        """Lettrage automatique PRUDENT : ne rapproche que des PAIRES — une
        ligne au débit et une ligne au crédit de même montant, de journaux
        différents (et du même tiers pour un compte collectif), en prenant
        les plus anciennes d'abord. Les regroupements de plus de deux lignes
        restent manuels. Renvoie les lettres créées."""
        lignes = [
            l
            for l in self.lister_lignes_lettrage(compte_id, tiers_id=tiers_id, lettrees=False)
        ]
        collectif = self._obtenir_compte_ou_lever(compte_id).est_collectif
        creees: list[str] = []
        utilisees: set[uuid.UUID] = set()
        debits = [l for l in lignes if l.debit > 0]
        credits = [l for l in lignes if l.credit > 0]
        for d in debits:
            for c in credits:
                if c.id in utilisees or d.id in utilisees:
                    continue
                if d.debit != c.credit or d.code_journal == c.code_journal:
                    continue
                if collectif and d.tiers_id != c.tiers_id:
                    continue
                creees.append(self.lettrer(auteur_id=auteur_id, ligne_ecriture_ids=[d.id, c.id]))
                utilisees.update((d.id, c.id))
                break
        return creees

    # --- Journaux de caisse / banque : récapitulatif d'un mois ----------------

    def resume_journal_tresorerie(
        self, journal_id: uuid.UUID, *, date_debut: date, date_fin: date
    ) -> dict:
        """Solde initial, total des débits, total des crédits et solde final
        d'un journal de caisse ou de banque sur [date_debut, date_fin]
        (écritures validées uniquement).

        Périmètre : les comptes de trésorerie (classe 5) mouvementés par ce
        journal. Solde initial = à-nouveaux de l'exercice sur ces comptes +
        mouvements de ce journal depuis le début de l'exercice jusqu'à la
        veille de la période. Le solde est exprimé en débit − crédit
        (positif = débiteur)."""
        journal = self._obtenir_journal_ou_lever(journal_id)
        if journal.type_journal not in (TypeJournal.BANQUE.value, TypeJournal.CAISSE.value):
            raise ValidationMetier("Le récapitulatif ne concerne que les journaux de caisse et de banque.")
        if date_fin < date_debut:
            raise ValidationMetier("La date de fin précède la date de début.")
        exercice = self.exercices.obtenir_pour_date(date_debut)
        if exercice is None:
            raise ValidationMetier(f"Aucun exercice ne couvre la date {date_debut.isoformat()}.")

        valide = StatutEcriture.VALIDEE.value
        comptes_tresorerie = (
            select(LigneEcriture.compte_id)
            .join(Ecriture, Ecriture.id == LigneEcriture.ecriture_id)
            .join(Compte, Compte.id == LigneEcriture.compte_id)
            .where(
                Ecriture.entreprise_id == self.entreprise_id,
                Ecriture.journal_id == journal_id,
                Ecriture.statut == valide,
                Compte.classe == 5,
            )
        )

        def _totaux(*conditions):
            requete = (
                select(
                    func.coalesce(func.sum(LigneEcriture.debit), 0),
                    func.coalesce(func.sum(LigneEcriture.credit), 0),
                )
                .join(Ecriture, Ecriture.id == LigneEcriture.ecriture_id)
                .where(
                    Ecriture.entreprise_id == self.entreprise_id,
                    Ecriture.statut == valide,
                    LigneEcriture.compte_id.in_(comptes_tresorerie),
                    *conditions,
                )
            )
            d, c = self.db.execute(requete).one()
            return Decimal(d), Decimal(c)

        # À-nouveaux de l'exercice (journaux de type a_nouveaux).
        ran_ids = select(Journal.id).where(
            Journal.entreprise_id == self.entreprise_id,
            Journal.type_journal == TypeJournal.A_NOUVEAUX.value,
        )
        ran_d, ran_c = _totaux(Ecriture.exercice_id == exercice.id, Ecriture.journal_id.in_(ran_ids))
        av_d, av_c = _totaux(
            Ecriture.exercice_id == exercice.id,
            Ecriture.journal_id == journal_id,
            Ecriture.date_ecriture < date_debut,
        )
        solde_initial = (ran_d - ran_c) + (av_d - av_c)

        lignes = self.db.execute(
            select(
                Ecriture.date_ecriture,
                Ecriture.numero,
                Ecriture.libelle,
                Compte.numero,
                LigneEcriture.debit,
                LigneEcriture.credit,
                Ecriture.id,
            )
            .join(Ecriture, Ecriture.id == LigneEcriture.ecriture_id)
            .join(Compte, Compte.id == LigneEcriture.compte_id)
            .where(
                Ecriture.entreprise_id == self.entreprise_id,
                Ecriture.statut == valide,
                Ecriture.journal_id == journal_id,
                Ecriture.date_ecriture >= date_debut,
                Ecriture.date_ecriture <= date_fin,
                LigneEcriture.compte_id.in_(comptes_tresorerie),
            )
            .order_by(Ecriture.date_ecriture, Ecriture.numero, Compte.numero)
        ).all()

        cumul = solde_initial
        mouvements = []
        total_debit = Decimal("0")
        total_credit = Decimal("0")
        for date_e, numero, libelle, compte_num, debit, credit, ecriture_id in lignes:
            debit, credit = Decimal(debit), Decimal(credit)
            total_debit += debit
            total_credit += credit
            cumul += debit - credit
            mouvements.append(
                {
                    "ecriture_id": ecriture_id,
                    "date_ecriture": date_e,
                    "numero": numero,
                    "libelle": libelle,
                    "compte_numero": compte_num,
                    "debit": debit,
                    "credit": credit,
                    "solde_cumule": cumul,
                }
            )
        return {
            "journal_id": journal_id,
            "date_debut": date_debut,
            "date_fin": date_fin,
            "solde_initial": solde_initial,
            "total_debit": total_debit,
            "total_credit": total_credit,
            "solde_final": solde_initial + total_debit - total_credit,
            "mouvements": mouvements,
        }

    # --- Aides internes -------------------------------------------------------

    def _obtenir_compte_ou_lever(self, compte_id: uuid.UUID) -> Compte:
        compte = self.comptes.obtenir(compte_id)
        if compte is None:
            raise RessourceIntrouvable("Compte introuvable.")
        return compte

    def _obtenir_extension_ou_lever(self, compte_id: uuid.UUID) -> Compte:
        compte = self._obtenir_compte_ou_lever(compte_id)
        if compte.entreprise_id is None:
            raise AccesRefuse(
                "Ce compte fait partie du référentiel global ; il ne peut pas être "
                "modifié depuis une entreprise."
            )
        return compte

    def _obtenir_journal_ou_lever(self, journal_id: uuid.UUID) -> Journal:
        journal = self.journaux.obtenir(journal_id)
        if journal is None:
            raise RessourceIntrouvable("Journal introuvable.")
        return journal

    def _obtenir_ecriture_ou_lever(self, ecriture_id: uuid.UUID) -> Ecriture:
        ecriture = self.ecritures.obtenir(ecriture_id)
        if ecriture is None:
            raise RessourceIntrouvable("Écriture introuvable.")
        return ecriture

    def _obtenir_exercice_ou_lever(self, exercice_id: uuid.UUID) -> Exercice:
        exercice = self.exercices.obtenir(exercice_id)
        if exercice is None:
            raise RessourceIntrouvable("Exercice introuvable.")
        return exercice

    def _verifier_brouillon(self, ecriture: Ecriture) -> None:
        if ecriture.statut != StatutEcriture.BROUILLON.value:
            raise ValidationMetier(
                "Cette écriture est validée : elle ne peut plus être modifiée ni "
                "supprimée. Utilisez l'extourne pour la corriger."
            )

    def _verifier_exercice_ouvert(self, exercice: Exercice) -> None:
        """Un exercice clôturé est en lecture seule, sans exception : création,
        modification, suppression et validation d'écritures sont refusées.
        (L'ancien paramètre `Entreprise.blocage_ecritures_cloture` n'est plus
        consulté.)"""
        if exercice.statut == StatutExercice.OUVERT.value:
            return
        raise ValidationMetier(
            f"L'exercice {exercice.date_debut:%d/%m/%Y} → {exercice.date_fin:%d/%m/%Y} est clôturé : "
            "il est en lecture seule (création, modification, suppression et validation "
            "d'écritures refusées). Rouvre l'exercice pour y intervenir."
        )

    def _verifier_ran_non_modifiable(self, journal: Journal) -> None:
        """Le journal de report à nouveau n'est alimenté que par la
        génération (ou régénération tracée) des à-nouveaux : aucune
        création, modification, suppression ni extourne manuelle."""
        if journal.type_journal == TypeJournal.A_NOUVEAUX.value and not self._ran_interne:
            raise ValidationMetier(
                "Le journal de report à nouveau n'est pas modifiable : ses écritures sont "
                "générées automatiquement. Utilise la régénération des à-nouveaux (tracée)."
            )

    def _verifier_mois_ouvert(self, journal: Journal, date_ecriture: date, exercice_id: uuid.UUID) -> None:
        """Mois de travail : si l'exercice a des périodes, la date doit tomber
        dans une période OUVERTE. Sans période définie, aucune contrainte
        (exercices existants). Le journal RAN est hors mois de travail."""
        if journal.type_journal == TypeJournal.A_NOUVEAUX.value:
            return
        periodes = self.periodes.lister_pour_exercice(exercice_id)
        if not periodes:
            return
        couvrante = next(
            (p for p in periodes if p.date_debut <= date_ecriture <= p.date_fin), None
        )
        if couvrante is None:
            raise ValidationMetier(
                f"Aucun mois de travail ne couvre le {date_ecriture.isoformat()} : "
                "crée le mois correspondant avant de saisir."
            )
        if couvrante.statut == StatutPeriode.CLOTUREE.value:
            raise ValidationMetier(
                f"Le mois {couvrante.libelle or couvrante.date_debut.isoformat()} est clôturé : "
                "aucune saisie n'est possible."
            )

    def _verifier_date_dans_exercice(self, date_ecriture: date, exercice: Exercice) -> None:
        if date_ecriture < exercice.date_debut or date_ecriture > exercice.date_fin:
            raise ValidationMetier("La date de l'écriture doit être comprise dans l'exercice.")

    def _verifier_equilibre(self, lignes: list) -> None:
        if len(lignes) < 2:
            raise ValidationMetier("Une écriture doit comporter au moins deux lignes.")
        total_debit = sum((ligne.debit for ligne in lignes), Decimal("0"))
        total_credit = sum((ligne.credit for ligne in lignes), Decimal("0"))
        if total_debit != total_credit:
            raise ValidationMetier(
                "L'écriture n'est pas équilibrée : total débit "
                f"{total_debit} ≠ total crédit {total_credit}."
            )

    def _valider_lignes(self, lignes: list[LigneSaisie]) -> None:
        self._verifier_equilibre(lignes)
        for ligne in lignes:
            if (ligne.debit > 0) == (ligne.credit > 0):
                raise ValidationMetier(
                    "Chaque ligne doit être soit débitrice, soit créditrice (jamais "
                    "les deux, jamais ni l'une ni l'autre)."
                )
            compte = self._obtenir_compte_ou_lever(ligne.compte_id)
            self._verifier_compte_utilisable(compte)
            if ligne.tiers_id is not None:
                if not compte.lettrable:
                    raise ValidationMetier(
                        f"Le compte {compte.numero} n'est pas lettrable ; il ne peut "
                        "pas porter de tiers."
                    )
                if self.tiers.obtenir(ligne.tiers_id) is None:
                    raise RessourceIntrouvable("Tiers introuvable.")

    def _remplacer_lignes(
        self, ecriture_id: uuid.UUID, lignes: list[LigneSaisie], *, date_ecriture: date
    ) -> None:
        for ligne in lignes:
            self.lignes_ecriture.ajouter(
                LigneEcriture(
                    ecriture_id=ecriture_id,
                    compte_id=ligne.compte_id,
                    tiers_id=ligne.tiers_id,
                    libelle=ligne.libelle,
                    debit=ligne.debit,
                    credit=ligne.credit,
                    date_echeance=self._calculer_date_echeance(ligne, date_ecriture),
                )
            )

    def _calculer_date_echeance(self, ligne: LigneSaisie, date_ecriture: date) -> date | None:
        """Échéancier clients/fournisseurs (voir la note de tête de fichier
        de models.py) : une échéance explicite est toujours respectée telle
        quelle ; à défaut, dérivée de `Tiers.delai_paiement_jours` quand le
        tiers et ce délai sont connus, sinon NULL (pas d'échéance connue)."""
        if ligne.date_echeance is not None:
            return ligne.date_echeance
        if ligne.tiers_id is None:
            return None
        tiers = self.tiers.obtenir(ligne.tiers_id)
        if tiers is None or tiers.delai_paiement_jours is None:
            return None
        return date_ecriture + timedelta(days=tiers.delai_paiement_jours)
    #Nouvelle modification