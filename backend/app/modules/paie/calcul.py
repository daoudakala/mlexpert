"""Moteur de calcul de la paie (Côte d'Ivoire) — fonctions pures, sans base
de données, donc testables seules.

V7 : deux modes de saisie.
- « net » : le comptable saisit le NET CONVENU, HORS PRIMES ; le moteur retrouve
  le salaire de base S qui le produit (calcul à l'envers, transport compris,
  primes à zéro). Les primes s'ajoutent ensuite à S et font monter le net à
  payer (« hausse due aux primes »).
- « brut » : le comptable saisit le salaire de base ; le net en découle.
Le bulletin est ensuite détaillé :

- primes : jusqu'à 7 primes facultatives, chacune en F CFA ou en % du
  salaire de base (S × taux, arrondi au franc), imposable ou non ;
- indemnité de transport : la part jusqu'au plafond (0 à 30 000 F) est
  exonérée d'impôt et de cotisations, l'excédent est un salaire imposable ;
- brut imposable B = S + excédent de transport + primes imposables ;
- CNPS retraite salarié = taux × min(B, plafond retraite) ;
- ITS brut = barème sur B ; moins la réduction pour charges de famille
  (selon les parts), jamais sous 0 → ITS net ;
- net total = B − CNPS − ITS net + transport exonéré + primes non imposables
  (c'est CE net qui est comparé au net souhaité) ;
- charges employeur : retraite (plafonnée), prestations familiales,
  maternité, accident du travail (plafonnées à 75 000 F), part patronale
  IS, taxe d'apprentissage, formation continue (sur B), chacune arrondie ;
- coût total employeur = B + transport exonéré + primes non imposables
  + charges employeur.

Recherche de S (mode net) : plus petit entier dont le net (sans primes) atteint la cible, puis
comparaison avec S − 1 pour garder le plus proche ; l'écart éventuel est
renvoyé (`ecart`, signé : net obtenu − net souhaité).

Tous les taux, plafonds, tranches et réductions sont des PARAMÈTRES
(`ParametresCalcul`), lus en base, jamais en dur. Chaque montant est
arrondi au franc, demi supérieur.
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


# --- Paramètres verrouillés (V6) ----------------------------------------------
# Seuls deux paramètres se modifient, dans une plage bornée ; tout le reste
# (taux, plafonds, barème, réductions) est celui de la réglementation et ne
# peut pas être changé depuis l'application « pour le moment ».

PARAMETRES_MODIFIABLES: dict[str, tuple[Decimal, Decimal]] = {
    "accident_travail": (D("2"), D("5")),  # taux employeur, en %
    "plafond_exoneration_transport": (D("0"), D("30000")),  # F CFA
}

LIBELLES_PARAMETRES = {
    "accident_travail": "Accident du travail",
    "plafond_exoneration_transport": "Plafond d'exonération de l'indemnité de transport",
}


def parametres_verrouilles(donnees: dict | None = None) -> ParametresCalcul:
    """Les paramètres applicables : valeurs de la réglementation, sauf les deux
    paramètres modifiables, repris de `donnees` s'ils y figurent. Toute autre
    valeur de `donnees` est ignorée (même si elle a été enregistrée avant le
    verrouillage). Lève `ValueError` si une valeur modifiable sort de sa plage."""
    p = ParametresCalcul()
    for champ, (mini, maxi) in PARAMETRES_MODIFIABLES.items():
        if donnees and donnees.get(champ) is not None:
            valeur = D(str(donnees[champ]))
            if not mini <= valeur <= maxi:
                raise ValueError(
                    f"{LIBELLES_PARAMETRES[champ]} : la valeur doit être comprise entre "
                    f"{format(mini.normalize(), 'f')} et {format(maxi.normalize(), 'f')}."
                )
            setattr(p, champ, valeur)
    return p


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


# --- Primes facultatives (V6) -------------------------------------------------

PRIMES_TYPES: dict[str, str] = {
    "prime": "Prime et gratification",
    "gratification": "Gratification",  # ancien code, conservé pour les bulletins déjà établis
    "anciennete": "Prime d'ancienneté",
    "salissure": "Prime de salissure",
    "tenue": "Prime de tenue",
    "heures_sup": "Heures supplémentaires",
    "autres": "Autres primes",
}


# Prime d'ancienneté « % selon ancienneté » (valeurs de départ du prototype, à
# confirmer) : rien sous ANCIENNETE_MINI années complètes ; ensuite
# ANCIENNETE_TAUX_DEPART % à ANCIENNETE_MINI ans, + ANCIENNETE_PAS % par année
# en plus, jusqu'à ANCIENNETE_MAXI années.
ANCIENNETE_MINI = 2
ANCIENNETE_TAUX_DEPART = D("2")
ANCIENNETE_PAS = D("1")
ANCIENNETE_MAXI = 25


def taux_anciennete(annees: int) -> Decimal:
    """Taux (en %) de la prime d'ancienneté pour un nombre d'années complètes."""
    n = int(annees)
    if n < ANCIENNETE_MINI:
        return D(0)
    return ANCIENNETE_TAUX_DEPART + ANCIENNETE_PAS * (min(n, ANCIENNETE_MAXI) - ANCIENNETE_MINI)


@dataclass
class PrimeEntree:
    """Une prime saisie : montant en F CFA, ou taux en % du salaire de base."""

    code: str
    valeur: Decimal = D(0)
    en_pourcent: bool = False
    imposable: bool = True
    # Prime d'ancienneté seulement : le taux vient de l'ancienneté, pas de `valeur`.
    selon_anciennete: bool = False

    @property
    def libelle(self) -> str:
        return PRIMES_TYPES.get(self.code, self.code)


def _montant_prime(prime: PrimeEntree, salaire_base: Decimal) -> Decimal:
    if prime.en_pourcent:
        return arrondi(salaire_base * prime.valeur / 100)
    return arrondi(prime.valeur)


def _normaliser_primes(primes, prime: Decimal, gratification: Decimal) -> list[PrimeEntree]:
    """Accepte la liste V6, plus les anciens champs `prime`/`gratification`
    (montants en F, imposables) pour rester compatible avec l'ancien appelant."""
    resultat = [p if isinstance(p, PrimeEntree) else PrimeEntree(**p) for p in (primes or [])]
    for p in resultat:
        if p.valeur < 0:
            raise ValueError(f"La {p.libelle.lower()} ne peut pas être négative.")
        if p.code not in PRIMES_TYPES:
            raise ValueError(f"Type de prime inconnu : {p.code}.")
    if prime > 0:
        resultat.append(PrimeEntree("prime", D(prime)))
    if gratification > 0:
        resultat.append(PrimeEntree("gratification", D(gratification)))
    return resultat


def _evaluer(p: ParametresCalcul, salaire_base: Decimal, transport: Decimal, primes: list[PrimeEntree], parts) -> dict:
    """Tout le calcul pour un salaire de base donné."""
    exonere = min(transport, p.plafond_exoneration_transport)
    excedent = transport - exonere
    montants = [(pr, _montant_prime(pr, salaire_base)) for pr in primes]
    imposables = sum((m for pr, m in montants if pr.imposable), D(0))
    non_imposables = sum((m for pr, m in montants if not pr.imposable), D(0))

    brut_imp = salaire_base + excedent + imposables
    base_cnps = min(brut_imp, p.plafond_retraite)
    cnps = arrondi(base_cnps * p.cnps_retraite_salarie / 100)
    its_brut = arrondi(impot_brut(brut_imp, p.bareme_its))
    cle = _cle_parts(parts)
    if cle not in p.reduction_parts:
        raise ValueError(f"Le nombre de parts {cle} n'est pas configuré dans les paramètres.")
    reduction = min(its_brut, D(p.reduction_parts[cle]))
    its_net = its_brut - reduction
    gains = salaire_base + sum((m for _, m in montants), D(0)) + transport
    retenues = cnps + its_net
    return {
        "brut_imposable": brut_imp,
        "transport_exonere": exonere,
        "transport_imposable": excedent,
        "primes": montants,
        "primes_imposables": imposables,
        "primes_non_imposables": non_imposables,
        "base_cnps": base_cnps,
        "cnps": cnps,
        "its_brut": its_brut,
        "reduction": reduction,
        "its_net": its_net,
        "gains": gains,
        "retenues": retenues,
        "net": gains - retenues,
    }


def trouver_salaire_base(
    p: ParametresCalcul, net_cible: Decimal, transport: Decimal, parts, primes: list[PrimeEntree] | None = None
) -> tuple[Decimal, Decimal]:
    """Renvoie (salaire de base, écart). Le net total croît avec le salaire de
    base (taux marginaux < 100 %), d'où la dichotomie : plus petit entier dont
    le net atteint la cible, comparé à son prédécesseur pour garder le plus
    proche. `écart` = net obtenu − net souhaité (0 si exact)."""
    primes = primes or []
    if _evaluer(p, D(0), transport, primes, parts)["net"] > net_cible:
        raise ValueError(
            "Le net souhaité est inférieur aux éléments non soumis à l'impôt (transport exonéré, "
            "primes non imposables) : même avec un salaire de base nul, le net serait supérieur."
        )
    bas, haut = 0, int(max(D(1000000), net_cible * 3))
    if _evaluer(p, D(haut), transport, primes, parts)["net"] < net_cible:
        raise ValueError("Le net souhaité ne peut pas être atteint avec ces paramètres.")
    while bas < haut:
        milieu = (bas + haut) // 2
        if _evaluer(p, D(milieu), transport, primes, parts)["net"] >= net_cible:
            haut = milieu
        else:
            bas = milieu + 1
    a = _evaluer(p, D(bas), transport, primes, parts)["net"]
    if bas > 0:
        b = _evaluer(p, D(bas - 1), transport, primes, parts)["net"]
        if abs(b - net_cible) < abs(a - net_cible):
            return D(bas - 1), b - net_cible
    return D(bas), a - net_cible


def calculer(
    p: ParametresCalcul,
    *,
    net_a_payer: Decimal,
    indemnite_transport: Decimal = D(0),
    primes: list | None = None,
    prime: Decimal = D(0),
    gratification: Decimal = D(0),
    parts: Decimal = D(1),
    mode: str = "net",
    salaire_base_brut: Decimal = D(0),
    anciennete_annees: int = 0,
) -> dict:
    """Calcule le bulletin détaillé (lignes dans l'ordre du bulletin V6).
    `mode` = « net » (net convenu hors primes → salaire de base) ou « brut »
    (`salaire_base_brut` saisi → net).
    `prime` et `gratification` (montants en F, imposables) sont conservés pour
    l'ancien appelant ; la saisie V6 passe par `primes`."""
    if mode not in ("net", "brut"):
        raise ValueError("Mode de calcul inconnu : « net » ou « brut » attendu.")
    net_a_payer, indemnite_transport = D(net_a_payer), D(indemnite_transport)
    salaire_base_brut = D(salaire_base_brut)
    if net_a_payer < 0 or indemnite_transport < 0 or salaire_base_brut < 0:
        raise ValueError("Aucun montant négatif n'est accepté.")
    liste_primes = _normaliser_primes(primes, D(prime), D(gratification))
    for pr in liste_primes:
        if pr.selon_anciennete:
            if pr.code != "anciennete":
                raise ValueError("« % selon ancienneté » ne s'applique qu'à la prime d'ancienneté.")
            pr.en_pourcent = True
            pr.valeur = taux_anciennete(anciennete_annees)
    if mode == "brut":
        salaire_base, ecart = arrondi(salaire_base_brut), D(0)
        net_convenu = _evaluer(p, salaire_base, indemnite_transport, [], parts)["net"]
    else:
        # Le net convenu s'entend HORS primes : on cherche S sans primes.
        salaire_base, ecart = trouver_salaire_base(p, net_a_payer, indemnite_transport, parts, [])
        net_convenu = net_a_payer + ecart
    r = _evaluer(p, salaire_base, indemnite_transport, liste_primes, parts)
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

    # 1. Salaire de base
    lignes = [ligne("Salaire de base", gain=salaire_base)]
    # 2. Une ligne par prime > 0
    primes_detail = []
    for pr, montant in r["primes"]:
        if montant <= 0:
            continue
        designation = pr.libelle + ("" if pr.imposable else " (non imposable)")
        if pr.en_pourcent:
            lignes.append(ligne(designation, base=salaire_base, taux=_fmt_taux(pr.valeur), gain=montant))
        else:
            lignes.append(ligne(designation, gain=montant))
        primes_detail.append(
            {"code": pr.code, "libelle": pr.libelle, "montant": arrondi(montant),
             "en_pourcent": pr.en_pourcent, "valeur": pr.valeur, "imposable": pr.imposable}
        )
    # 3. Indemnité de transport : non imposable, puis part imposable
    if r["transport_exonere"] > 0:
        lignes.append(ligne("Indemnité de transport non imposable", gain=r["transport_exonere"]))
    if r["transport_imposable"] > 0:
        lignes.append(ligne("Indemnité de transport imposable", gain=r["transport_imposable"]))
    # 4. CNPS retraite
    charge_retraite = arrondi(r["base_cnps"] * p.cnps_retraite_employeur / 100)
    lignes.append(
        ligne("CNPS retraite", base=r["base_cnps"], taux=_fmt_taux(p.cnps_retraite_salarie),
              retenue=r["cnps"], charge=charge_retraite)
    )
    # 5. Impôt brut / 6. Réduction (« − ») / 7. Impôt net (sous-total « = »)
    lignes.append(ligne("Impôt brut selon le barème", base=bi, taux="barème", retenue=r["its_brut"]))
    if r["reduction"] > 0:
        lignes.append(
            ligne(f"− Réduction d'impôt pour charges de famille ({_cle_parts(parts)} parts)",
                  retenue=r["reduction"], type_ligne="reduction")
        )
    lignes.append(ligne("Impôt net à payer (ITS)", retenue=r["its_net"], type_ligne="sous_total"))

    # 8. et 9. Charges employeur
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

    charges_total = charge_retraite + sum((arrondi(b * t / 100) for _, b, t in charges), D(0))
    # 10. Totaux
    total_gains = arrondi(r["gains"])
    total_retenues = arrondi(r["retenues"])
    lignes.append(
        {**ligne("Totaux", gain=total_gains, retenue=total_retenues, charge=charges_total, type_ligne="total")}
    )
    cout_total = bi + r["transport_exonere"] + r["primes_non_imposables"] + charges_total
    return {
        "salaire_base": arrondi(salaire_base),
        "brut_imposable": arrondi(bi),
        "net_a_payer": arrondi(r["net"]),
        "mode": mode,
        # Net convenu (sans primes) réellement obtenu, et hausse due aux primes.
        "net_convenu": arrondi(net_convenu),
        "hausse_primes": arrondi(r["net"] - net_convenu),
        "net_cible": arrondi(net_a_payer if mode == "net" else net_convenu),
        "ecart": arrondi(ecart),
        "total_gains": total_gains,
        "total_retenues": total_retenues,
        "total_charges_employeur": charges_total,
        "cout_total_employeur": arrondi(cout_total),
        "cnps_salarie": arrondi(r["cnps"]),
        "its_brut": arrondi(r["its_brut"]),
        "reduction": arrondi(r["reduction"]),
        "its_net": arrondi(r["its_net"]),
        "transport_exonere": arrondi(r["transport_exonere"]),
        "transport_imposable": arrondi(r["transport_imposable"]),
        "primes": primes_detail,
        "primes_non_imposables": arrondi(r["primes_non_imposables"]),
        "lignes": lignes,
    }