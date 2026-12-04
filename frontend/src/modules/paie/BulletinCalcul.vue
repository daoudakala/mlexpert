<script setup lang="ts">
/**
 * Bulletin de paie à calcul automatique : « Saisie » à gauche, « Bulletin de
 * paie » à droite, mis à jour en direct. Le comptable saisit le NET À PAYER ;
 * le backend retrouve le salaire de base et détaille CNPS, ITS et charges
 * employeur (les formules ne sont écrites qu'à un seul endroit : le backend).
 * Les paramètres (taux, plafonds, barème) sont configurables et enregistrés
 * par entreprise.
 */
import { computed, reactive, ref, watch } from "vue";
import { useRouter } from "vue-router";

import { messageErreur } from "@/core/api/erreurs";
import { useAuth } from "@/core/auth/useAuth";
import { formaterMontant } from "@/core/ui/formatage";
import MontantInput from "@/core/ui/MontantInput.vue";
import { useExercices } from "@/modules/exercices/api";
import {
  useCreerBulletinCalcule,
  useEnregistrerParametresPaie,
  lireImageEnUrlDeDonnees,
  useListeEmployes,
  useLogoPaie,
  useMutationsLogo,
  useParametresPaie,
  useSimulerBulletin,
} from "./api";
import type { CalculBulletin, CodePrime, ModeCalculPaie, ParametresPaie, PrimeSaisie } from "./types";

const router = useRouter();
const { contexteActif, aPermission } = useAuth();
const entrepriseId = computed(() => contexteActif.value?.entreprise.id);
const nomEntreprise = computed(() => {
  const e = contexteActif.value?.entreprise as unknown as Record<string, string> | undefined;
  return e?.nom ?? e?.raison_sociale ?? "";
});

const { data: employes } = useListeEmployes(entrepriseId, computed(() => ({ actifsSeulement: true })));
const { data: exercices } = useExercices(entrepriseId);
const { data: parametresEnregistres } = useParametresPaie(entrepriseId);
const enregistrerParametres = useEnregistrerParametresPaie(entrepriseId);
const simuler = useSimulerBulletin(entrepriseId);
const { data: logo } = useLogoPaie(entrepriseId);
const mutationsLogo = useMutationsLogo(entrepriseId);
const erreurLogo = ref<string | null>(null);
async function choisirLogo(evenement: Event): Promise<void> {
  const entree = evenement.target as HTMLInputElement;
  const fichier = entree.files?.[0];
  entree.value = "";
  if (!fichier) return;
  erreurLogo.value = null;
  try {
    await mutationsLogo.enregistrer.mutateAsync(await lireImageEnUrlDeDonnees(fichier));
  } catch (e) {
    erreurLogo.value = messageErreur(e);
  }
}
async function retirerLogo(): Promise<void> {
  erreurLogo.value = null;
  try {
    await mutationsLogo.supprimer.mutateAsync();
  } catch (e) {
    erreurLogo.value = messageErreur(e);
  }
}
const creerBulletin = useCreerBulletinCalcule(entrepriseId);

// --- Saisie -----------------------------------------------------------------
function moisCourant(): string {
  const d = new Date();
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}`;
}

const saisie = reactive({
  employe_id: "",
  mois: moisCourant(),
  mode: "net" as ModeCalculPaie,
  net_a_payer: null as number | null,
  salaire_base_brut: null as number | null,
  anciennete_annees: 0,
  indemnite_transport: null as number | null,
  parts: 1,
});

// V7 : 6 primes facultatives, chacune en F CFA ou en % du salaire de base (la prime
// d'ancienneté peut aussi être « % selon ancienneté »), avec une case « imposable »
// cochée par défaut. Une prime à 0 n'apparaît pas sur le bulletin.
type UnitePrime = "f" | "p" | "a";
interface LignePrime {
  code: CodePrime;
  libelle: string;
  valeur: number | null;
  unite: UnitePrime;
  imposable: boolean;
}
const primes = reactive<LignePrime[]>(
  (
    [
      ["prime", "Prime et gratification"],
      ["anciennete", "Prime d'ancienneté"],
      ["salissure", "Prime de salissure"],
      ["tenue", "Prime de tenue"],
      ["heures_sup", "Heures supplémentaires"],
      ["autres", "Autres primes"],
    ] as [CodePrime, string][]
  ).map(([code, libelle]) => ({ code, libelle, valeur: null, unite: "f" as UnitePrime, imposable: true })),
);
const anciennetePourcentActif = computed(() => primes.some((p) => p.code === "anciennete" && p.unite === "a"));
function primesSaisies(): PrimeSaisie[] {
  return primes
    .filter((p) => (p.unite === "a" ? saisie.anciennete_annees > 0 : (p.valeur ?? 0) > 0))
    .map((p) => ({
      code: p.code,
      valeur: p.unite === "a" ? 0 : (p.valeur ?? 0),
      en_pourcent: p.unite !== "f",
      imposable: p.imposable,
      selon_anciennete: p.unite === "a",
    }));
}
const nombresDeParts = [1, 1.5, 2, 2.5, 3, 3.5, 4, 4.5, 5];

const employe = computed(() => (employes.value ?? []).find((e) => e.id === saisie.employe_id));

const periode = computed(() => {
  const [a, m] = saisie.mois.split("-").map(Number);
  if (!a || !m) return null;
  const dernier = new Date(a, m, 0).getDate();
  const mm = String(m).padStart(2, "0");
  return { debut: `${a}-${mm}-01`, fin: `${a}-${mm}-${String(dernier).padStart(2, "0")}` };
});
const libellePeriode = computed(() => {
  const [a, m] = saisie.mois.split("-").map(Number);
  if (!a || !m) return "";
  const t = new Date(a, m - 1, 1).toLocaleDateString("fr-FR", { month: "long", year: "numeric" });
  return t.charAt(0).toUpperCase() + t.slice(1);
});
const exercice = computed(() => {
  if (!periode.value) return null;
  return (
    (exercices.value ?? []).find(
      (e) => e.date_debut <= periode.value!.debut && periode.value!.fin <= e.date_fin,
    ) ?? null
  );
});

// --- Paramètres (copie locale éditable) ---------------------------------------
const parametres = ref<ParametresPaie | null>(null);
const parametresOuverts = ref(false);
const parametresModifies = ref(false);
watch(
  parametresEnregistres,
  (p) => {
    if (p) {
      parametres.value = JSON.parse(JSON.stringify(p)) as ParametresPaie;
      parametresModifies.value = false;
    }
  },
  { immediate: true },
);

// V6 : seuls deux paramètres se modifient, dans une plage bornée ; les autres
// (réglementation) sont verrouillés et affichés en lecture seule.
const champsModifiables: { cle: keyof ParametresPaie; libelle: string; min: number; max: number; pas: string }[] = [
  { cle: "accident_travail", libelle: "Accident du travail % (de 2 à 5)", min: 2, max: 5, pas: "0.01" },
  { cle: "plafond_exoneration_transport", libelle: "Plafond d'exonération du transport (0 à 30 000 F)", min: 0, max: 30000, pas: "1" },
];
const champsVerrouilles: { cle: keyof ParametresPaie; libelle: string }[] = [
  { cle: "cnps_retraite_salarie", libelle: "CNPS retraite salarié %" },
  { cle: "plafond_retraite", libelle: "Plafond retraite (mensuel)" },
  { cle: "cnps_retraite_employeur", libelle: "CNPS retraite employeur %" },
  { cle: "prestations_familiales", libelle: "Prestations familiales %" },
  { cle: "maternite", libelle: "Maternité %" },
  { cle: "plafond_pf_maternite_at", libelle: "Plafond PF, maternité, AT" },
  { cle: "part_patronale_is", libelle: "Part patronale I.S. locaux %" },
  { cle: "taxe_apprentissage", libelle: "Taxe d'apprentissage %" },
  { cle: "taxe_formation_continue", libelle: "Taxe formation prof. continue %" },
];
function valeurChamp(cle: keyof ParametresPaie): number {
  return (parametres.value?.[cle] as number) ?? 0;
}
function changerChamp(cle: keyof ParametresPaie, evenement: Event): void {
  if (!parametres.value) return;
  (parametres.value[cle] as number) = Number((evenement.target as HTMLInputElement).value);
  parametresModifies.value = true;
}
const clesReductions = computed(() =>
  Object.keys(parametres.value?.reduction_parts ?? {}).sort((a, b) => Number(a) - Number(b)),
);

const erreurParametres = ref<string | null>(null);
async function sauvegarderParametres(): Promise<void> {
  if (!parametres.value) return;
  erreurParametres.value = null;
  try {
    await enregistrerParametres.mutateAsync(parametres.value);
    parametresModifies.value = false;
  } catch (e) {
    erreurParametres.value = messageErreur(e);
  }
}

// --- Aperçu en direct (délai de 300 ms + protection contre les réponses tardives) --
const calcul = ref<CalculBulletin | null>(null);
const erreurCalcul = ref<string | null>(null);
let minuteur: ReturnType<typeof setTimeout> | undefined;
let numeroRequete = 0;

function donneesCalcul() {
  return {
    mode: saisie.mode,
    net_a_payer: saisie.mode === "net" ? (saisie.net_a_payer ?? 0) : 0,
    salaire_base_brut: saisie.mode === "brut" ? (saisie.salaire_base_brut ?? 0) : 0,
    anciennete_annees: saisie.anciennete_annees,
    indemnite_transport: saisie.indemnite_transport ?? 0,
    primes: primesSaisies(),
    parts: saisie.parts,
    parametres: parametres.value,
  };
}

watch(
  () => [JSON.stringify(donneesCalcul()), parametres.value !== null] as const,
  () => {
    clearTimeout(minuteur);
    if (!parametres.value || !(saisie.mode === 'net' ? saisie.net_a_payer : saisie.salaire_base_brut)) {
      calcul.value = null;
      erreurCalcul.value = null;
      return;
    }
    minuteur = setTimeout(async () => {
      const mien = ++numeroRequete;
      try {
        const resultat = await simuler.mutateAsync(donneesCalcul());
        if (mien !== numeroRequete) return;
        calcul.value = resultat;
        erreurCalcul.value = null;
      } catch (e) {
        if (mien !== numeroRequete) return;
        calcul.value = null;
        erreurCalcul.value = messageErreur(e);
      }
    }, 300);
  },
  { immediate: true },
);

// --- Enregistrement du bulletin ---------------------------------------------------
const erreurEnregistrement = ref<string | null>(null);
const peutEnregistrer = computed(
  () => !!calcul.value && !!employe.value && !!exercice.value && !!periode.value && aPermission("bulletin.creer"),
);

async function enregistrerBulletin(): Promise<void> {
  if (!peutEnregistrer.value || !periode.value || !exercice.value) return;
  erreurEnregistrement.value = null;
  try {
    const bulletin = await creerBulletin.mutateAsync({
      ...donneesCalcul(),
      employe_id: saisie.employe_id,
      exercice_id: exercice.value.id,
      periode_debut: periode.value.debut,
      periode_fin: periode.value.fin,
    });
    router.push({ name: "paie.bulletin", params: { id: bulletin.id } });
  } catch (e) {
    erreurEnregistrement.value = messageErreur(e);
  }
}

function montant(v: string | null): string {
  if (v === null || v === undefined) return "";
  const n = Number(v);
  return n < 0 ? `− ${formaterMontant(Math.abs(n))}` : formaterMontant(v);
}
</script>

<template>
  <div class="grid items-start gap-5 lg:grid-cols-[minmax(320px,400px)_1fr]">
    <!-- Saisie -->
    <section class="space-y-4 rounded-lg border border-border bg-surface p-5">
      <h1 class="text-base font-semibold text-text">Saisie</h1>

      <div>
        <label class="mb-1 block text-xs font-medium text-text-muted">Entreprise</label>
        <p class="rounded-md border border-border bg-surface-muted px-3 py-2 text-sm text-text">{{ nomEntreprise || "—" }}</p>
      </div>
      <div>
        <label class="mb-1 block text-xs font-medium text-text-muted">Employé</label>
        <select v-model="saisie.employe_id" class="w-full rounded-md border border-border px-3 py-2 text-sm text-text">
          <option value="" disabled>— Choisir un employé —</option>
          <option v-for="e in employes ?? []" :key="e.id" :value="e.id">{{ e.prenom }} {{ e.nom }}</option>
        </select>
      </div>
      <div>
        <label class="mb-1 block text-xs font-medium text-text-muted">Fonction</label>
        <p class="rounded-md border border-border bg-surface-muted px-3 py-2 text-sm text-text">{{ employe?.poste || "—" }}</p>
      </div>
      <div>
        <label class="mb-1 block text-xs font-medium text-text-muted">Période</label>
        <input v-model="saisie.mois" type="month" class="w-full rounded-md border border-border px-3 py-2 text-sm text-text" />
        <p v-if="!exercice" class="mt-1 text-xs text-danger">Aucun exercice ne couvre ce mois.</p>
      </div>
      <div>
        <label class="mb-1 block text-xs font-medium text-text-muted">Mode de calcul</label>
        <select v-model="saisie.mode" class="w-full rounded-md border border-border px-3 py-2 text-sm text-text">
          <option value="net">À partir du net (net vers brut)</option>
          <option value="brut">À partir du brut (brut vers net)</option>
        </select>
      </div>
      <div v-if="saisie.mode === 'net'">
        <label class="mb-1 block text-xs font-medium text-text-muted">Net convenu, hors primes (F CFA)</label>
        <MontantInput v-model="saisie.net_a_payer" />
        <p v-if="calcul && Number(calcul.ecart) !== 0" class="mt-1 text-xs text-warning">
          Écart de {{ formaterMontant(Math.abs(Number(calcul.ecart))) }} F avec le net demandé (arrondis).
        </p>
      </div>
      <div v-else>
        <label class="mb-1 block text-xs font-medium text-text-muted">Salaire de base brut (F CFA)</label>
        <MontantInput v-model="saisie.salaire_base_brut" />
      </div>
      <div>
        <label class="mb-1 block text-xs font-medium text-text-muted">Indemnité de transport (F CFA)</label>
        <MontantInput v-model="saisie.indemnite_transport" />
      </div>
      <div class="space-y-2">
        <p class="text-xs font-medium text-text-muted">Primes facultatives (0 = absente du bulletin)</p>
        <div v-for="p in primes" :key="p.code" class="grid grid-cols-[1fr_auto] items-center gap-2 rounded-md border border-border p-2">
          <span class="text-sm text-text">{{ p.libelle }}</span>
          <label class="flex items-center gap-1 text-xs text-text-muted">
            <input v-model="p.imposable" type="checkbox" />
            imposable
          </label>
          <MontantInput v-if="p.unite !== 'a'" v-model="p.valeur" />
          <span v-else class="px-2 text-xs text-text-muted">taux calculé</span>
          <select v-model="p.unite" class="rounded-md border border-border px-2 py-1.5 text-sm text-text">
            <option value="f">F CFA</option>
            <option value="p">% du salaire de base</option>
            <option v-if="p.code === 'anciennete'" value="a">% selon ancienneté</option>
          </select>
        </div>
        <div v-if="anciennetePourcentActif">
          <label class="mb-1 block text-xs font-medium text-text-muted">Années d'ancienneté complètes</label>
          <input v-model.number="saisie.anciennete_annees" type="number" min="0" max="60" step="1" class="w-full rounded-md border border-border px-3 py-2 text-sm text-text" />
          <p class="mt-1 text-xs text-text-muted">Rien sous 2 ans ; 2 % à 2 ans, puis + 1 % par année, plafonné à 25 ans (à confirmer).</p>
        </div>
        <p class="text-xs text-text-muted">
          Les primes s'ajoutent au salaire de base et font monter le net à payer. Une prime décochée
          « imposable » s'ajoute au net sans impôt ni cotisation.
        </p>
      </div>
      <div>
        <label class="mb-1 block text-xs font-medium text-text-muted">Nombre de parts</label>
        <select v-model.number="saisie.parts" class="w-full rounded-md border border-border px-3 py-2 text-sm text-text">
          <option v-for="n in nombresDeParts" :key="n" :value="n">{{ n }}</option>
        </select>
      </div>

      <!-- Paramètres -->
      <div class="border-t border-border pt-3">
        <button type="button" class="text-sm font-medium text-text" @click="parametresOuverts = !parametresOuverts">
          {{ parametresOuverts ? "▾" : "▸" }} Paramètres de paie
        </button>
        <div v-if="parametresOuverts && parametres" class="mt-3 space-y-4">
          <div class="grid grid-cols-1 gap-3">
            <div v-for="c in champsModifiables" :key="c.cle">
              <label class="mb-1 block text-xs font-medium text-text-muted">{{ c.libelle }}</label>
              <input
                type="number"
                :step="c.pas"
                :min="c.min"
                :max="c.max"
                :value="valeurChamp(c.cle)"
                :disabled="!aPermission('rubrique_paie.modifier')"
                class="w-full rounded-md border border-border px-3 py-2 text-sm text-text disabled:opacity-60"
                @input="changerChamp(c.cle, $event)"
              />
            </div>
          </div>

          <div>
            <p class="mb-1 text-xs font-medium text-text-muted">Paramètres réglementaires (non modifiables)</p>
            <div class="grid grid-cols-2 gap-x-3 gap-y-1 text-xs">
              <template v-for="c in champsVerrouilles" :key="c.cle">
                <span class="text-text-muted">{{ c.libelle }}</span>
                <span class="text-right tabular-nums text-text">{{ formaterMontant(valeurChamp(c.cle)) }}</span>
              </template>
            </div>
          </div>

          <div>
            <p class="mb-1 text-xs font-medium text-text-muted">Barème ITS mensuel (non modifiable)</p>
            <div v-for="(t, i) in parametres.bareme_its" :key="i" class="grid grid-cols-2 gap-2 text-xs">
              <span class="text-text-muted">{{ t.jusqu_a !== null ? `jusqu'à ${formaterMontant(t.jusqu_a)}` : "au-delà" }}</span>
              <span class="text-right tabular-nums text-text">{{ t.taux }} %</span>
            </div>
          </div>

          <div>
            <p class="mb-1 text-xs font-medium text-text-muted">Réduction pour charges de famille (non modifiable)</p>
            <div class="grid grid-cols-3 gap-x-2 gap-y-1 text-xs">
              <template v-for="k in clesReductions" :key="k">
                <span class="text-text-muted">{{ k }} part(s)</span>
                <span class="col-span-2 text-right tabular-nums text-text">{{ formaterMontant(parametres.reduction_parts[k]) }} F</span>
              </template>
            </div>
          </div>

          <p v-if="erreurParametres" class="text-sm text-danger">{{ erreurParametres }}</p>
          <div class="flex items-center justify-between gap-2">
            <span v-if="parametresModifies" class="text-xs text-warning">Modifications non enregistrées (utilisées pour l'aperçu).</span>
            <span v-else class="text-xs text-text-muted">Paramètres enregistrés.</span>
            <button
              v-if="aPermission('rubrique_paie.modifier')"
              type="button"
              :disabled="!parametresModifies || enregistrerParametres.isPending.value"
              class="rounded-md border border-border px-3 py-1.5 text-sm text-text hover:bg-surface-muted disabled:opacity-50"
              @click="sauvegarderParametres"
            >
              Enregistrer les paramètres
            </button>
          </div>
        </div>
      </div>
    </section>

    <!-- Bulletin de paie -->
    <section class="space-y-4 rounded-lg border border-border bg-surface p-5">
      <h2 class="text-base font-semibold text-text">Bulletin de paie</h2>

      <div class="flex flex-wrap items-start justify-between gap-2 text-sm">
        <div class="flex items-start gap-3">
          <!-- Logo de l'entreprise (enregistré une fois pour tous les bulletins) -->
          <div class="flex shrink-0 flex-col items-center gap-1">
            <img v-if="logo" :src="logo" alt="Logo" class="h-12 w-12 rounded-md border border-border object-contain" />
            <div v-else class="flex h-12 w-12 items-center justify-center rounded-md border border-dashed border-border text-[10px] text-text-muted">
              Logo
            </div>
            <div v-if="aPermission('rubrique_paie.modifier')" class="flex gap-1 text-[10px]">
              <label class="cursor-pointer text-primary hover:underline">
                {{ logo ? "Changer" : "Ajouter" }}
                <input type="file" accept="image/png,image/jpeg,image/webp" class="hidden" @change="choisirLogo" />
              </label>
              <button v-if="logo" type="button" class="text-danger hover:underline" @click="retirerLogo">Retirer</button>
            </div>
          </div>
          <div>
            <p class="font-semibold text-text">{{ nomEntreprise || "Entreprise" }}</p>
            <p class="text-text-muted">{{ employe?.poste || "Fonction" }}</p>
          </div>
        </div>
        <div class="text-right">
          <p class="font-semibold text-text">{{ employe ? `${employe.prenom} ${employe.nom}` : "Nom de l'employé" }}</p>
          <p class="text-text-muted">{{ libellePeriode }} · {{ saisie.parts }} part{{ saisie.parts > 1 ? "s" : "" }}</p>
        </div>
      </div>

      <p v-if="erreurLogo" class="text-xs text-danger">{{ erreurLogo }}</p>
      <p v-if="erreurCalcul" class="rounded-md bg-danger/10 px-3 py-2 text-sm text-danger">{{ erreurCalcul }}</p>
      <p v-else-if="!calcul" class="rounded-md bg-surface-muted px-3 py-6 text-center text-sm text-text-muted">
        Saisissez le net convenu (ou le salaire de base) pour voir le bulletin se calculer.
      </p>

      <template v-if="calcul">
        <div class="overflow-x-auto">
          <table class="w-full text-sm">
            <thead class="text-xs uppercase tracking-wide text-text-muted">
              <tr class="bg-surface-muted">
                <th class="px-3 py-2 text-left font-medium">Désignation</th>
                <th class="px-3 py-2 text-right font-medium">Base</th>
                <th class="px-3 py-2 text-right font-medium">Taux</th>
                <th class="px-3 py-2 text-right font-medium">Gains</th>
                <th class="px-3 py-2 text-right font-medium">Retenues</th>
                <th class="px-3 py-2 text-right font-medium">Charges employeur</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="(l, i) in calcul.lignes.filter((x) => x.type_ligne !== 'total')" :key="i" class="border-b border-border">
                <td class="px-3 py-2" :class="l.type_ligne === 'sous_total' ? 'font-semibold italic text-text' : 'text-text'">
                  {{ l.designation }}
                </td>
                <td class="px-3 py-2 text-right tabular-nums text-text-muted">{{ montant(l.base) }}</td>
                <td class="px-3 py-2 text-right tabular-nums text-text-muted">{{ l.taux_affiche ?? "" }}</td>
                <td class="px-3 py-2 text-right tabular-nums text-text">{{ montant(l.gain) }}</td>
                <td class="px-3 py-2 text-right tabular-nums" :class="l.type_ligne === 'sous_total' ? 'font-semibold text-text' : 'text-text'">
                  {{ l.type_ligne === "sous_total" ? "= " : "" }}{{ montant(l.retenue) }}
                </td>
                <td class="px-3 py-2 text-right tabular-nums text-text">{{ montant(l.charge_employeur) }}</td>
              </tr>
              <tr class="bg-surface-muted font-semibold">
                <td class="px-3 py-2 text-text">Totaux</td>
                <td></td>
                <td></td>
                <td class="px-3 py-2 text-right tabular-nums text-text">{{ montant(calcul.total_gains) }}</td>
                <td class="px-3 py-2 text-right tabular-nums text-text">{{ montant(calcul.total_retenues) }}</td>
                <td class="px-3 py-2 text-right tabular-nums text-text">{{ montant(calcul.total_charges_employeur) }}</td>
              </tr>
            </tbody>
          </table>
        </div>

        <div class="grid gap-3 sm:grid-cols-3">
          <div class="rounded-lg bg-primary/10 p-4">
            <p class="text-xs text-text-muted">Net convenu (sans primes)</p>
            <p class="mt-1 text-xl font-semibold tabular-nums text-text">{{ formaterMontant(calcul.net_convenu) }} F</p>
          </div>
          <div class="rounded-lg bg-primary/10 p-4">
            <p class="text-xs text-text-muted">Hausse due aux primes</p>
            <p class="mt-1 text-xl font-semibold tabular-nums text-text">+ {{ formaterMontant(calcul.hausse_primes) }} F</p>
          </div>
          <div class="rounded-lg bg-primary/10 p-4">
            <p class="text-xs text-text-muted">Brut imposable</p>
            <p class="mt-1 text-xl font-semibold tabular-nums text-text">{{ formaterMontant(calcul.brut_imposable) }} F</p>
          </div>
          <div class="rounded-lg bg-primary/10 p-4">
            <p class="text-xs text-text-muted">Net à payer</p>
            <p class="mt-1 text-xl font-semibold tabular-nums text-text">{{ formaterMontant(calcul.net_a_payer) }} F</p>
          </div>
          <div class="rounded-lg bg-primary/10 p-4">
            <p class="text-xs text-text-muted">Coût total employeur</p>
            <p class="mt-1 text-xl font-semibold tabular-nums text-text">{{ formaterMontant(calcul.cout_total_employeur) }} F</p>
          </div>
        </div>

        <p v-if="erreurEnregistrement" class="text-sm text-danger">{{ erreurEnregistrement }}</p>
        <div class="flex items-center justify-end gap-2">
          <button type="button" class="rounded-md border border-border px-3 py-1.5 text-sm text-text hover:bg-surface-muted" @click="router.push({ name: 'paie.bulletins' })">
            Annuler
          </button>
          <button
            type="button"
            :disabled="!peutEnregistrer || creerBulletin.isPending.value"
            class="rounded-md bg-primary px-3 py-1.5 text-sm font-medium text-primary-foreground hover:bg-primary-hover disabled:opacity-60"
            @click="enregistrerBulletin"
          >
            Enregistrer le bulletin (brouillon)
          </button>
        </div>
        <p v-if="!employe" class="text-right text-xs text-text-muted">Choisissez un employé pour pouvoir enregistrer.</p>
      </template>
    </section>
  </div>
</template>