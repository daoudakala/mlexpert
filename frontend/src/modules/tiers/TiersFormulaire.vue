<script setup lang="ts">
/**
 * Création et modification d'un tiers (la route porte un `:id` optionnel).
 *
 * Un tiers est un client, un fournisseur, ou les deux, et il est TOUJOURS
 * rattaché à un compte général de regroupement : 41x pour un client (ex.
 * 411), 40x pour un fournisseur (ex. 401). Ce lien est obligatoire à la
 * création : c'est lui qui fait alimenter le compte collectif par les
 * écritures du tiers et qui permet de rapprocher la balance auxiliaire de
 * la balance générale.
 *
 * Fiche volontairement réduite : code et raison sociale seulement (NIF,
 * RCCM, adresse, email, téléphone, délai de paiement et plafond de crédit
 * ne sont plus saisis ici).
 *
 * V6 : client OU fournisseur (aucun rôle présélectionné) ; le code commence par la
 * racine du compte de regroupement (préremplie à la sélection du compte).
 * V7 : racine à 3 chiffres suivie du numéro séquentiel du tiers (ex. 411001).
 *
 * En édition, `code` n'est pas modifiable (identifiant stable) et les
 * comptes de regroupement s'enregistrent via leur propre bloc (route PUT
 * séparée côté backend, qui remplace toujours les deux valeurs ensemble).
 */
import { computed, reactive, ref, watch } from "vue";
import { useRoute, useRouter } from "vue-router";

import { useComptesEntreprise } from "@/modules/comptabilite/api";
import { useAuth } from "@/core/auth/useAuth";
import { messageErreur } from "@/core/api/erreurs";
import BaseFormulaire from "@/core/ui/BaseFormulaire.vue";
import ConfirmDialog from "@/core/ui/ConfirmDialog.vue";
import { useMutationsTiers, useProchainCode, useTiers } from "./api";

const route = useRoute();
const router = useRouter();
const { contexteActif } = useAuth();
const entrepriseId = computed(() => contexteActif.value?.entreprise.id);

const tiersId = computed(() => (route.params.id as string) || null);
const enEdition = computed(() => tiersId.value !== null);

const { data: tiersExistant } = useTiers(entrepriseId, tiersId);
const { data: comptes } = useComptesEntreprise(entrepriseId, computed(() => ({ limite: 5000 })));
const { creer, modifier, modifierComptesCollectifs, desactiver, reactiver } =
  useMutationsTiers(entrepriseId);

type Role = "" | "client" | "fournisseur";

const formulaire = reactive({
  code: "",
  raison_sociale: "",
  // V6 : aucun rôle présélectionné ; client OU fournisseur, jamais les deux.
  role: "" as Role,
  compte_id: "" as string,
});

// --- Comptes de regroupement proposés -----------------------------------------

const comptesProposes = computed(() => {
  if (!formulaire.role) return [];
  const prefixe = formulaire.role === "client" ? "41" : "40";
  return (comptes.value ?? [])
    .filter((c) => c.numero.startsWith(prefixe) && (c.actif || c.id === formulaire.compte_id))
    .sort((a, b) => a.numero.localeCompare(b.numero));
});

// V7 : la racine du code comporte toujours 3 chiffres (411 client, 401 fournisseur),
// même si le compte de regroupement en a 6 (411100 → 411).
function radical(numero: string): string {
  return numero.slice(0, 3);
}

// Changer de rôle invalide le compte choisi (autre famille 41x / 40x).
function choisirRole(role: Role): void {
  if (formulaire.role === role) return;
  formulaire.role = role;
  formulaire.compte_id = "";
}

const { data: prochainCode } = useProchainCode(
  entrepriseId,
  computed(() => (enEdition.value ? "" : formulaire.compte_id)),
  computed(() => formulaire.role),
);

// V7 : le code est laissé vide par défaut → numérotation automatique côté serveur
// (ex. 411001, 411002…). On peut aussi saisir un code (numéro ou abréviation).

watch(
  tiersExistant,
  (t) => {
    if (!t) return;
    formulaire.code = t.code;
    formulaire.raison_sociale = t.raison_sociale;
    if (t.compte_collectif_client_id) {
      formulaire.role = "client";
      formulaire.compte_id = t.compte_collectif_client_id;
    } else if (t.compte_collectif_fournisseur_id) {
      formulaire.role = "fournisseur";
      formulaire.compte_id = t.compte_collectif_fournisseur_id;
    }
  },
  { immediate: true },
);

// --- Validation commune aux deux blocs ----------------------------------------

function erreurComptesRegroupement(): string | null {
  if (!formulaire.role) return "Choisissez si le tiers est un client ou un fournisseur.";
  if (!formulaire.compte_id) {
    return formulaire.role === "client"
      ? "Choisissez le compte de regroupement client (41x, ex. 411)."
      : "Choisissez le compte de regroupement fournisseur (40x, ex. 401).";
  }
  return null;
}

// V7 : code = racine à 3 chiffres + numéro séquentiel ou abréviation (lettres/chiffres).
function erreurCode(): string | null {
  const compte = comptesProposes.value.find((c) => c.id === formulaire.compte_id);
  if (!compte) return null;
  const racine = radical(compte.numero);
  const code = formulaire.code.trim();
  if (code === "") return null; // numérotation automatique
  if (!code.startsWith(racine) || !/^[A-Za-z0-9]+$/.test(code.slice(racine.length))) {
    return `Le code doit être la racine ${racine} suivie du numéro ou de l'abréviation du tiers, sans espace (ex. ${racine}001 ou ${racine}ITC).`;
  }
  return null;
}

function comptesChoisis() {
  return {
    compte_collectif_client_id: formulaire.role === "client" ? formulaire.compte_id : null,
    compte_collectif_fournisseur_id: formulaire.role === "fournisseur" ? formulaire.compte_id : null,
  };
}

// --- Enregistrement -------------------------------------------------------------

const erreur = ref<string | null>(null);
const enEnvoi = computed(() => creer.isPending.value || modifier.isPending.value);

async function soumettre(): Promise<void> {
  erreur.value = null;

  if (!enEdition.value) {
    const probleme = erreurComptesRegroupement() ?? erreurCode();
    if (probleme) {
      erreur.value = probleme;
      return;
    }
  }

  try {
    if (enEdition.value) {
      await modifier.mutateAsync({
        id: tiersId.value!,
        donnees: { raison_sociale: formulaire.raison_sociale },
      });
    } else {
      await creer.mutateAsync({
        code: formulaire.code,
        raison_sociale: formulaire.raison_sociale,
        ...comptesChoisis(),
      });
    }
    router.push({ name: "tiers.liste" });
  } catch (e) {
    erreur.value = messageErreur(e);
  }
}

const enEnvoiComptes = computed(() => modifierComptesCollectifs.isPending.value);
const erreurComptes = ref<string | null>(null);
const confirmeComptes = ref(false);

async function enregistrerComptesCollectifs(): Promise<void> {
  erreurComptes.value = null;
  confirmeComptes.value = false;
  const probleme = erreurComptesRegroupement();
  if (probleme) {
    erreurComptes.value = probleme;
    return;
  }
  try {
    await modifierComptesCollectifs.mutateAsync({ id: tiersId.value!, donnees: comptesChoisis() });
    confirmeComptes.value = true;
  } catch (e) {
    erreurComptes.value = messageErreur(e);
  }
}

const confirmationArchivage = ref(false);

async function basculerActivation(): Promise<void> {
  if (!tiersExistant.value) return;
  if (tiersExistant.value.actif) {
    confirmationArchivage.value = true;
  } else {
    await reactiver.mutateAsync(tiersId.value!);
  }
}

async function confirmerDesactivation(): Promise<void> {
  await desactiver.mutateAsync(tiersId.value!);
}
</script>

<template>
  <div class="max-w-2xl space-y-6">
    <h1 class="text-lg font-semibold text-text">
      {{ enEdition ? `Tiers ${tiersExistant?.code ?? ""}` : "Nouveau tiers" }}
    </h1>

    <BaseFormulaire
      :titre="enEdition ? 'Informations' : 'Créer un tiers'"
      :erreur="erreur"
      :en-envoi="enEnvoi"
      @soumettre="soumettre"
      @annuler="router.push({ name: 'tiers.liste' })"
    >
      <div v-if="!enEdition">
        <label class="mb-1 block text-sm font-medium text-text">Code (facultatif)</label>
        <input
          v-model="formulaire.code"
          maxlength="30"
          :placeholder="prochainCode ? `Automatique : ${prochainCode}` : 'Automatique (ex. 411001)'"
          class="w-full rounded-md border border-border px-3 py-2 text-text"
        />
        <p class="mt-1 text-xs text-text-muted">
          Laissez vide : le prochain numéro libre est attribué<template v-if="prochainCode"> (<strong>{{ prochainCode }}</strong>)</template><template v-else> (racine à 3 chiffres + numéro, ex. 411001)</template>.
          Vous pouvez aussi saisir votre propre code (ex. 411ITC).
        </p>
      </div>

      <div>
        <label class="mb-1 block text-sm font-medium text-text">Raison sociale</label>
        <input
          v-model="formulaire.raison_sociale"
          required
          minlength="2"
          class="w-full rounded-md border border-border px-3 py-2 text-text"
        />
      </div>

      <!-- Création : rôle et compte de regroupement (obligatoires) -->
      <fieldset v-if="!enEdition" class="space-y-4">
        <legend class="text-sm font-medium text-text">Compte de regroupement (obligatoire)</legend>
        <p class="text-sm text-text-muted">
          Le tiers est rattaché à un compte général : les écritures du tiers alimentent ce compte.
        </p>

        <div class="space-y-3">
          <div class="flex gap-6 text-sm text-text">
            <label class="flex items-center gap-2">
              <input type="radio" :checked="formulaire.role === 'client'" @change="choisirRole('client')" />
              Client (compte 41x)
            </label>
            <label class="flex items-center gap-2">
              <input type="radio" :checked="formulaire.role === 'fournisseur'" @change="choisirRole('fournisseur')" />
              Fournisseur (compte 40x)
            </label>
          </div>
          <select
            v-model="formulaire.compte_id"
            :disabled="!formulaire.role"
            class="w-full rounded-md border border-border px-3 py-2 text-text disabled:opacity-50"
          >
            <option value="" disabled>{{ formulaire.role ? "— Choisir le compte —" : "— Choisir d'abord client ou fournisseur —" }}</option>
            <option v-for="c in comptesProposes" :key="c.id" :value="c.id">
              {{ c.numero }} — {{ c.libelle }}
            </option>
          </select>
          <p v-if="formulaire.role && comptesProposes.length === 0" class="text-xs text-danger">
            Aucun compte {{ formulaire.role === "client" ? "41x" : "40x" }} dans le plan comptable : importez ou créez
            d'abord le compte {{ formulaire.role === "client" ? "411" : "401" }}.
          </p>
          <p class="text-xs text-text-muted">
            Un tiers est client OU fournisseur. Son code se compose de la racine à 3 chiffres du compte choisi suivie d'un numéro séquentiel ou d'une abréviation (ex. 411001, 411ITC).
          </p>
        </div>
      </fieldset>
    </BaseFormulaire>

    <template v-if="enEdition && tiersExistant">
      <div class="space-y-4 rounded-lg border border-border bg-surface p-6">
        <h2 class="text-base font-semibold text-text">Compte de regroupement</h2>
        <div class="space-y-3">
          <div class="flex gap-6 text-sm text-text">
            <label class="flex items-center gap-2">
              <input type="radio" :checked="formulaire.role === 'client'" @change="choisirRole('client')" />
              Client (compte 41x)
            </label>
            <label class="flex items-center gap-2">
              <input type="radio" :checked="formulaire.role === 'fournisseur'" @change="choisirRole('fournisseur')" />
              Fournisseur (compte 40x)
            </label>
          </div>
          <select
            v-model="formulaire.compte_id"
            :disabled="!formulaire.role"
            class="w-full rounded-md border border-border px-3 py-2 text-text disabled:opacity-50"
          >
            <option value="" disabled>{{ formulaire.role ? "— Choisir le compte —" : "— Choisir d'abord client ou fournisseur —" }}</option>
            <option v-for="c in comptesProposes" :key="c.id" :value="c.id">
              {{ c.numero }} — {{ c.libelle }}
            </option>
          </select>
          <p v-if="formulaire.role && comptesProposes.length === 0" class="text-xs text-danger">
            Aucun compte {{ formulaire.role === "client" ? "41x" : "40x" }} dans le plan comptable : importez ou créez
            d'abord le compte {{ formulaire.role === "client" ? "411" : "401" }}.
          </p>
          <p class="text-xs text-text-muted">
            Un tiers est client OU fournisseur. Son code se compose de la racine à 3 chiffres du compte choisi suivie d'un numéro séquentiel ou d'une abréviation (ex. 411001, 411ITC).
          </p>
        </div>
        <p v-if="erreurComptes" class="text-sm text-danger">{{ erreurComptes }}</p>
        <p v-else-if="confirmeComptes" class="text-sm text-success">Compte de regroupement enregistré.</p>
        <div class="flex justify-end">
          <button
            type="button"
            :disabled="enEnvoiComptes"
            class="rounded-md bg-primary px-3 py-1.5 text-sm font-medium text-primary-foreground hover:bg-primary-hover disabled:opacity-60"
            @click="enregistrerComptesCollectifs"
          >
            Enregistrer le compte de regroupement
          </button>
        </div>
      </div>

      <div class="flex items-center justify-between rounded-lg border border-border bg-surface p-6">
        <div>
          <p class="text-sm font-medium text-text">Statut</p>
          <p class="text-sm text-text-muted">
            {{ tiersExistant.actif ? "Ce tiers est actif." : "Ce tiers est désactivé." }}
          </p>
        </div>
        <button
          type="button"
          class="rounded-md border border-border px-3 py-1.5 text-sm text-text hover:bg-surface-muted"
          @click="basculerActivation"
        >
          {{ tiersExistant.actif ? "Désactiver" : "Réactiver" }}
        </button>
      </div>
    </template>

    <ConfirmDialog
      v-model:ouvert="confirmationArchivage"
      titre="Désactiver ce tiers ?"
      message="Il n'apparaîtra plus dans les listes actives, mais reste consultable."
      libelle-confirmer="Désactiver"
      dangereux
      @confirmer="confirmerDesactivation"
    />
  </div>
</template>