<script setup lang="ts">
import { computed, ref } from "vue";
import { useRouter } from "vue-router";

import { useAuth } from "@/core/auth/useAuth";
import BaseDataTable, { type ColonneTable } from "@/core/ui/BaseDataTable.vue";
import { formaterMontant } from "@/core/ui/formatage";
import StatutBadge from "@/core/ui/StatutBadge.vue";
import { messageErreur } from "@/core/api/erreurs";
import { exporterImmobilisations, useListeImmobilisations } from "./api";
import type { Immobilisation } from "./types";

const router = useRouter();
const { contexteActif, aPermission } = useAuth();
const entrepriseId = computed(() => contexteActif.value?.entreprise.id);

const statut = ref<string | null>(null);
const { data: immobilisations, isLoading } = useListeImmobilisations(entrepriseId, statut);

const colonnes: ColonneTable<Immobilisation>[] = [
  { cle: "libelle", libelle: "Libellé" },
  { cle: "categorie", libelle: "Catégorie" },
  { cle: "valeur_origine", libelle: "Valeur d'origine" },
  { cle: "cumul_amortissement", libelle: "Cumul amortissement" },
  { cle: "valeur_nette", libelle: "Valeur résiduelle" },
  { cle: "date_mise_en_service", libelle: "Mise en service" },
  { cle: "ecriture_acquisition_id", libelle: "Écriture d'origine" },
  { cle: "statut", libelle: "Statut" },
];

const exportEnCours = ref(false);
const erreurExport = ref<string | null>(null);
async function exporter(): Promise<void> {
  exportEnCours.value = true;
  erreurExport.value = null;
  try {
    await exporterImmobilisations(entrepriseId, statut.value);
  } catch (e) {
    erreurExport.value = messageErreur(e);
  } finally {
    exportEnCours.value = false;
  }
}

function ouvrir(ligne: Immobilisation): void {
  router.push({ name: "immobilisations.detail", params: { id: ligne.id } });
}

const libellesStatut: Record<string, string> = {
  en_service: "En service",
  cedee: "Cédée",
  reformee: "Réformée",
};
const tonalitesStatut: Record<string, "succes" | "info" | "neutre"> = {
  en_service: "succes",
  cedee: "info",
  reformee: "neutre",
};
</script>

<template>
  <div class="space-y-4">
    <div class="flex items-center justify-between">
      <h1 class="text-lg font-semibold text-text">Immobilisations</h1>
      <div class="flex gap-2">
        <button
          type="button"
          :disabled="exportEnCours"
          class="rounded-md border border-border px-3 py-1.5 text-sm text-text hover:bg-surface-muted disabled:opacity-60"
          @click="exporter"
        >
          {{ exportEnCours ? "Export…" : "Exporter (Excel)" }}
        </button>
      <router-link
        v-if="aPermission('immobilisation.creer')"
        :to="{ name: 'immobilisations.nouvelle' }"
        class="rounded-md bg-primary px-3 py-1.5 text-sm font-medium text-primary-foreground hover:bg-primary-hover"
      >
        Nouvelle immobilisation
      </router-link>
      </div>
    </div>
    <p v-if="erreurExport" class="text-sm text-danger">{{ erreurExport }}</p>
    <p class="text-xs text-text-muted">
      Les acquisitions comptabilisées (comptes 21, 23, 24 dans un journal d'achats ou d'opérations diverses)
      sont reprises automatiquement ici, avec leur plan d'amortissement.
    </p>

    <select v-model="statut" class="rounded-md border border-border px-3 py-2 text-sm text-text">
      <option :value="null">Tous les statuts</option>
      <option value="en_service">En service</option>
      <option value="cedee">Cédées</option>
      <option value="reformee">Réformées</option>
    </select>

    <BaseDataTable
      :colonnes="colonnes"
      :lignes="immobilisations ?? []"
      :chargement="isLoading"
      message-vide="Aucune immobilisation pour le moment."
      @ligne-cliquee="ouvrir"
    >
      <template #cell-categorie="{ valeur }">{{ valeur ?? "—" }}</template>
      <template #cell-valeur_origine="{ valeur }">{{ formaterMontant(valeur as string) }}</template>
      <template #cell-cumul_amortissement="{ valeur }">{{ formaterMontant(valeur as string) || "0" }}</template>
      <template #cell-valeur_nette="{ valeur }">{{ formaterMontant(valeur as string) || "0" }}</template>
      <template #cell-ecriture_acquisition_id="{ ligne }">
        <router-link
          v-if="ligne.ecriture_acquisition_id"
          :to="{ name: 'comptabilite.ecriture', params: { id: ligne.ecriture_acquisition_id } }"
          class="text-primary hover:underline"
          @click.stop
        >
          Voir l'écriture
        </router-link>
        <span v-else class="text-text-muted">Saisie manuelle</span>
      </template>
      <template #cell-statut="{ valeur }">
        <StatutBadge :libelle="libellesStatut[valeur as string]" :tonalite="tonalitesStatut[valeur as string]" />
      </template>
    </BaseDataTable>
  </div>
</template>