<script setup lang="ts">
/**
 * État récapitulatif annuel des salaires (V6), par exercice : un employé par
 * ligne, détail mensuel dépliable, export Excel. Seuls les bulletins validés
 * comptent ; un bulletin corrigé par un bulletin inverse n'est compté ni
 * avec son inverse (effets opposés, somme nulle).
 */
import { computed, ref, watch } from "vue";

import { messageErreur } from "@/core/api/erreurs";
import { useAuth } from "@/core/auth/useAuth";
import { formaterMontant } from "@/core/ui/formatage";
import { useExercices } from "@/modules/exercices/api";
import { exporterRecapitulatifAnnuel, useRecapitulatifAnnuel } from "./api";

const { contexteActif } = useAuth();
const entrepriseId = computed(() => contexteActif.value?.entreprise.id);
const { data: exercices } = useExercices(entrepriseId);

const exerciceId = ref<string>("");
watch(
  exercices,
  (liste) => {
    if (!exerciceId.value && liste?.length) {
      // Par défaut : l'exercice le plus récent.
      exerciceId.value = [...liste].sort((a, b) => b.date_debut.localeCompare(a.date_debut))[0].id;
    }
  },
  { immediate: true },
);

const { data: recap, isLoading, error } = useRecapitulatifAnnuel(entrepriseId, exerciceId);

const deplie = ref<Set<string>>(new Set());
function basculer(id: string): void {
  const s = new Set(deplie.value);
  if (s.has(id)) s.delete(id);
  else s.add(id);
  deplie.value = s;
}
function detailDe(employeId: string) {
  return (recap.value?.detail ?? []).filter((d) => d.employe_id === employeId);
}
function formaterDate(iso: string): string {
  const [a, m, j] = iso.split("-");
  return `${j}/${m}/${a}`;
}

const erreurExport = ref<string | null>(null);
const exportEnCours = ref(false);
async function exporter(): Promise<void> {
  if (!entrepriseId.value || !exerciceId.value) return;
  erreurExport.value = null;
  exportEnCours.value = true;
  try {
    await exporterRecapitulatifAnnuel(entrepriseId.value, exerciceId.value);
  } catch (e) {
    erreurExport.value = messageErreur(e);
  } finally {
    exportEnCours.value = false;
  }
}

const colonnesMontants = [
  { cle: "salaire_brut", libelle: "Gains (brut)" },
  { cle: "brut_imposable", libelle: "Brut imposable" },
  { cle: "cnps_salarie", libelle: "CNPS salarié" },
  { cle: "its_net", libelle: "Impôt net" },
  { cle: "total_retenues", libelle: "Retenues" },
  { cle: "net_a_payer", libelle: "Net payé" },
  { cle: "charges_employeur", libelle: "Charges empl." },
] as const;
</script>

<template>
  <div class="space-y-4">
    <div class="flex flex-wrap items-center justify-between gap-2">
      <h1 class="text-lg font-semibold text-text">Récapitulatif annuel des salaires</h1>
      <div class="flex items-center gap-2">
        <select v-model="exerciceId" class="rounded-md border border-border px-3 py-2 text-sm text-text">
          <option v-for="ex in exercices ?? []" :key="ex.id" :value="ex.id">{{ ex.date_debut }} → {{ ex.date_fin }}</option>
        </select>
        <button
          type="button"
          :disabled="!recap || exportEnCours"
          class="rounded-md border border-border px-3 py-2 text-sm font-medium text-text hover:bg-surface-muted disabled:opacity-60"
          @click="exporter"
        >
          Exporter (Excel)
        </button>
      </div>
    </div>

    <p v-if="erreurExport" class="text-sm text-danger">{{ erreurExport }}</p>
    <p v-if="error" class="text-sm text-danger">{{ messageErreur(error) }}</p>
    <p v-if="isLoading" class="text-sm text-text-muted">Chargement…</p>

    <div v-if="recap" class="overflow-x-auto rounded-lg border border-border bg-surface">
      <table class="w-full text-sm">
        <thead class="text-xs uppercase tracking-wide text-text-muted">
          <tr class="bg-surface-muted">
            <th class="px-3 py-2 text-left font-medium">Employé</th>
            <th class="px-3 py-2 text-right font-medium">Bulletins</th>
            <th v-for="c in colonnesMontants" :key="c.cle" class="px-3 py-2 text-right font-medium">{{ c.libelle }}</th>
            <th class="px-3 py-2 text-right font-medium">Coût total empl.</th>
          </tr>
        </thead>
        <tbody>
          <tr v-if="!recap.lignes.length">
            <td :colspan="colonnesMontants.length + 3" class="px-3 py-6 text-center text-text-muted">
              Aucun bulletin validé sur cet exercice.
            </td>
          </tr>
          <template v-for="l in recap.lignes" :key="l.employe_id">
            <tr class="cursor-pointer border-b border-border hover:bg-surface-muted" @click="basculer(l.employe_id)">
              <td class="px-3 py-2 text-text">
                <span class="mr-1 text-text-muted">{{ deplie.has(l.employe_id) ? "▾" : "▸" }}</span>{{ l.nom }}
                <span class="ml-1 text-xs text-text-muted">{{ l.matricule }}</span>
              </td>
              <td class="px-3 py-2 text-right tabular-nums text-text">{{ l.nb_bulletins }}</td>
              <td v-for="c in colonnesMontants" :key="c.cle" class="px-3 py-2 text-right tabular-nums text-text">{{ formaterMontant(l[c.cle]) }}</td>
              <td class="px-3 py-2 text-right tabular-nums text-text">{{ formaterMontant(l.cout_total_employeur) }}</td>
            </tr>
            <tr v-for="(d, i) in deplie.has(l.employe_id) ? detailDe(l.employe_id) : []" :key="`${l.employe_id}-${i}`" class="border-b border-border bg-surface-muted/50 text-xs">
              <td class="px-3 py-1.5 pl-9 text-text-muted">{{ formaterDate(d.periode_debut) }} → {{ formaterDate(d.periode_fin) }}</td>
              <td></td>
              <td v-for="c in colonnesMontants" :key="c.cle" class="px-3 py-1.5 text-right tabular-nums text-text-muted">{{ formaterMontant(d[c.cle]) }}</td>
              <td></td>
            </tr>
          </template>
          <tr v-if="recap.lignes.length" class="bg-surface-muted font-semibold">
            <td class="px-3 py-2 text-text">Total</td>
            <td class="px-3 py-2 text-right tabular-nums text-text">{{ recap.totaux.nb_bulletins }}</td>
            <td v-for="c in colonnesMontants" :key="c.cle" class="px-3 py-2 text-right tabular-nums text-text">{{ formaterMontant(recap.totaux[c.cle]) }}</td>
            <td class="px-3 py-2 text-right tabular-nums text-text">{{ formaterMontant(recap.totaux.cout_total_employeur) }}</td>
          </tr>
        </tbody>
      </table>
    </div>
  </div>
</template>