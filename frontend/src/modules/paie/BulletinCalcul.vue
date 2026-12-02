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
  useListeEmployes,
  useParametresPaie,
  useSimulerBulletin,
} from "./api";
import type { CalculBulletin, ParametresPaie } from "./types";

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
const creerBulletin = useCreerBulletinCalcule(entrepriseId);

// --- Saisie -----------------------------------------------------------------
function moisCourant(): string {
  const d = new Date();
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}`;
}

const saisie = reactive({
  employe_id: "",
  mois: moisCourant(),
  net_a_payer: null as number | null,
  indemnite_transport: null as number | null,
  prime: null as number | null,
  gratification: null as number | null,
  parts: 1,
});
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

const champsParametres: { cle: keyof ParametresPaie; libelle: string }[] = [
  { cle: "cnps_retraite_salarie", libelle: "CNPS retraite salarié %" },
  { cle: "plafond_retraite", libelle: "Plafond retraite" },
  { cle: "cnps_retraite_employeur", libelle: "CNPS retraite employeur %" },
  { cle: "prestations_familiales", libelle: "Prestations familiales %" },
  { cle: "maternite", libelle: "Maternité %" },
  { cle: "accident_travail", libelle: "Accident du travail %" },
  { cle: "plafond_pf_maternite_at", libelle: "Plafond PF, maternité, AT" },
  { cle: "plafond_exoneration_transport", libelle: "Plafond exonération transport" },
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
    net_a_payer: saisie.net_a_payer ?? 0,
    indemnite_transport: saisie.indemnite_transport ?? 0,
    prime: saisie.prime ?? 0,
    gratification: saisie.gratification ?? 0,
    parts: saisie.parts,
    parametres: parametres.value,
  };
}

watch(
  () => [JSON.stringify(donneesCalcul()), parametres.value !== null] as const,
  () => {
    clearTimeout(minuteur);
    if (!parametres.value || !saisie.net_a_payer) {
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
        <label class="mb-1 block text-xs font-medium text-text-muted">Net à payer (F CFA)</label>
        <MontantInput v-model="saisie.net_a_payer" />
      </div>
      <div>
        <label class="mb-1 block text-xs font-medium text-text-muted">Indemnité de transport (F CFA)</label>
        <MontantInput v-model="saisie.indemnite_transport" />
      </div>
      <div class="grid grid-cols-2 gap-3">
        <div>
          <label class="mb-1 block text-xs font-medium text-text-muted">Prime (F CFA)</label>
          <MontantInput v-model="saisie.prime" />
        </div>
        <div>
          <label class="mb-1 block text-xs font-medium text-text-muted">Gratification (F CFA)</label>
          <MontantInput v-model="saisie.gratification" />
        </div>
      </div>
      <p class="-mt-2 text-xs text-text-muted">
        La prime et la gratification s'ajoutent au brut imposable : le net final dépasse alors le net saisi.
      </p>
      <div>
        <label class="mb-1 block text-xs font-medium text-text-muted">Nombre de parts</label>
        <select v-model.number="saisie.parts" class="w-full rounded-md border border-border px-3 py-2 text-sm text-text">
          <option v-for="n in nombresDeParts" :key="n" :value="n">{{ n }}</option>
        </select>
      </div>

      <!-- Paramètres -->
      <div class="border-t border-border pt-3">
        <button type="button" class="text-sm font-medium text-text" @click="parametresOuverts = !parametresOuverts">
          {{ parametresOuverts ? "▾" : "▸" }} Paramètres (à confirmer avec votre comptable)
        </button>
        <div v-if="parametresOuverts && parametres" class="mt-3 space-y-4">
          <div class="grid grid-cols-2 gap-3">
            <div v-for="c in champsParametres" :key="c.cle">
              <label class="mb-1 block text-xs font-medium text-text-muted">{{ c.libelle }}</label>
              <input
                type="number"
                step="any"
                min="0"
                :value="valeurChamp(c.cle)"
                class="w-full rounded-md border border-border px-3 py-2 text-sm text-text"
                @input="changerChamp(c.cle, $event)"
              />
            </div>
          </div>

          <div>
            <p class="mb-1 text-xs font-medium text-text-muted">Barème ITS mensuel (taux par tranche)</p>
            <div v-for="(t, i) in parametres.bareme_its" :key="i" class="mb-1 grid grid-cols-2 items-center gap-2 text-sm">
              <div v-if="t.jusqu_a !== null" class="flex items-center gap-1">
                <span class="text-xs text-text-muted">jusqu'à</span>
                <input v-model.number="t.jusqu_a" type="number" min="1" class="w-full rounded-md border border-border px-2 py-1.5 text-sm text-text" @input="parametresModifies = true" />
              </div>
              <span v-else class="text-xs text-text-muted">au-delà</span>
              <div class="flex items-center gap-1">
                <input v-model.number="t.taux" type="number" step="any" min="0" max="100" class="w-full rounded-md border border-border px-2 py-1.5 text-sm text-text" @input="parametresModifies = true" />
                <span class="text-xs text-text-muted">%</span>
              </div>
            </div>
          </div>

          <div>
            <p class="mb-1 text-xs font-medium text-text-muted">Réduction d'impôt pour charges de famille (F CFA par nombre de parts)</p>
            <div class="grid grid-cols-3 gap-2">
              <div v-for="k in clesReductions" :key="k">
                <label class="mb-0.5 block text-xs text-text-muted">{{ k }} part(s)</label>
                <input v-model.number="parametres.reduction_parts[k]" type="number" min="0" class="w-full rounded-md border border-border px-2 py-1.5 text-sm text-text" @input="parametresModifies = true" />
              </div>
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
        <div>
          <p class="font-semibold text-text">{{ nomEntreprise || "Entreprise" }}</p>
          <p class="text-text-muted">{{ employe?.poste || "Fonction" }}</p>
        </div>
        <div class="text-right">
          <p class="font-semibold text-text">{{ employe ? `${employe.prenom} ${employe.nom}` : "Nom de l'employé" }}</p>
          <p class="text-text-muted">{{ libellePeriode }} · {{ saisie.parts }} part{{ saisie.parts > 1 ? "s" : "" }}</p>
        </div>
      </div>

      <p v-if="erreurCalcul" class="rounded-md bg-danger/10 px-3 py-2 text-sm text-danger">{{ erreurCalcul }}</p>
      <p v-else-if="!calcul" class="rounded-md bg-surface-muted px-3 py-6 text-center text-sm text-text-muted">
        Saisissez le net à payer pour voir le bulletin se calculer.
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
              <tr v-for="(l, i) in calcul.lignes" :key="i" class="border-b border-border">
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