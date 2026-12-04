<script setup lang="ts">
/**
 * Inventaire physique (V7) : on saisit, article par article, la quantité
 * COMPTÉE ; le logiciel la compare au stock théorique à la date et affiche
 * l'écart en quantité et en valeur. À la validation, chaque écart est
 * régularisé (mouvement d'ajustement + écriture validée), en une seule
 * opération : si une ligne est refusée, rien n'est enregistré.
 */
import { computed, reactive, ref, watch } from "vue";

import { messageErreur } from "@/core/api/erreurs";
import { useAuth } from "@/core/auth/useAuth";
import { useExerciceActif, libelleExercice } from "@/core/exercice/useExerciceActif";
import ConfirmDialog from "@/core/ui/ConfirmDialog.vue";
import { formaterMontant } from "@/core/ui/formatage";
import { useApercuInventaire, useCreerInventaireLot } from "./api";
import type { InventairePhysique } from "./types";

const { contexteActif, aPermission } = useAuth();
const entrepriseId = computed(() => contexteActif.value?.entreprise.id);
const { exerciceId, exercice, estCloture } = useExerciceActif();

function aujourdhui(): string {
  const d = new Date();
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
}
// Par défaut : aujourd'hui si c'est dans l'exercice actif, sinon sa fin.
const dateInventaire = ref(aujourdhui());
watch(
  exercice,
  (e) => {
    if (!e) return;
    if (dateInventaire.value < e.date_debut || dateInventaire.value > e.date_fin) dateInventaire.value = e.date_fin;
  },
  { immediate: true },
);
const dateHorsExercice = computed(
  () => !!exercice.value && (dateInventaire.value < exercice.value.date_debut || dateInventaire.value > exercice.value.date_fin),
);

const { data: apercu, isPending, error: erreurApercu } = useApercuInventaire(
  entrepriseId,
  exerciceId,
  dateInventaire,
);
const creer = useCreerInventaireLot(entrepriseId);

const comptees = reactive<Record<string, string>>({});
watch([exerciceId, dateInventaire], () => {
  for (const k of Object.keys(comptees)) delete comptees[k];
});

const nombre = (v: string | undefined): number | null => {
  if (v === undefined || v.trim() === "") return null;
  const n = Number(v.replace(",", "."));
  return Number.isFinite(n) && n >= 0 ? n : null;
};

const lignes = computed(() =>
  (apercu.value ?? []).map((a) => {
    const physique = nombre(comptees[a.article_id]);
    const theorique = Number(a.quantite_theorique);
    const ecart = physique === null ? null : Math.round((physique - theorique) * 1000) / 1000;
    // Valeur INDICATIVE (écart × coût moyen) : la valeur définitive est celle du mouvement d'ajustement.
    const valeur = ecart === null ? null : Math.round(ecart * Number(a.cout_unitaire));
    return { ...a, physique, theorique, ecart, valeur };
  }),
);
const lignesComptees = computed(() => lignes.value.filter((l) => l.physique !== null));
const totalSurplus = computed(() => lignesComptees.value.reduce((s, l) => s + Math.max(0, l.valeur ?? 0), 0));
const totalManquant = computed(() => lignesComptees.value.reduce((s, l) => s + Math.min(0, l.valeur ?? 0), 0));
const nbEcarts = computed(() => lignesComptees.value.filter((l) => (l.ecart ?? 0) !== 0).length);

const confirmation = ref(false);
const erreur = ref<string | null>(null);
const resultat = ref<InventairePhysique[] | null>(null);
const peutValider = computed(
  () => lignesComptees.value.length > 0 && !dateHorsExercice.value && !estCloture.value && aPermission("inventaire_physique.creer"),
);

async function valider(): Promise<void> {
  if (!exerciceId.value) return;
  erreur.value = null;
  resultat.value = null;
  try {
    resultat.value = await creer.mutateAsync({
      exercice_id: exerciceId.value,
      date_inventaire: dateInventaire.value,
      lignes: lignesComptees.value.map((l) => ({ article_id: l.article_id, quantite_physique: String(l.physique) })),
    });
    for (const k of Object.keys(comptees)) delete comptees[k];
  } catch (e) {
    erreur.value = messageErreur(e);
  }
}

const valeurRegularisee = computed(() => (resultat.value ?? []).reduce((s, i) => s + Number(i.valeur_ecart ?? 0), 0));
function classeEcart(v: number | null): string {
  return v === null || v === 0 ? "text-text-muted" : v > 0 ? "text-success" : "text-danger";
}
function signe(v: number): string {
  return v > 0 ? "+ " : v < 0 ? "− " : "";
}
const champ =
  "rounded-md border border-border bg-surface px-3 py-1.5 text-sm text-text focus:outline-none focus:ring-2 focus:ring-primary/40";
</script>

<template>
  <div class="space-y-5">
    <div class="flex flex-wrap items-start justify-between gap-3">
      <div>
        <p class="text-xs font-medium uppercase tracking-wide text-text-muted">Stocks</p>
        <h1 class="text-xl font-semibold text-text">Inventaire physique</h1>
        <p class="mt-0.5 text-xs text-text-muted">
          Saisissez la quantité comptée de chaque article : l'écart avec le stock théorique est calculé pour vous.
        </p>
      </div>
      <router-link :to="{ name: 'stocks.liste' }" class="rounded-md border border-border px-3 py-1.5 text-sm text-text hover:bg-surface-muted">
        Retour aux stocks
      </router-link>
    </div>

    <div class="flex flex-wrap items-end gap-4 rounded-lg border border-border bg-surface p-4">
      <div>
        <label class="mb-1 block text-xs font-medium text-text-muted">Date de l'inventaire</label>
        <input
          v-model="dateInventaire"
          type="date"
          :min="exercice?.date_debut"
          :max="exercice?.date_fin"
          :class="champ"
        />
      </div>
      <p v-if="exercice" class="text-xs text-text-muted">Exercice actif : {{ libelleExercice(exercice) }}</p>
    </div>

    <p v-if="dateHorsExercice" class="rounded-md border border-warning bg-warning-bg px-3 py-2 text-sm text-text">
      La date choisie est hors de l'exercice actif : choisissez une date comprise dans {{ exercice ? libelleExercice(exercice) : "l'exercice" }}.
    </p>
    <p v-if="estCloture" class="rounded-md border border-warning bg-warning-bg px-3 py-2 text-sm text-text">
      Cet exercice est clôturé : l'inventaire est en lecture seule.
    </p>
    <p v-if="erreurApercu" class="text-sm text-danger">{{ messageErreur(erreurApercu) }}</p>

    <div class="overflow-x-auto rounded-lg border border-border bg-surface">
      <table class="w-full text-sm">
        <thead class="text-xs uppercase tracking-wide text-text-muted">
          <tr class="bg-surface-muted">
            <th class="px-3 py-2 text-left font-medium">Article</th>
            <th class="px-3 py-2 text-right font-medium">Stock théorique</th>
            <th class="px-3 py-2 text-right font-medium">Coût unitaire</th>
            <th class="px-3 py-2 text-right font-medium">Quantité comptée</th>
            <th class="px-3 py-2 text-right font-medium">Écart (qté)</th>
            <th class="px-3 py-2 text-right font-medium">Écart (valeur)</th>
          </tr>
        </thead>
        <tbody>
          <tr v-if="isPending"><td colspan="6" class="px-3 py-6 text-center text-text-muted">Chargement…</td></tr>
          <tr v-else-if="!lignes.length">
            <td colspan="6" class="px-3 py-6 text-center text-text-muted">Aucun article actif à inventorier.</td>
          </tr>
          <tr v-for="l in lignes" :key="l.article_id" class="border-t border-border">
            <td class="px-3 py-2 text-text">
              <span class="font-medium">{{ l.code }}</span> · {{ l.libelle }}
            </td>
            <td class="px-3 py-2 text-right tabular-nums text-text">{{ l.theorique }} {{ l.unite }}</td>
            <td class="px-3 py-2 text-right tabular-nums text-text-muted">{{ formaterMontant(l.cout_unitaire) || "0" }}</td>
            <td class="px-3 py-2 text-right">
              <input
                v-model="comptees[l.article_id]"
                type="text"
                inputmode="decimal"
                placeholder="—"
                :disabled="estCloture"
                :class="champ"
                class="w-28 text-right"
              />
            </td>
            <td class="px-3 py-2 text-right tabular-nums" :class="classeEcart(l.ecart)">
              {{ l.ecart === null ? "" : `${signe(l.ecart)}${Math.abs(l.ecart)}` }}
            </td>
            <td class="px-3 py-2 text-right tabular-nums" :class="classeEcart(l.valeur)">
              {{ l.valeur === null ? "" : `${signe(l.valeur)}${formaterMontant(Math.abs(l.valeur)) || "0"}` }}
            </td>
          </tr>
        </tbody>
      </table>
    </div>

    <div class="grid gap-3 sm:grid-cols-3">
      <div class="rounded-lg bg-primary/10 p-3">
        <p class="text-xs text-text-muted">Articles comptés · avec écart</p>
        <p class="mt-1 text-lg font-semibold tabular-nums text-text">{{ lignesComptees.length }} · {{ nbEcarts }}</p>
      </div>
      <div class="rounded-lg bg-primary/10 p-3">
        <p class="text-xs text-text-muted">Surplus (valeur indicative)</p>
        <p class="mt-1 text-lg font-semibold tabular-nums text-success">+ {{ formaterMontant(totalSurplus) || "0" }} F</p>
      </div>
      <div class="rounded-lg bg-primary/10 p-3">
        <p class="text-xs text-text-muted">Manquants (valeur indicative)</p>
        <p class="mt-1 text-lg font-semibold tabular-nums text-danger">− {{ formaterMontant(Math.abs(totalManquant)) || "0" }} F</p>
      </div>
    </div>
    <p class="text-xs text-text-muted">
      Les valeurs ci-dessus sont indicatives (écart × coût moyen). La valeur définitive est celle de l'écriture de
      régularisation, générée et validée à la validation de l'inventaire.
    </p>

    <p v-if="erreur" class="rounded-md border border-danger px-3 py-2 text-sm text-danger">{{ erreur }}</p>
    <div v-if="resultat" class="rounded-md bg-success-bg px-3 py-2 text-sm text-success">
      Inventaire validé : {{ resultat.length }} article(s) compté(s), {{ resultat.filter((i) => Number(i.ecart) !== 0).length }}
      régularisé(s). Écart total en valeur : {{ signe(valeurRegularisee) }}{{ formaterMontant(Math.abs(valeurRegularisee)) || "0" }} F.
    </div>

    <div class="flex justify-end">
      <button
        type="button"
        :disabled="!peutValider || creer.isPending.value"
        class="rounded-md bg-primary px-3 py-1.5 text-sm font-medium text-primary-foreground hover:bg-primary-hover disabled:opacity-60"
        @click="confirmation = true"
      >
        Valider l'inventaire
      </button>
    </div>

    <ConfirmDialog
      v-model:ouvert="confirmation"
      titre="Valider l'inventaire physique ?"
      :message="`Les ${nbEcarts} écart(s) constaté(s) seront régularisés : mouvements de stock d'ajustement et écritures comptables validées. Si une ligne est refusée, rien n'est enregistré.`"
      libelle-confirmer="Valider et régulariser"
      @confirmer="valider"
    />
  </div>
</template>