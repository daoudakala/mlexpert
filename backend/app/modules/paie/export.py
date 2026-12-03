"""Export Excel du récapitulatif annuel des salaires : une feuille « Récapitulatif »
(un employé par ligne) et une feuille « Détail mensuel » (un bulletin par ligne)."""

from app.shared.export_excel import classeur_vers_bytes, ecrire_feuille, nouveau_classeur


def exporter_recapitulatif(recap: dict, *, titre_exercice: str) -> bytes:
    classeur = nouveau_classeur()
    feuille = classeur.create_sheet("Récapitulatif")
    totaux = recap["totaux"]
    ecrire_feuille(
        feuille,
        colonnes=[
            "Matricule", "Employé", "Fonction", "Bulletins", "Gains (brut)", "Brut imposable",
            "CNPS salarié", "Impôt net (ITS)", "Total retenues", "Net payé", "Charges employeur",
            "Coût total employeur",
        ],
        lignes=[
            [
                l["matricule"], l["nom"], l["poste"] or "", l["nb_bulletins"], l["salaire_brut"],
                l["brut_imposable"], l["cnps_salarie"], l["its_net"], l["total_retenues"],
                l["net_a_payer"], l["charges_employeur"], l["cout_total_employeur"],
            ]
            for l in recap["lignes"]
        ]
        + [
            [
                "", "TOTAL", "", totaux["nb_bulletins"], totaux["salaire_brut"], totaux["brut_imposable"],
                totaux["cnps_salarie"], totaux["its_net"], totaux["total_retenues"], totaux["net_a_payer"],
                totaux["charges_employeur"], totaux["cout_total_employeur"],
            ]
        ],
        titre=f"État récapitulatif des salaires — {titre_exercice}",
    )
    feuille.column_dimensions["B"].width = 32

    detail = classeur.create_sheet("Détail mensuel")
    ecrire_feuille(
        detail,
        colonnes=[
            "Matricule", "Employé", "Période du", "au", "Gains (brut)", "Brut imposable", "CNPS salarié",
            "Impôt net (ITS)", "Total retenues", "Net payé", "Charges employeur",
        ],
        lignes=[
            [
                d["matricule"], d["nom"], d["periode_debut"], d["periode_fin"], d["salaire_brut"],
                d["brut_imposable"], d["cnps_salarie"], d["its_net"], d["total_retenues"],
                d["net_a_payer"], d["charges_employeur"],
            ]
            for d in recap["detail"]
        ],
        titre="Détail par bulletin",
    )
    detail.column_dimensions["B"].width = 32
    return classeur_vers_bytes(classeur)