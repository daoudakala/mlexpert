"""Moteur de calcul de la paie (Côte d'Ivoire) — fonctions pures, sans base
de données, donc testables seules.

Principe retenu d'après la maquette : le comptable saisit le NET À PAYER
voulu ; le moteur retrouve le salaire de base qui le produit (calcul à
l'envers), puis détaille le bulletin :

- brut imposable = salaire de base + prime + gratification
  (+ part de l'indemnité de transport qui dépasse le plafond d'exonération) ;
- CNPS retraite salarié = taux × min(brut imposable, plafond retraite) ;
- ITS brut = barème progressif appliqué au brut imposable ; moins la
  réduction pour charges de famille (selon le nombre de parts) → ITS net ;
- net à payer = salaire de base + transport + prime + gratification
  − CNPS − ITS net ;
- charges employeur : retraite (plafonnée), prestations familiales,
  maternité et accident du travail (plafonnées à un autre plafond), part
  patronale IS, taxe d'apprentissage et formation continue (sur le brut
  imposable).

Tous les taux, plafonds, tranches et réductions sont des PARAMÈTRES
(`ParametresCalcul`) : les valeurs par défaut ne sont qu'un point de départ
à confirmer avec le comptable. Chaque montant de ligne est arrondi au franc.
"""

from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal

D = Decimal
UN_FRANC = D("1")

CHAMPS_SCALAIRES = (
    "cnps_retraite_salarie",
    "plafond_retraite",
    "cnps_retraite_employeur",
    "prestations_familiales",
    "maternite",
    "accident_travail",
    "plafond_pf_maternite_at",
    "plafond_exoneration_transport",
    "part_patronale_is",
    "taxe_apprentissage",
    "taxe_formation_continue",
)


def arrondi(valeur: Decimal) -> Decimal:
    return valeur.quantize(UN_FRANC, rounding=ROUND_HALF_UP)


def _bareme_defaut() -> list[dict]:
    # Tranches MENSUELLES (à confirmer) : jusqu_a=None = « au-delà ».
    return [
        {"jusqu_a": "75000", "taux": "0"},
        {"jusqu_a": "240000", "taux": "16"},
        {"jusqu_a": "800000", "taux": "21"},
        {"jusqu_a": "2400000", "taux": "24"},
        {"jusqu_a": "8000000", "taux": "28"},
        {"jusqu_a": None, "taux": "32"},
    ]


def _reductions_defaut() -> dict[str, str]:
    # Réduction d'ITS pour charges de famille, par nombre de parts (à confirmer).
    return {
        "1": "0",
        "1.5": "5500",
        "2": "11000",
        "2.5": "16500",
        "3": "22000",
        "3.5": "27500",
        "4": "33000",
        "4.5": "38500",
        "5": "44000",
    }


@dataclass
class ParametresCalcul:
    cnps_retraite_salarie: Decimal = D("6.3")
    plafond_retraite: Decimal = D("3375000")
    cnps_retraite_employeur: Decimal = D("7.7")
    prestations_familiales: Decimal = D("5")
    maternite: Decimal = D("0.75")
    accident_travail: Decimal = D("2")
    plafond_pf_maternite_at: Decimal = D("75000")
    plafond_exoneration_transport: Decimal = D("30000")
    part_patronale_is: Decimal = D("1.2")
    taxe_apprentissage: Decimal = D("0.4")
    taxe_formation_continue: Decimal = D("1.2")
    bareme_its: list[dict] = field(default_factory=_bareme_defaut)
    reduction_parts: dict[str, str] = field(default_factory=_reductions_defaut)

    def en_dict(self) -> dict:
        resultat: dict = {c: str(getattr(self, c)) for c in CHAMPS_SCALAIRES}
        resultat["bareme_its"] = [dict(t) for t in self.bareme_its]
        resultat["reduction_parts"] = dict(self.reduction_parts)
        return resultat


def depuis_dict(donnees: dict) -> ParametresCalcul:
    base = ParametresCalcul()
    for c in CHAMPS_SCALAIRES:
        if c in donnees and donnees[c] is not None:
            setattr(base, c, D(str(donnees[c])))
    if donnees.get("bareme_its"):
        base.bareme_its = [
            {"jusqu_a": None if t.get("jusqu_a") is None else str(t["jusqu_a"]), "taux": str(t["taux"])}
            for t in donnees["bareme_its"]
        ]
    if donnees.get("reduction_parts"):
        base.reduction_parts = {_cle_parts(k): str(v) for k, v in donnees["reduction_parts"].items()}
    return base


def _cle_parts(parts) -> str:
    """1.0 → « 1 », 2.50 → « 2.5 » : clé stable du dictionnaire des réductions."""
    return format(D(str(parts)).normalize(), "f")


def _fmt_taux(taux: Decimal) -> str:
    return f"{format(taux.normalize(), 'f')} %"


def impot_brut(base: Decimal, bareme: list[dict]) -> Decimal:
    """ITS brut : barème progressif par tranches (chaque taux ne s'applique
    qu'à la part du revenu comprise dans sa tranche)."""
    bas = D(0)
    total = D(0)
    for tranche in bareme:
        if base <= bas:
            break
        haut = None if tranche["jusqu_a"] is None else D(tranche["jusqu_a"])
        sommet = base if haut is None else min(base, haut)
        total += (sommet - bas) * D(tranche["taux"]) / 100
        if haut is None:
            break
        bas = haut
    return total


def _brut_imposable(p, salaire_base, transport, prime, gratification) -> tuple[Decimal, Decimal, Decimal]:
    exonere = min(transport, p.plafond_exoneration_transport)
    imposable = transport - exonere
    return salaire_base + prime + gratification + imposable, exonere, imposable


def _net(p: ParametresCalcul, salaire_base, transport, prime, gratification, parts) -> dict:
    brut_imp, exonere, transport_imposable = _brut_imposable(p, salaire_base, transport, prime, gratification)
    base_cnps = min(brut_imp, p.plafond_retraite)
    cnps = arrondi(base_cnps * p.cnps_retraite_salarie / 100)
    its_brut = arrondi(impot_brut(brut_imp, p.bareme_its))
    cle = _cle_parts(parts)
    if cle not in p.reduction_parts:
        raise ValueError(f"Le nombre de parts {cle} n'est pas configuré dans les paramètres.")
    reduction = min(its_brut, D(p.reduction_parts[cle]))
    its_net = its_brut - reduction
    gains = salaire_base + transport + prime + gratification
    retenues = cnps + its_net
    return {
        "brut_imposable": brut_imp,
        "transport_exonere": exonere,
        "transport_imposable": transport_imposable,
        "base_cnps": base_cnps,
        "cnps": cnps,
        "its_brut": its_brut,
        "reduction": reduction,
        "its_net": its_net,
        "gains": gains,
        "retenues": retenues,
        "net": gains - retenues,
    }


def trouver_salaire_base(p: ParametresCalcul, net_cible: Decimal, transport: Decimal, parts) -> Decimal:
    """Plus petit salaire de base entier dont le net (hors prime et
    gratification) atteint `net_cible`. Le net croît toujours avec le
    salaire (taux marginaux < 100 %), d'où la recherche par dichotomie."""
    if net_cible < transport:
        raise ValueError("Le net à payer ne peut pas être inférieur à l'indemnité de transport.")
    bas, haut = 0, int(net_cible * 3) + 1
    while bas < haut:
        milieu = (bas + haut) // 2
        if _net(p, D(milieu), transport, D(0), D(0), parts)["net"] >= net_cible:
            haut = milieu
        else:
            bas = milieu + 1
    return D(bas)


def calculer(
    p: ParametresCalcul,
    *,
    net_a_payer: Decimal,
    indemnite_transport: Decimal = D(0),
    prime: Decimal = D(0),
    gratification: Decimal = D(0),
    parts: Decimal = D(1),
) -> dict:
    """Calcule le bulletin détaillé. Le net saisi détermine le salaire de
    base ; la prime et la gratification s'y ajoutent (imposables) et font
    donc monter le net final au-dessus de la cible."""
    net_a_payer, indemnite_transport = D(net_a_payer), D(indemnite_transport)
    prime, gratification = D(prime), D(gratification)
    salaire_base = trouver_salaire_base(p, net_a_payer, indemnite_transport, parts)
    r = _net(p, salaire_base, indemnite_transport, prime, gratification, parts)
    bi = r["brut_imposable"]

    def ligne(designation, *, base=None, taux=None, gain=None, retenue=None, charge=None, type_ligne="ligne"):
        return {
            "designation": designation,
            "base": None if base is None else arrondi(base),
            "taux_affiche": taux,
            "gain": None if gain is None else arrondi(gain),
            "retenue": None if retenue is None else arrondi(retenue),
            "charge_employeur": None if charge is None else arrondi(charge),
            "type_ligne": type_ligne,
        }

    lignes = [ligne("Salaire de base", gain=salaire_base)]
    if prime > 0:
        lignes.append(ligne("Prime", gain=prime))
    if gratification > 0:
        lignes.append(ligne("Gratification", gain=gratification))
    if indemnite_transport > 0:
        libelle = "Indemnité de transport (non imposable)"
        if r["transport_imposable"] > 0:
            libelle = f"Indemnité de transport (imposable au-delà de {arrondi(p.plafond_exoneration_transport)})"
        lignes.append(ligne(libelle, gain=indemnite_transport))

    lignes.append(
        ligne("CNPS retraite", base=r["base_cnps"], taux=_fmt_taux(p.cnps_retraite_salarie),
              retenue=r["cnps"], charge=r["base_cnps"] * p.cnps_retraite_employeur / 100)
    )
    lignes.append(ligne("Impôt brut selon le barème", base=bi, taux="barème", retenue=r["its_brut"]))
    if r["reduction"] > 0:
        lignes.append(
            ligne(f"Réduction d'impôt pour charges de famille ({_cle_parts(parts)} parts)",
                  retenue=-r["reduction"])
        )
    lignes.append(ligne("Impôt net à payer (ITS)", retenue=r["its_net"], type_ligne="sous_total"))

    base_pf = min(bi, p.plafond_pf_maternite_at)
    charges = [
        ("Prestations familiales", base_pf, p.prestations_familiales),
        ("Maternité", base_pf, p.maternite),
        ("Accident du travail", base_pf, p.accident_travail),
        ("Part patronale I.S. locaux", bi, p.part_patronale_is),
        ("Taxe d'apprentissage", bi, p.taxe_apprentissage),
        ("Taxe de formation professionnelle continue", bi, p.taxe_formation_continue),
    ]
    for designation, base, taux in charges:
        lignes.append(ligne(designation, base=base, taux=_fmt_taux(taux), charge=base * taux / 100))

    charges_total = arrondi(r["base_cnps"] * p.cnps_retraite_employeur / 100) + sum(
        (arrondi(b * t / 100) for _, b, t in charges), D(0)
    )
    return {
        "salaire_base": arrondi(salaire_base),
        "brut_imposable": arrondi(bi),
        "net_a_payer": arrondi(r["net"]),
        "net_cible": arrondi(net_a_payer),
        "total_gains": arrondi(r["gains"]),
        "total_retenues": arrondi(r["retenues"]),
        "total_charges_employeur": charges_total,
        "cout_total_employeur": arrondi(r["gains"]) + charges_total,
        "cnps_salarie": arrondi(r["cnps"]),
        "its_net": arrondi(r["its_net"]),
        "lignes": lignes,
    }