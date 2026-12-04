<script setup lang="ts">
/**
 * Trésorerie : vue unique « Comptes bancaires ». Chaque compte de banque
 * (52x) ou de caisse (57x) du plan comptable y apparaît automatiquement
 * (le backend les rattache à la lecture), avec son solde actuel.
 */
import { computed, reactive, ref } from "vue";

import { messageErreur } from "@/core/api/erreurs";
import { useAuth } from "@/core/auth/useAuth";
import { useExerciceActif } from "@/core/exercice/useExerciceActif";
import BaseDataTable, { type ColonneTable } from "@/core/ui/BaseDataTable.vue";
import BoutonAction from "@/core/ui/BoutonAction.vue";
import ConfirmDialog from "@/core/ui/ConfirmDialog.vue";
import { formaterMontant } from "@/core/ui/formatage";
import StatutBadge from "@/core/ui/StatutBadge.vue";
import InventaireCaisseDialog from "./InventaireCaisseDialog.vue";
import { useListeComptesBancaires, useMutationsComptesBancaires } from "./api";
import type { CompteBancaireResume } from "./types";

const { contexteActif, aPermission } = useAuth();
const entrepriseId = computed(() => contexteActif.value?.entreprise.id);

const actifsSeulement = ref(true);
const recherche = ref("");
const { exerciceId } = useExerciceActif();
// Changer d'exercice recharge la liste : chaque exercice n'affiche que ses données.
const { data: comptes, isPending } = useListeComptesBancaires(
  entrepriseId,
  actifsSeulement,
  exerciceId,
);
const { desactiver, reactiver, modifier } = useMutationsComptesBancaires(entrepriseId);

const erreurAction = ref<string | null>(null);

// --- V7 : inventaire de caisse ------------------------------------------------
const inventaireOuvert = ref(false);
const caisseInventoriee = ref<CompteBancaireResume | null>(null);
function ouvrirInventaire(c: CompteBancaireResume): void {
  caisseInventoriee.value = c;
  inventaireOuvert.value = true;
}

const lignes = computed(() => {
  const q = recherche.value.trim().toLowerCase();
  const liste = comptes.value ?? [];
  if (!q) return liste;
  return liste.filter((c) =>
    [c.libelle, c.banque, c.numero_compte, c.numero_compte_comptable, c.journal_code]
      .filter(Boolean)
      .some((v) => String(v).toLowerCase().includes(q)),
  );
});

// --- Indicateurs ---------------------------------------------------------

const soldeTotal = computed(() =>
  (comptes.value ?? []).filter((c) => c.actif).reduce((s, c) => s + Number(c.solde_actuel), 0),
);
const nombreActifs = computed(() => (comptes.value ?? []).filter((c) => c.actif).length);
const colonnes: ColonneTable<CompteBancaireResume>[] = [
  { cle: "libelle", libelle: "Libellé" },
  { cle: "banque", libelle: "Banque" },
  { cle: "numero_compte", libelle: "N° compte" },
  { cle: "solde_ouverture", libelle: "Solde initial" },
  { cle: "solde_actuel", libelle: "Solde actuel" },
  { cle: "actif", libelle: "Statut" },
];

// --- Désactivation / réactivation ----------------------------------------

const confirmationOuverte = ref(false);
const aDesactiver = ref<CompteBancaireResume | null>(null);

function demanderDesactivation(c: CompteBancaireResume): void {
  aDesactiver.value = c;
  confirmationOuverte.value = true;
}

async function confirmerDesactivation(): Promise<void> {
  if (!aDesactiver.value) return;
  erreurAction.value = null;
  try {
    await desactiver.mutateAsync(aDesactiver.value.id);
  } catch (e) {
    erreurAction.value = messageErreur(e);
  }
}

async function reactiverCompte(c: CompteBancaireResume): Promise<void> {
  erreurAction.value = null;
  try {
    await reactiver.mutateAsync(c.id);
  } catch (e) {
    erreurAction.value = messageErreur(e);
  }
}

// --- Modification ------------------------------------------------------------

const edition = ref<CompteBancaireResume | null>(null);
const formulaire = reactive({ libelle: "", banque: "", numero_compte: "", iban: "", solde_initial: 0 });

function ouvrirEdition(c: CompteBancaireResume): void {
  edition.value = c;
  formulaire.libelle = c.libelle;
  formulaire.banque = c.banque ?? "";
  formulaire.numero_compte = c.numero_compte ?? "";
  formulaire.iban = c.iban ?? "";
  formulaire.solde_initial = Number(c.solde_initial);
  erreurAction.value = null;
}

async function enregistrer(): Promise<void> {
  if (!edition.value) return;
  try {
    await modifier.mutateAsync({
      id: edition.value.id,
      donnees: {
        libelle: formulaire.libelle.trim(),
        banque: formulaire.banque.trim() || null,
        numero_compte: formulaire.numero_compte.trim() || null,
        iban: formulaire.iban.trim() || null,
        solde_initial: Number(formulaire.solde_initial) || 0,
      },
    });
    edition.value = null;
  } catch (e) {
    erreurAction.value = messageErreur(e);
  }
}

const champ =
  "w-full rounded-md border border-border bg-surface px-3 py-1.5 text-sm text-text focus:outline-none focus:ring-2 focus:ring-primary/40";
</script>

<template>
  <div class="space-y-5">
    <div class="flex flex-wrap items-start justify-between gap-3">
      <div>
        <p class="text-xs font-medium uppercase tracking-wide text-text-muted">Trésorerie</p>
        <h1 class="text-xl font-semibold text-text">Comptes bancaires</h1>
        <p class="mt-0.5 text-xs text-text-muted">
          Les comptes de banque (52) et de caisse (57) du plan comptable apparaissent ici automatiquement.
        </p>
      </div>
    </div>

    <div class="grid gap-3 sm:grid-cols-2">
      <div class="rounded-lg border border-border bg-surface p-4">
        <p class="text-xs text-text-muted">Solde total (exercice sélectionné)</p>
        <p
          class="mt-1 text-2xl font-semibold tabular-nums"
          :class="soldeTotal < 0 ? 'text-danger' : 'text-text'"
        >
          {{ formaterMontant(soldeTotal) || "0" }}
        </p>
      </div>
      <div class="rounded-lg border border-border bg-surface p-4">
        <p class="text-xs text-text-muted">Comptes actifs</p>
        <p class="mt-1 text-2xl font-semibold tabular-nums text-text">{{ nombreActifs }}</p>
      </div>
    </div>

    <div class="flex flex-wrap items-center gap-4">
      <label class="flex items-center gap-2 text-sm text-text-muted">
        <input v-model="actifsSeulement" type="checkbox" />
        Actifs seulement
      </label>
      <input
        v-model="recherche"
        placeholder="Rechercher (libellé, banque, n° de compte)…"
        class="w-72 rounded-md border border-border bg-surface px-3 py-1.5 text-sm text-text focus:outline-none focus:ring-2 focus:ring-primary/40"
      />
    </div>

    <p v-if="erreurAction" class="text-sm text-danger">{{ erreurAction }}</p>

    <BaseDataTable
      :colonnes="colonnes"
      :lignes="lignes"
      :chargement="isPending"
      message-vide="Aucun compte de banque ou de caisse. Créez un compte 52xxxx ou 57xxxx dans le plan comptable : il apparaîtra ici."
    >
      <template #cell-libelle="{ ligne }">
        <router-link
          :to="{ name: 'tresorerie.compte-bancaire', params: { id: ligne.id } }"
          class="font-medium text-primary hover:underline"
        >
          {{ ligne.libelle }}
        </router-link>
        <p class="text-xs text-text-muted">
          {{ ligne.numero_compte_comptable }} · {{ ligne.type_compte === "caisse" ? "Caisse" : "Banque" }}
          <template v-if="ligne.journal_code"> · journal {{ ligne.journal_code }}</template>
        </p>
      </template>
      <template #cell-banque="{ valeur }">{{ valeur ?? "—" }}</template>
      <template #cell-numero_compte="{ valeur }">{{ valeur ?? "—" }}</template>
      <template #cell-solde_ouverture="{ valeur }">{{ formaterMontant(valeur as string) || "0" }}</template>
      <template #cell-solde_actuel="{ ligne }">
        <span class="font-semibold tabular-nums" :class="Number(ligne.solde_actuel) < 0 ? 'text-danger' : ''">
          {{ formaterMontant(ligne.solde_actuel) || "0" }}
        </span>
      </template>
      <template #cell-actif="{ ligne }">
        <div class="flex flex-wrap items-center gap-1.5">
          <StatutBadge :libelle="ligne.actif ? 'Actif' : 'Désactivé'" :tonalite="ligne.actif ? 'succes' : 'neutre'" />
          <BoutonAction
            v-if="ligne.type_compte === 'caisse' && ligne.actif && aPermission('compte_bancaire.creer')"
            variante="primaire"
            @click="ouvrirInventaire(ligne)"
          >
            Inventaire de caisse
          </BoutonAction>
          <BoutonAction v-if="aPermission('compte_bancaire.creer')" icone="modifier" @click="ouvrirEdition(ligne)">
            Modifier
          </BoutonAction>
          <BoutonAction
            v-if="ligne.actif && aPermission('compte_bancaire.archiver')"
            variante="danger"
            icone="desactiver"
            @click="demanderDesactivation(ligne)"
          >
            Désactiver
          </BoutonAction>
          <BoutonAction
            v-if="!ligne.actif && aPermission('compte_bancaire.archiver')"
            variante="primaire"
            icone="reactiver"
            @click="reactiverCompte(ligne)"
          >
            Réactiver
          </BoutonAction>
        </div>
      </template>
    </BaseDataTable>

    <InventaireCaisseDialog
      v-if="caisseInventoriee"
      v-model:ouvert="inventaireOuvert"
      :entreprise-id="entrepriseId"
      :compte-comptable-id="caisseInventoriee.compte_comptable_id"
      :libelle-compte="`${caisseInventoriee.libelle} · ${caisseInventoriee.numero_compte_comptable ?? ''}`"
    />

    <ConfirmDialog
      v-model:ouvert="confirmationOuverte"
      titre="Désactiver ce compte bancaire ?"
      :message="`« ${aDesactiver?.libelle} » n'apparaîtra plus dans les listes actives. Ses écritures sont conservées.`"
      libelle-confirmer="Désactiver"
      dangereux
      @confirmer="confirmerDesactivation"
    />

    <Teleport to="body">
      <div
        v-if="edition"
        class="fixed inset-0 z-50 flex items-center justify-center bg-black/40 p-4"
        @click.self="edition = null"
      >
        <form class="w-full max-w-md space-y-3 rounded-lg bg-surface p-5 shadow-xl" @submit.prevent="enregistrer">
          <h2 class="text-base font-semibold text-text">Modifier le compte bancaire</h2>
          <div>
            <label class="mb-1 block text-xs font-medium text-text-muted">Libellé</label>
            <input v-model="formulaire.libelle" required minlength="2" :class="champ" />
          </div>
          <div class="grid grid-cols-2 gap-3">
            <div>
              <label class="mb-1 block text-xs font-medium text-text-muted">Banque</label>
              <input v-model="formulaire.banque" :class="champ" />
            </div>
            <div>
              <label class="mb-1 block text-xs font-medium text-text-muted">N° de compte</label>
              <input v-model="formulaire.numero_compte" :class="champ" />
            </div>
          </div>
          <div>
            <label class="mb-1 block text-xs font-medium text-text-muted">IBAN</label>
            <input v-model="formulaire.iban" :class="champ" />
          </div>
          <div>
            <label class="mb-1 block text-xs font-medium text-text-muted">Solde initial (1er exercice, sans à-nouveau)</label>
            <input v-model.number="formulaire.solde_initial" type="number" step="0.01" :class="champ" />
            <p class="mt-1 text-xs text-text-muted">
              Pris en compte seulement tant que l'exercice n'a pas d'écriture « À nouveau » sur ce compte.
            </p>
          </div>
          <p v-if="erreurAction" class="text-sm text-danger">{{ erreurAction }}</p>
          <div class="flex justify-end gap-2 pt-1">
            <button
              type="button"
              class="rounded-md border border-border px-3 py-1.5 text-sm text-text hover:bg-surface-muted"
              @click="edition = null"
            >
              Annuler
            </button>
            <button
              type="submit"
              class="rounded-md bg-primary px-3 py-1.5 text-sm font-medium text-primary-foreground hover:bg-primary-hover disabled:opacity-60"
              :disabled="modifier.isPending.value"
            >
              Enregistrer
            </button>
          </div>
        </form>
      </div>
    </Teleport>
  </div>
</template>