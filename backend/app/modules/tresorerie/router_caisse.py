"""Routes de l'inventaire de caisse (V7).

À brancher une seule fois dans `tresorerie/router.py`, à la fin du fichier :

    from app.modules.tresorerie.router_caisse import router as router_caisse
    router.include_router(router_caisse)

Mêmes permissions que les comptes bancaires (pas de permission à semer).
"""

import uuid
from datetime import date

from fastapi import APIRouter, Depends, status
from sqlalchemy.orm import Session

from app.api.deps import ContexteEntreprise, exiger_permission
from app.core.database import get_db
from app.modules.tresorerie.inventaire_caisse import (
    InventaireCaisseCreation,
    InventaireCaisseLecture,
    InventaireCaisseMiseAJour,
    ServiceInventaireCaisse,
    SoldeTheoriqueLecture,
)

router = APIRouter(tags=["Trésorerie"])


@router.get("/entreprises/{entreprise_id}/inventaires-caisse/solde-theorique", response_model=SoldeTheoriqueLecture)
def solde_theorique_caisse(
    entreprise_id: uuid.UUID,
    compte_comptable_id: uuid.UUID,
    date_inventaire: date,
    contexte: ContexteEntreprise = Depends(exiger_permission("compte_bancaire.consulter")),
    db: Session = Depends(get_db),
) -> SoldeTheoriqueLecture:
    """Solde comptable de la caisse à la date : pour afficher l'écart en direct."""
    service = ServiceInventaireCaisse(db, contexte.entreprise_id)
    exercice_id, solde = service.solde_theorique(compte_comptable_id, date_inventaire)
    return SoldeTheoriqueLecture(
        compte_comptable_id=compte_comptable_id,
        date_inventaire=date_inventaire,
        exercice_id=exercice_id,
        solde_theorique=solde,
    )


@router.get("/entreprises/{entreprise_id}/inventaires-caisse", response_model=list[InventaireCaisseLecture])
def lister_inventaires_caisse(
    entreprise_id: uuid.UUID,
    compte_comptable_id: uuid.UUID | None = None,
    contexte: ContexteEntreprise = Depends(exiger_permission("compte_bancaire.consulter")),
    db: Session = Depends(get_db),
) -> list[InventaireCaisseLecture]:
    service = ServiceInventaireCaisse(db, contexte.entreprise_id)
    return [InventaireCaisseLecture.model_validate(i) for i in service.lister(compte_comptable_id)]


@router.post(
    "/entreprises/{entreprise_id}/inventaires-caisse",
    response_model=InventaireCaisseLecture,
    status_code=status.HTTP_201_CREATED,
)
def creer_inventaire_caisse(
    entreprise_id: uuid.UUID,
    donnees: InventaireCaisseCreation,
    contexte: ContexteEntreprise = Depends(exiger_permission("compte_bancaire.creer")),
    db: Session = Depends(get_db),
) -> InventaireCaisseLecture:
    service = ServiceInventaireCaisse(db, contexte.entreprise_id)
    inventaire = service.creer(donnees, auteur_id=contexte.utilisateur_id)
    db.commit()
    return InventaireCaisseLecture.model_validate(inventaire)


@router.get("/entreprises/{entreprise_id}/inventaires-caisse/{inventaire_id}", response_model=InventaireCaisseLecture)
def lire_inventaire_caisse(
    entreprise_id: uuid.UUID,
    inventaire_id: uuid.UUID,
    contexte: ContexteEntreprise = Depends(exiger_permission("compte_bancaire.consulter")),
    db: Session = Depends(get_db),
) -> InventaireCaisseLecture:
    service = ServiceInventaireCaisse(db, contexte.entreprise_id)
    return InventaireCaisseLecture.model_validate(service.obtenir(inventaire_id))


@router.patch("/entreprises/{entreprise_id}/inventaires-caisse/{inventaire_id}", response_model=InventaireCaisseLecture)
def modifier_inventaire_caisse(
    entreprise_id: uuid.UUID,
    inventaire_id: uuid.UUID,
    donnees: InventaireCaisseMiseAJour,
    contexte: ContexteEntreprise = Depends(exiger_permission("compte_bancaire.creer")),
    db: Session = Depends(get_db),
) -> InventaireCaisseLecture:
    """V7 : corrige un inventaire existant (un seul inventaire par caisse et par mois)."""
    service = ServiceInventaireCaisse(db, contexte.entreprise_id)
    inventaire = service.modifier(inventaire_id, donnees, auteur_id=contexte.utilisateur_id)
    db.commit()
    return InventaireCaisseLecture.model_validate(inventaire)