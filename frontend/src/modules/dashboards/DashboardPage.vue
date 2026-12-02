<script setup lang="ts">
/**
 * Page d'accueil (route `accueil`) : tableau de bord affiché dès la
 * connexion pour les personnes qui ont la permission `dashboard.consulter`.
 *
 * Lecture « du résumé vers le détail » :
 *   1. un bandeau qui dit l'essentiel en une phrase (CA, trésorerie, résultat)
 *      + les 4 indicateurs clés ;
 *   2. trois verdicts en clair (trésorerie, cycle d'exploitation, activité) ;
 *   3. d'où vient la trésorerie : FR − BFR = trésorerie ;
 *   4. du chiffre d'affaires au résultat, et ce que l'entreprise possède / comment
 *      c'est financé ;
 *   5. le détail comptable (actif/passif circulant, CAF) repliable.
 *
 * Les rapports détaillés restent dans ReportingPage (menu latéral). Le message
 * de bienvenue simple reste le contenu de repli pour les comptes sans la
 * permission — la route `accueil` ne doit JAMAIS porter elle-même une exigence
 * de permission (boucle de redirection avec le garde de navigation).
 *
 * Aucune donnée nouvelle : tout est calculé à partir de `useTableauBord`.
 */
import { computed, ref } from "vue";

import { useAuth } from "@/core/auth/useAuth";
import { formaterMontant } from "@/core/ui/formatage";
import { useExerciceActif } from "@/core/exercice/useExerciceActif";
import { useTableauBord } from "./api";
import type { IndicateurComparatif } from "./types";

const { utilisateur, contexteActif, aPermission } = useAuth();
const peutVoir = computed(() => aPermission("dashboard.consulter"));
// Sans la permission, aucune requête n'est émise (elles échoueraient en 403).
const entrepriseId = computed(() => (peutVoir.value ? contexteActif.value?.entreprise.id : null));

const { exerciceId: exerciceChoisi } = useExerciceActif();
// Le tableau de bord porte toujours sur l'exercice entier.
const dateDebut = ref<string | null>(null);
const dateFin = ref<string | null>(null);

const { data: tb, isLoading, isError } = useTableauBord(entrepriseId, exerciceChoisi, dateDebut, dateFin);

// --- Accès rapides (bas de page) : un clic = la bonne page, l'exercice actif
// étant déjà celui de toute l'application. -----------------------------------

interface AccesRapide {
  libelle: string;
  description: string;
  to: { name: string; query?: Record<string, string> };
  icone: "balance" | "livre" | "echeance";
}

const accesRapides: AccesRapide[] = [
  {
    libelle: "Balance générale",
    description: "Soldes de tous les comptes",
    to: { name: "dashboards.balance-generale" },
    icone: "balance",
  },
  {
    libelle: "Voir le grand livre",
    description: "Mouvements compte par compte",
    to: { name: "dashboards.grand-livre" },
    icone: "livre",
  },
  {
    libelle: "Balance âgée",
    description: "Créances clients par ancienneté",
    to: { name: "dashboards.reporting", query: { onglet: "balance-agee", type: "client" } },
    icone: "echeance",
  },
];

// --- Formatage ---------------------------------------------------------------

const nf1 = new Intl.NumberFormat("fr-FR", { maximumFractionDigits: 1 });
const nf2 = new Intl.NumberFormat("fr-FR", { maximumFractionDigits: 2 });

function nombre(valeur: string | number | null | undefined): number {
  return Number(valeur ?? 0);
}

function fcfa(valeur: string | number | null | undefined): string {
  return `${formaterMontant(valeur)} F CFA`;
}

/** « 45 millions », « 11,7 millions », « 1,2 milliard » ; en dessous du million : montant exact. */
function enLettres(valeur: number): string {
  const v = Math.abs(valeur);
  if (v >= 1e9) {
    const n = v / 1e9;
    return `${nf1.format(n)} milliard${n >= 2 ? "s" : ""}`;
  }
  if (v >= 1e6) {
    const n = v / 1e6;
    return `${nf1.format(n)} million${n >= 2 ? "s" : ""}`;
  }
  return fcfa(v);
}

/** « 2026-11-08 » -> « 08/11/2026 » (même format que le sélecteur d'exercice). */
function dateFr(iso: string | null | undefined): string {
  const m = /^(\d{4})-(\d{2})-(\d{2})/.exec(iso ?? "");
  return m ? `${m[3]}/${m[2]}/${m[1]}` : (iso ?? "");
}

function pct(v: number): string {
  return `${nf2.format(Math.abs(v))} %`;
}

// --- Indicateurs clés ----------------------------------------------------------

const ca = computed(() => nombre(tb.value?.chiffre_affaires.valeur));
const resultatNet = computed(() => nombre(tb.value?.resultat_net));
const tresorerie = computed(() => nombre(tb.value?.tresorerie));
const fr = computed(() => nombre(tb.value?.fonds_roulement));
const bfr = computed(() => nombre(tb.value?.besoin_fonds_roulement));
const passifCirculant = computed(() => nombre(tb.value?.passif_circulant.total));

interface Pastille {
  texte: string;
  classe: string;
}

function pastille(ind: IndicateurComparatif | null | undefined): Pastille {
  const v = ind?.variation_pourcentage ?? null;
  if (tb.value?.annee_precedente == null) return { texte: "Pas d'exercice précédent", classe: "bg-white/10 text-white/70" };
  if (v === null) return { texte: `Pas de base en ${tb.value.annee_precedente}`, classe: "bg-white/10 text-white/70" };
  return v >= 0
    ? { texte: `▲ ${pct(v)} vs ${tb.value.annee_precedente}`, classe: "bg-emerald-100 text-emerald-800" }
    : { texte: `▼ ${pct(v)} vs ${tb.value.annee_precedente}`, classe: "bg-red-100 text-red-800" };
}

const tuiles = computed(() => {
  if (!tb.value) return [];
  return [
    { libelle: "Chiffre d'affaires", valeur: ca.value, pastille: pastille(tb.value.chiffre_affaires) },
    {
      libelle: "Résultat net",
      valeur: resultatNet.value,
      pastille:
        ca.value > 0
          ? { texte: `${nf1.format((resultatNet.value / ca.value) * 100)} % du CA`, classe: "bg-white/10 text-white/80" }
          : { texte: "—", classe: "bg-white/10 text-white/70" },
    },
    { libelle: "Valeur ajoutée", valeur: nombre(tb.value.valeur_ajoutee.valeur), pastille: pastille(tb.value.valeur_ajoutee) },
    {
      libelle: "Excédent brut d'exploitation",
      valeur: nombre(tb.value.excedent_brut_exploitation.valeur),
      pastille: pastille(tb.value.excedent_brut_exploitation),
    },
  ];
});

// --- Phrase d'accroche (cas particuliers gérés : CA nul, perte, pas de N-1) ---------

const variationCa = computed(() => tb.value?.chiffre_affaires.variation_pourcentage ?? null);

/** Qualifie une variation : null = non comparable. */
function tendance(v: number | null): "hausse" | "baisse" | "stable" | null {
  if (v === null || tb.value?.annee_precedente == null) return null;
  if (v >= 2) return "hausse";
  if (v <= -2) return "baisse";
  return "stable";
}

const accroche = computed(() => {
  if (ca.value <= 0) {
    return { avant: "Aucun chiffre d'affaires", valeur: "", milieu: " n'est enregistré sur cet exercice pour l'instant.", valeur2: "", apres: "" };
  }
  const t = tresorerie.value;
  const fin =
    t >= 0
      ? { milieu: " et gardez ", valeur2: enLettres(t), apres: " en trésorerie." }
      : { milieu: " et votre trésorerie est négative de ", valeur2: enLettres(t), apres: "." };
  return { avant: "Vous avez facturé ", valeur: enLettres(ca.value), ...fin };
});

const sousAccroche = computed(() => {
  if (ca.value <= 0 && resultatNet.value === 0) return "Les indicateurs s'afficheront dès que des écritures seront validées.";
  const phraseResultat =
    resultatNet.value >= 0
      ? `Après toutes les charges, il reste ${enLettres(resultatNet.value)} de résultat net.`
      : `Après toutes les charges, l'exercice se solde par une perte de ${enLettres(resultatNet.value)}.`;
  const n1 = tb.value?.annee_precedente;
  const t = tendance(variationCa.value);
  let activite = "";
  if (t === "baisse") {
    const net = (variationCa.value ?? 0) <= -10 ? "en net recul" : "en léger recul";
    activite = ` L'activité est ${resultatNet.value >= 0 ? "toutefois " : ""}${net} par rapport à ${n1}.`;
  } else if (t === "hausse") {
    activite = ` L'activité progresse par rapport à ${n1}.`;
  } else if (t === "stable") {
    activite = ` L'activité est stable par rapport à ${n1}.`;
  }
  return phraseResultat + activite;
});

// --- Verdicts ------------------------------------------------------------------------

type Ton = "bon" | "moyen" | "mauvais" | "neutre";

interface Verdict {
  etiquette: string;
  titre: string;
  texte: string;
  ton: Ton;
  icone: string;
}

const CLASSES_TON: Record<Ton, { pastille: string; etiquette: string }> = {
  bon: { pastille: "bg-emerald-100 text-emerald-700", etiquette: "text-emerald-700" },
  moyen: { pastille: "bg-amber-100 text-amber-700", etiquette: "text-amber-700" },
  mauvais: { pastille: "bg-red-100 text-red-700", etiquette: "text-red-700" },
  neutre: { pastille: "bg-slate-200 text-slate-600", etiquette: "text-text-muted" },
};

const verdicts = computed<Verdict[]>(() => {
  if (!tb.value) return [];

  // Trésorerie : négative = problème ; saine si elle couvre au moins les dettes
  // à court terme (passif circulant) ; sinon « à surveiller ».
  let vTreso: Verdict;
  if (tresorerie.value < 0) {
    vTreso = {
      etiquette: "Trésorerie",
      titre: "Négative",
      texte: `Votre trésorerie est négative (${fcfa(tresorerie.value)}) : vous êtes à découvert.`,
      ton: "mauvais",
      icone: "!",
    };
  } else if (passifCirculant.value <= 0) {
    vTreso = {
      etiquette: "Trésorerie",
      titre: "Saine",
      texte: `${fcfa(tresorerie.value)} disponibles et aucune dette à court terme.`,
      ton: "bon",
      icone: "✓",
    };
  } else if (tresorerie.value >= passifCirculant.value) {
    const ratio = tresorerie.value / passifCirculant.value;
    const fois = ratio >= 10 ? "plus de 10 fois" : `${nf1.format(ratio)} fois`;
    vTreso = {
      etiquette: "Trésorerie",
      titre: "Saine",
      texte: `${fcfa(tresorerie.value)} disponibles, soit ${fois} vos dettes à court terme (${fcfa(passifCirculant.value)}).`,
      ton: "bon",
      icone: "✓",
    };
  } else {
    vTreso = {
      etiquette: "Trésorerie",
      titre: "À surveiller",
      texte: `${fcfa(tresorerie.value)} disponibles ne couvrent pas vos dettes à court terme (${fcfa(passifCirculant.value)}).`,
      ton: "moyen",
      icone: "≈",
    };
  }

  // Cycle d'exploitation, d'après le signe du BFR.
  let vCycle: Verdict;
  if (bfr.value < 0) {
    vCycle = {
      etiquette: "Cycle d'exploitation",
      titre: "Financé par vos fournisseurs",
      texte: `Le BFR est négatif (${formaterMontant(bfr.value)}) : vos dettes dépassent vos créances et votre stock.`,
      ton: "bon",
      icone: "≡",
    };
  } else if (bfr.value > 0) {
    vCycle = {
      etiquette: "Cycle d'exploitation",
      titre: "Vous préfinancez l'activité",
      texte: `Le BFR est positif (${formaterMontant(bfr.value)}) : vos créances et votre stock dépassent vos dettes d'exploitation.`,
      ton: "moyen",
      icone: "≡",
    };
  } else {
    vCycle = {
      etiquette: "Cycle d'exploitation",
      titre: "Équilibré",
      texte: "Vos créances et votre stock couvrent exactement vos dettes d'exploitation.",
      ton: "neutre",
      icone: "≡",
    };
  }

  // Activité, d'après la variation du chiffre d'affaires.
  const n1 = tb.value.annee_precedente;
  const t = tendance(variationCa.value);
  const vaVar = tb.value.valeur_ajoutee.variation_pourcentage;
  const ebeVar = tb.value.excedent_brut_exploitation.variation_pourcentage;
  let vActivite: Verdict;
  if (t === null) {
    vActivite = {
      etiquette: "Activité",
      titre: "Non comparable",
      texte: n1 == null ? "Aucun exercice précédent à comparer." : `Pas de base de comparaison en ${n1}.`,
      ton: "neutre",
      icone: "–",
    };
  } else {
    const ebe =
      ebeVar === null ? "" : `, alors que l'EBE ${ebeVar >= 0 ? "progresse" : "recule"} (${pct(ebeVar)})`;
    const va = vaVar === null ? "" : ` et valeur ajoutée ${vaVar >= 0 ? "+" : "−"}${pct(vaVar)}`;
    vActivite = {
      etiquette: "Activité",
      titre: t === "hausse" ? "En croissance" : t === "baisse" ? "En recul" : "Stable",
      texte: `Chiffre d'affaires ${(variationCa.value ?? 0) >= 0 ? "+" : "−"}${pct(variationCa.value ?? 0)}${va} par rapport à ${n1}${ebe}.`,
      ton: t === "hausse" ? "bon" : t === "baisse" ? "mauvais" : "neutre",
      icone: t === "hausse" ? "↗" : t === "baisse" ? "↘" : "→",
    };
  }

  return [vTreso, vCycle, vActivite];
});

// --- Du chiffre d'affaires au résultat ---------------------------------------------------
// Piste = 100 % du CA. Foncé = ce qui reste à cette étape ; clair = ce qui est
// parti en charges depuis l'étape précédente.

const etapes = computed(() => {
  if (!tb.value) return [];
  const brutes = [
    { libelle: "Chiffre d'affaires", valeur: ca.value },
    { libelle: "Valeur ajoutée", valeur: nombre(tb.value.valeur_ajoutee.valeur) },
    { libelle: "Excédent brut", valeur: nombre(tb.value.excedent_brut_exploitation.valeur) },
    { libelle: "Résultat d'exploitation", valeur: nombre(tb.value.resultat_exploitation) },
    { libelle: "Résultat net", valeur: resultatNet.value },
  ];
  const base = Math.max(ca.value, 1);
  return brutes.map((e, i) => {
    const precedent = i === 0 ? e.valeur : brutes[i - 1].valeur;
    const reste = Math.max(0, Math.min(100, (e.valeur / base) * 100));
    const parti = i === 0 ? 0 : Math.max(0, Math.min(100 - reste, ((precedent - e.valeur) / base) * 100));
    return { ...e, reste, parti };
  });
});

const syntheseCa = computed(() => {
  if (ca.value <= 0) return "";
  const sur100 = (resultatNet.value / ca.value) * 100;
  return sur100 >= 0
    ? `Sur 100 F facturés, ${nf1.format(sur100)} F restent en résultat net et ${nf1.format(100 - sur100)} F partent en charges.`
    : `Sur 100 F facturés, les charges atteignent ${nf1.format(100 - sur100)} F : l'exercice est déficitaire de ${nf1.format(Math.abs(sur100))} F.`;
});

// --- Emplois / ressources -------------------------------------------------------------------

interface Segment {
  libelle: string;
  valeur: number;
  couleur: string;
}

const colonnesBilan = computed<{ titre: string; segments: Segment[]; total: number }[]>(() => {
  if (!tb.value) return [];
  const b = tb.value.bilan_fonctionnel;
  const emplois: Segment[] = [
    { libelle: "Immobilisations", valeur: nombre(b.immobilisations), couleur: "#0b2a4a" },
    { libelle: "Trésorerie", valeur: nombre(b.tresorerie_actif), couleur: "#5ba4dc" },
    { libelle: "Actif circulant", valeur: nombre(b.actif_circulant), couleur: "#b9d7ef" },
  ];
  const ressources: Segment[] = [
    { libelle: "Ressources durables", valeur: nombre(b.ressources_durables), couleur: "#1f6fb8" },
    { libelle: "Passif circulant", valeur: nombre(b.passif_circulant), couleur: "#8a2316" },
    { libelle: "Trésorerie passive", valeur: nombre(b.tresorerie_passif), couleur: "#d9a441" },
  ];
  const somme = (s: Segment[]) => s.reduce((t, x) => t + Math.max(0, x.valeur), 0);
  return [
    { titre: "Emplois", segments: emplois, total: somme(emplois) },
    { titre: "Ressources", segments: ressources, total: somme(ressources) },
  ];
});

function largeurSegment(s: Segment, total: number): number {
  return total > 0 ? (Math.max(0, s.valeur) / total) * 100 : 0;
}

const totalBilan = computed(() => Math.max(colonnesBilan.value[0]?.total ?? 0, colonnesBilan.value[1]?.total ?? 0));

const detailPassif = computed(() => {
  if (!tb.value) return "";
  const p = tb.value.passif_circulant;
  const morceaux = [
    ["fournisseurs", nombre(p.dettes_fournisseurs)],
    ["dettes sociales", nombre(p.dettes_sociales)],
    ["dettes fiscales", nombre(p.dettes_fiscales)],
  ] as const;
  return morceaux
    .filter(([, v]) => v !== 0)
    .map(([nom, v]) => `${nom} ${formaterMontant(v)}`)
    .join(" · ");
});
</script>

<template>
  <div v-if="peutVoir" class="space-y-5">
    <!-- Contexte -->
    <p v-if="tb" class="text-xs text-text-muted">
      Du {{ dateFr(tb.date_debut) }} au {{ dateFr(tb.date_fin) }} — écritures validées uniquement
    </p>

    <p v-if="isLoading" class="text-sm text-text-muted">Chargement…</p>
    <div v-else-if="isError || !tb" class="rounded-lg border border-border bg-surface p-6 text-sm text-text-muted">
      Aucun tableau de bord à afficher : l'entreprise n'a pas encore d'exercice, ou la période choisie est invalide.
    </div>

    <template v-else>
      <!-- 1. Bandeau : l'essentiel en une phrase + 4 indicateurs clés -->
      <section class="grid gap-6 rounded-2xl bg-[#0b2a4a] p-6 text-white lg:grid-cols-[1.15fr_1fr] lg:p-8">
        <div class="flex flex-col justify-center">
          <p class="text-[11px] font-semibold uppercase tracking-widest text-sky-300">En un coup d'œil</p>
          <h1 class="mt-3 text-2xl font-semibold leading-snug sm:text-3xl">
            {{ accroche.avant }}<span class="text-sky-300">{{ accroche.valeur }}</span>{{ accroche.milieu
            }}<span class="text-sky-300">{{ accroche.valeur2 }}</span
            >{{ accroche.apres }}
          </h1>
          <p class="mt-3 max-w-prose text-sm text-white/70">{{ sousAccroche }}</p>
        </div>

        <div class="grid grid-cols-2 gap-3">
          <div v-for="t in tuiles" :key="t.libelle" class="rounded-xl bg-white/[0.07] p-4">
            <p class="text-[11px] text-white/60">{{ t.libelle }}</p>
            <p class="mt-1 text-xl font-semibold tabular-nums sm:text-2xl" :class="t.valeur < 0 ? 'text-red-300' : 'text-white'">
              {{ formaterMontant(t.valeur) }}
            </p>
            <span class="mt-2 inline-block rounded-full px-2 py-0.5 text-[11px] font-medium" :class="t.pastille.classe">
              {{ t.pastille.texte }}
            </span>
          </div>
        </div>
      </section>

      <!-- 2. Trois verdicts en clair -->
      <section class="grid gap-4 md:grid-cols-3">
        <article v-for="v in verdicts" :key="v.etiquette" class="flex gap-3 rounded-xl border border-border bg-surface p-4">
          <span
            class="flex h-9 w-9 shrink-0 items-center justify-center rounded-lg text-base font-semibold"
            :class="CLASSES_TON[v.ton].pastille"
            aria-hidden="true"
          >
            {{ v.icone }}
          </span>
          <div class="min-w-0">
            <p class="text-[11px] font-semibold uppercase tracking-wider" :class="CLASSES_TON[v.ton].etiquette">
              {{ v.etiquette }}
            </p>
            <p class="mt-0.5 text-lg font-semibold leading-tight text-text">{{ v.titre }}</p>
            <p class="mt-1 text-xs text-text-muted">{{ v.texte }}</p>
          </div>
        </article>
      </section>

      <!-- 3. D'où vient la trésorerie : FR − BFR = trésorerie -->
      <section class="rounded-xl border border-border bg-surface p-5">
        <h2 class="text-base font-semibold text-text">D'où vient votre trésorerie ?</h2>
        <p class="text-xs text-text-muted">Fonds de roulement − besoin en fonds de roulement = trésorerie</p>
        <div class="mt-4 flex flex-col items-stretch gap-3 md:flex-row md:items-center">
          <div class="flex-1 rounded-lg bg-sky-100 p-4 text-sky-950">
            <p class="text-[11px] font-semibold uppercase tracking-wider text-sky-800">Fonds de roulement</p>
            <p class="mt-1 text-xl font-semibold tabular-nums" :class="fr < 0 ? 'text-red-700' : ''">{{ formaterMontant(fr) }}</p>
          </div>
          <span class="text-center text-2xl font-light text-text-muted" aria-label="moins">−</span>
          <div class="flex-1 rounded-lg bg-amber-100 p-4 text-amber-950">
            <p class="text-[11px] font-semibold uppercase tracking-wider text-amber-800">Besoin en fonds de roulement</p>
            <p class="mt-1 text-xl font-semibold tabular-nums" :class="bfr < 0 ? 'text-red-700' : ''">{{ formaterMontant(bfr) }}</p>
          </div>
          <span class="text-center text-2xl font-light text-text-muted" aria-label="égale">=</span>
          <div class="flex-1 rounded-lg bg-[#0b2a4a] p-4 text-white">
            <p class="text-[11px] font-semibold uppercase tracking-wider text-sky-300">Trésorerie</p>
            <p class="mt-1 text-xl font-semibold tabular-nums" :class="tresorerie < 0 ? 'text-red-300' : ''">
              {{ formaterMontant(tresorerie) }}
            </p>
          </div>
        </div>
      </section>

      <!-- 4. CA → résultat, et emplois / ressources -->
      <section class="grid gap-4 lg:grid-cols-2">
        <article class="rounded-xl border border-border bg-surface p-5">
          <h2 class="text-base font-semibold text-text">Du chiffre d'affaires au résultat</h2>
          <p class="text-xs text-text-muted">
            Ce qui reste (<span class="font-medium text-[#0b2a4a] dark:text-sky-300">foncé</span>) et ce qui part en charges
            (<span class="font-medium text-sky-500">clair</span>) à chaque étape.
          </p>
          <ul class="mt-5 space-y-3">
            <li v-for="e in etapes" :key="e.libelle" class="grid grid-cols-[minmax(0,9rem)_1fr_auto] items-center gap-3 text-sm">
              <span class="truncate text-xs font-medium text-text" :title="e.libelle">{{ e.libelle }}</span>
              <div class="flex h-3 overflow-hidden rounded-full bg-surface-muted">
                <div class="h-full bg-[#0b2a4a] dark:bg-sky-300" :style="{ width: `${e.reste}%` }" />
                <div class="h-full bg-sky-400" :style="{ width: `${e.parti}%` }" />
              </div>
              <span class="text-right text-xs tabular-nums" :class="e.valeur < 0 ? 'font-medium text-danger' : 'text-text'">
                {{ formaterMontant(e.valeur) }}
              </span>
            </li>
          </ul>
          <p v-if="syntheseCa" class="mt-5 rounded-lg bg-surface-muted p-3 text-xs text-text-muted">{{ syntheseCa }}</p>
        </article>

        <article class="rounded-xl border border-border bg-surface p-5">
          <h2 class="text-base font-semibold text-text">Ce que vous possédez et comment c'est financé</h2>
          <p class="text-xs text-text-muted">Total : {{ fcfa(totalBilan) }} de chaque côté</p>

          <div v-for="col in colonnesBilan" :key="col.titre" class="mt-4">
            <p class="mb-1.5 text-[11px] font-semibold uppercase tracking-wider text-text-muted">{{ col.titre }}</p>
            <div class="flex h-5 overflow-hidden rounded-md bg-surface-muted">
              <div
                v-for="s in col.segments"
                :key="s.libelle"
                class="h-full"
                :style="{ width: `${largeurSegment(s, col.total)}%`, backgroundColor: s.couleur }"
                :title="`${s.libelle} : ${fcfa(s.valeur)}`"
              />
            </div>
            <!-- Légende avec les montants : les petits segments restent lisibles -->
            <ul class="mt-2 flex flex-wrap gap-x-5 gap-y-1 text-xs text-text-muted">
              <li v-for="s in col.segments.filter((x) => x.valeur !== 0)" :key="s.libelle" class="flex items-center gap-1.5">
                <span class="h-2.5 w-2.5 rounded-sm" :style="{ backgroundColor: s.couleur }" />
                {{ s.libelle }}
                <span class="font-medium tabular-nums" :class="s.valeur < 0 ? 'text-danger' : 'text-text'">{{
                  formaterMontant(s.valeur)
                }}</span>
              </li>
            </ul>
          </div>

          <p v-if="detailPassif" class="mt-4 text-xs text-text-muted">Dont {{ detailPassif }}.</p>
        </article>
      </section>

      <!-- 5. Détail comptable (repliable) -->
      <details class="rounded-xl border border-border bg-surface p-5">
        <summary class="cursor-pointer text-sm font-semibold text-text">Voir le détail comptable</summary>
        <div class="mt-4 grid gap-4 md:grid-cols-3">
          <div class="rounded-lg bg-surface-muted p-4">
            <p class="text-xs font-semibold text-text">Capacité d'autofinancement</p>
            <p class="mt-1 text-lg font-semibold tabular-nums" :class="nombre(tb.capacite_autofinancement) < 0 ? 'text-danger' : 'text-text'">
              {{ fcfa(tb.capacite_autofinancement) }}
            </p>
          </div>
          <div class="rounded-lg bg-surface-muted p-4">
            <p class="text-xs font-semibold text-text">Actif circulant — {{ fcfa(tb.actif_circulant.total) }}</p>
            <dl class="mt-2 space-y-1 text-xs text-text-muted">
              <div class="flex justify-between gap-2"><dt>Créances clients</dt><dd class="font-medium text-text">{{ fcfa(tb.actif_circulant.creances_clients) }}</dd></div>
              <div class="flex justify-between gap-2"><dt>Autres créances</dt><dd class="font-medium text-text">{{ fcfa(tb.actif_circulant.autres_creances) }}</dd></div>
              <div class="flex justify-between gap-2"><dt>Stock</dt><dd class="font-medium text-text">{{ fcfa(tb.actif_circulant.stocks) }}</dd></div>
            </dl>
          </div>
          <div class="rounded-lg bg-surface-muted p-4">
            <p class="text-xs font-semibold text-text">Passif circulant — {{ fcfa(tb.passif_circulant.total) }}</p>
            <dl class="mt-2 space-y-1 text-xs text-text-muted">
              <div class="flex justify-between gap-2"><dt>Dettes fournisseurs</dt><dd class="font-medium text-text">{{ fcfa(tb.passif_circulant.dettes_fournisseurs) }}</dd></div>
              <div class="flex justify-between gap-2"><dt>Dettes fiscales</dt><dd class="font-medium text-text">{{ fcfa(tb.passif_circulant.dettes_fiscales) }}</dd></div>
              <div class="flex justify-between gap-2"><dt>Dettes sociales</dt><dd class="font-medium text-text">{{ fcfa(tb.passif_circulant.dettes_sociales) }}</dd></div>
              <div class="flex justify-between gap-2"><dt>Autres dettes</dt><dd class="font-medium text-text">{{ fcfa(tb.passif_circulant.autres_dettes) }}</dd></div>
            </dl>
          </div>
        </div>
      </details>

      <!-- 6. Accès rapides -->
      <section aria-label="Accès rapides" class="grid gap-3 sm:grid-cols-3">
        <router-link
          v-for="a in accesRapides"
          :key="a.libelle"
          :to="a.to"
          class="group flex items-center gap-3 rounded-xl border border-border bg-surface p-4 transition hover:border-primary/40 hover:shadow-sm focus:outline-none focus-visible:ring-2 focus-visible:ring-primary/40"
        >
          <span class="flex h-10 w-10 shrink-0 items-center justify-center rounded-lg bg-primary/10 text-primary">
            <svg class="h-5 w-5" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
              <template v-if="a.icone === 'balance'">
                <path d="M12 4v16M6 20h12" />
                <path d="M4 8h16" />
                <path d="M6 8l-3 6a3 3 0 0 0 6 0L6 8zM18 8l-3 6a3 3 0 0 0 6 0l-3-6z" />
              </template>
              <template v-else-if="a.icone === 'livre'">
                <path d="M5 4h11a3 3 0 0 1 3 3v13H8a3 3 0 0 1-3-3V4z" />
                <path d="M5 17a3 3 0 0 1 3-3h11" />
              </template>
              <template v-else>
                <circle cx="12" cy="12" r="9" />
                <path d="M12 7v5l3 2" />
              </template>
            </svg>
          </span>
          <span class="min-w-0 flex-1">
            <span class="block text-sm font-semibold text-text">{{ a.libelle }}</span>
            <span class="block truncate text-xs text-text-muted">{{ a.description }}</span>
          </span>
          <span class="text-text-muted transition group-hover:translate-x-0.5 group-hover:text-primary" aria-hidden="true">→</span>
        </router-link>
      </section>
    </template>
  </div>

  <div v-else>
    <h1 class="text-lg font-semibold text-text">
      Bonjour{{ utilisateur ? `, ${utilisateur.prenom}` : "" }}
    </h1>
    <p v-if="contexteActif" class="mt-1 text-sm text-text-muted">
      {{ contexteActif.entreprise.raison_sociale }} — rôle {{ contexteActif.role.libelle }}
    </p>
  </div>
</template>