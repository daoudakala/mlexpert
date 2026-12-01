"""Export Excel des immobilisations : une feuille « Immobilisations »
(fiches) et une feuille « Amortissements » (plan par exercice)."""

import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.modules.comptabilite.models import Compte
from app.modules.exercices.models import Exercice
from app.modules.immobilisations.models import Immobilisation, LigneAmortissement
from app.shared.export_excel import classeur_vers_bytes, ecrire_feuille, nouveau_classeur

STATUTS = {"en_service": "En service", "cedee": "Cédée", "reformee": "Réformée"}
METHODES = {"lineaire": "Linéaire", "degressif": "Dégressif"}


def exporter_immobilisations(
    db: Session, entreprise_id: uuid.UUID, *, statut: str | None = None
) -> bytes:
    requete = select(Immobilisation).where(Immobilisation.entreprise_id == entreprise_id)
    if statut:
        requete = requete.where(Immobilisation.statut == statut)
    immobilisations = list(
        db.scalars(requete.order_by(Immobilisation.date_acquisition, Immobilisation.libelle)).all()
    )

    ids_comptes = {
        c
        for i in immobilisations
        for c in (i.compte_immobilisation_id, i.compte_amortissement_id, i.compte_dotation_id)
    }
    numeros = (
        {cid: num for cid, num in db.execute(select(Compte.id, Compte.numero).where(Compte.id.in_(ids_comptes))).all()}
        if ids_comptes
        else {}
    )

    classeur = nouveau_classeur()
    feuille = classeur.create_sheet("Immobilisations")
    ecrire_feuille(
        feuille,
        colonnes=[
            "N° d'inventaire", "Libellé", "Catégorie", "Date d'acquisition", "Mise en service",
            "Valeur d'origine", "Valeur résiduelle", "Durée (ans)", "Méthode", "Taux dégressif (%)",
            "Compte d'immobilisation", "Compte d'amortissement", "Compte de dotation", "Statut",
            "Date de sortie", "Prix de cession", "VNC à la sortie", "Plus/moins-value",
        ],
        lignes=[
            [
                i.numero_inventaire or "", i.libelle, i.categorie or "", i.date_acquisition,
                i.date_mise_en_service, i.valeur_origine, i.valeur_residuelle,
                i.duree_amortissement_annees, METHODES.get(i.methode_amortissement, i.methode_amortissement),
                i.taux_degressif, numeros.get(i.compte_immobilisation_id, ""),
                numeros.get(i.compte_amortissement_id, ""), numeros.get(i.compte_dotation_id, ""),
                STATUTS.get(i.statut, i.statut), i.date_sortie, i.prix_cession,
                i.valeur_nette_comptable_sortie, i.plus_ou_moins_value,
            ]
            for i in immobilisations
        ],
        titre=f"Immobilisations — {len(immobilisations)} fiche(s)",
    )
    feuille.column_dimensions["B"].width = 40

    par_id = {i.id: i for i in immobilisations}
    plan = []
    if par_id:
        plan = db.execute(
            select(LigneAmortissement, Exercice.date_debut, Exercice.date_fin)
            .join(Exercice, Exercice.id == LigneAmortissement.exercice_id)
            .where(
                LigneAmortissement.entreprise_id == entreprise_id,
                LigneAmortissement.immobilisation_id.in_(par_id),
            )
            .order_by(Exercice.date_debut)
        ).all()
    plan = sorted(plan, key=lambda r: (par_id[r[0].immobilisation_id].libelle, r[1]))
    feuille2 = classeur.create_sheet("Amortissements")
    ecrire_feuille(
        feuille2,
        colonnes=[
            "N° d'inventaire", "Immobilisation", "Exercice du", "au", "Base amortissable",
            "Taux (%)", "Dotation", "Cumul des amortissements", "VNC", "Statut",
        ],
        lignes=[
            [
                par_id[l.immobilisation_id].numero_inventaire or "", par_id[l.immobilisation_id].libelle,
                debut, fin, l.base_amortissable, l.taux_applique, l.dotation,
                l.cumul_amortissements, l.valeur_nette_comptable,
                "Comptabilisé" if l.statut == "comptabilise" else "Prévu",
            ]
            for l, debut, fin in plan
        ],
        titre="Plan d'amortissement par exercice",
    )
    feuille2.column_dimensions["B"].width = 40
    return classeur_vers_bytes(classeur)