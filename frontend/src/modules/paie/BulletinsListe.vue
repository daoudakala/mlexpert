<script setup lang="ts">
import { computed, ref } from "vue";
import { useRouter } from "vue-router";

import { useAuth } from "@/core/auth/useAuth";
import { useExercices } from "@/modules/exercices/api";
import BaseDataTable, { type ColonneTable } from "@/core/ui/BaseDataTable.vue";
import ConfirmDialog from "@/core/ui/ConfirmDialog.vue";
import { messageErreur } from "@/core/api/erreurs";
import { formaterMontant } from "@/core/ui/formatage";
import StatutBadge from "@/core/ui/StatutBadge.vue";
import { useListeBulletins, useListeEmployes, useMutationsBulletins, type FiltresBulletins } from "./api";
import type { Bulletin } from "./types";

const router = useRouter();
const { contexteActif, aPermission } = useAuth();
const entrepriseId = computed(() => contexteActif.value?.entreprise.id);

const { data: employes } = useListeEmployes(entrepriseId, computed(() => ({ actifsSeulement: false })));
const { data: exercices } = useExercices(entrepriseId);

const filtres = ref<FiltresBulletins>({});
const { data: bulletins, isLoading } = useListeBulletins(entrepriseId, filtres);

function libelleEmploye(employeId: string): string {
  const e = employes.value?.find((emp) => emp.id === employeId);
  return e ? `${e.prenom} ${e.nom}` : employeId;
}

const colonnes: ColonneTable<Bulletin>[] = [
  { cle: "employe_id", libelle: "Employé" },
  { cle: "periode_debut", libelle: "Début" },
  { cle: "periode_fin", libelle: "Fin" },
  { cle: "net_a_payer", libelle: "Net à payer" },
  { cle: "statut", libelle: "Statut" },
];

// --- V6 : bulletin inverse (correction d'un bulletin validé) ------------------
const { inverser } = useMutationsBulletins(entrepriseId);
const bulletinAInverser = ref<Bulletin | null>(null);
const inversionOuverte = ref(false);
const erreurAction = ref<string | null>(null);
const messageAction = ref<string | null>(null);

function peutInverser(b: Bulletin): boolean {
  return b.statut === "valide" && !b.est_annule && !b.bulletin_origine_id && aPermission("bulletin.valider");
}
function demanderInversion(b: Bulletin): void {
  bulletinAInverser.value = b;
  inversionOuverte.value = true;
}
async function confirmerInversion(): Promise<void> {
  if (!bulletinAInverser.value) return;
  erreurAction.value = null;
  messageAction.value = null;
  try {
    await inverser.mutateAsync(bulletinAInverser.value.id);
    messageAction.value =
      "Bulletin inverse créé : le bulletin d'origine est annulé. Tu peux maintenant saisir un bulletin corrigé pour la même période.";
  } catch (e) {
    erreurAction.value = messageErreur(e);
  }
  bulletinAInverser.value = null;
}

function peutImprimer(b: Bulletin): boolean {
  return !b.bulletin_origine_id && !!b.calcul;
}

function ouvrir(ligne: Bulletin): void {
  router.push({ name: "paie.bulletin", params: { id: ligne.id } });
}
</script>

<template>
  <div class="space-y-4">
    <div class="flex items-center justify-between">
      <h1 class="text-lg font-semibold text-text">Bulletins de paie</h1>
      <div class="flex gap-2">
        <router-link
          :to="{ name: 'paie.recapitulatif' }"
          class="rounded-md border border-border px-3 py-1.5 text-sm font-medium text-text hover:bg-surface-muted"
        >
          Récapitulatif annuel
        </router-link>
      </div>
      <div v-if="aPermission('bulletin.creer')" class="flex gap-2">
        <router-link
          :to="{ name: 'paie.bulletin.nouveau' }"
          class="rounded-md border border-border px-3 py-1.5 text-sm font-medium text-text hover:bg-surface-muted"
        >
          Saisie manuelle
        </router-link>
        <router-link
          :to="{ name: 'paie.bulletin.calcul' }"
          class="rounded-md bg-primary px-3 py-1.5 text-sm font-medium text-primary-foreground hover:bg-primary-hover"
        >
          Nouveau bulletin (calcul automatique)
        </router-link>
      </div>
    </div>

    <div class="flex flex-wrap gap-4">
      <select v-model="filtres.employeId" class="rounded-md border border-border px-3 py-2 text-sm text-text">
        <option value="">Tous les employés</option>
        <option v-for="e in employes ?? []" :key="e.id" :value="e.id">{{ e.prenom }} {{ e.nom }}</option>
      </select>
      <select v-model="filtres.exerciceId" class="rounded-md border border-border px-3 py-2 text-sm text-text">
        <option value="">Tous les exercices</option>
        <option v-for="ex in exercices ?? []" :key="ex.id" :value="ex.id">{{ ex.date_debut }} → {{ ex.date_fin }}</option>
      </select>
      <select v-model="filtres.statut" class="rounded-md border border-border px-3 py-2 text-sm text-text">
        <option value="">Tous les statuts</option>
        <option value="brouillon">Brouillon</option>
        <option value="valide">Validé</option>
      </select>
    </div>

    <p v-if="erreurAction" class="rounded-md border border-danger px-3 py-2 text-sm text-danger">{{ erreurAction }}</p>
    <p v-if="messageAction" class="rounded-md bg-success-bg px-3 py-2 text-sm text-success">{{ messageAction }}</p>

    <BaseDataTable
      :colonnes="colonnes"
      :lignes="bulletins ?? []"
      :chargement="isLoading"
      message-vide="Aucun bulletin pour le moment."
      @ligne-cliquee="ouvrir"
    >
      <template #cell-employe_id="{ valeur }">{{ libelleEmploye(valeur as string) }}</template>
      <template #cell-net_a_payer="{ ligne, valeur }">
        <span :class="ligne.bulletin_origine_id ? 'text-danger' : ''">
          {{ ligne.bulletin_origine_id ? "− " : "" }}{{ formaterMontant(valeur as string) }}
        </span>
      </template>
      <template #cell-statut="{ ligne, valeur }">
        <div class="flex flex-wrap items-center gap-2">
          <StatutBadge v-if="ligne.bulletin_origine_id" libelle="Bulletin inverse" tonalite="info" />
          <StatutBadge v-else-if="ligne.est_annule" libelle="Annulé" tonalite="neutre" />
          <StatutBadge
            v-else
            :libelle="valeur === 'valide' ? 'Validé' : 'Brouillon'"
            :tonalite="valeur === 'valide' ? 'succes' : 'avertissement'"
          />
          <router-link
            v-if="peutImprimer(ligne)"
            :to="{ name: 'paie.bulletin.impression', params: { id: ligne.id } }"
            class="text-xs text-primary hover:underline"
            @click.stop
          >
            Imprimer
          </router-link>
          <button
            v-if="peutInverser(ligne)"
            type="button"
            class="text-xs text-danger hover:underline"
            @click.stop="demanderInversion(ligne)"
          >
            Bulletin inverse
          </button>
        </div>
      </template>
    </BaseDataTable>

    <ConfirmDialog
      v-model:ouvert="inversionOuverte"
      titre="Créer le bulletin inverse ?"
      message="Un bulletin validé ne se modifie pas : il est annulé par un bulletin inverse (mêmes montants, effet opposé), et son écriture comptable éventuelle est extournée. Cette opération est tracée et ne peut pas être défaite."
      libelle-confirmer="Créer le bulletin inverse"
      dangereux
      @confirmer="confirmerInversion"
    />
  </div>
</template>