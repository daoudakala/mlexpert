<script setup lang="ts">
/**
 * Inventaire de caisse : décompte physique (billets et pièces par coupure),
 * comparé au solde théorique (comptable) de la caisse à la date choisie.
 * V7 : un seul inventaire par caisse et par mois. Un inventaire existant se
 * modifie (jamais de doublon) et s'imprime en procès-verbal à signer.
 * Aucune écriture comptable n'est générée.
 */
import { computed, reactive, ref, watch } from "vue";

import { messageErreur } from "@/core/api/erreurs";
import { useAuth } from "@/core/auth/useAuth";
import { formaterMontant } from "@/core/ui/formatage";
import {
  COUPURES_BILLETS,
  COUPURES_PIECES,
  useCreerInventaireCaisse,
  useInventairesCaisse,
  useModifierInventaireCaisse,
  useSoldeTheoriqueCaisse,
  type CoupureSaisie,
  type InventaireCaisse,
  type TypeInventaireCaisse,
} from "./apiCaisse";
import { imprimerInventaireCaisse } from "./impressionInventaireCaisse";

const props = defineProps<{
  ouvert: boolean;
  entrepriseId: string | null | undefined;
  compteComptableId: string;
  libelleCompte: string;
}>();
const emit = defineEmits<{ (e: "update:ouvert", v: boolean): void }>();

const { contexteActif } = useAuth();
const entrepriseId = computed(() => props.entrepriseId);
const compteId = computed(() => (props.ouvert ? props.compteComptableId : null));

function aujourdhui(): string {
  const d = new Date();
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
}

const dateInventaire = ref(aujourdhui());
const typeInventaire = ref<TypeInventaireCaisse>("ponctuel");
const commentaire = ref("");
const quantites = reactive<Record<string, number | null>>({});
const erreur = ref<string | null>(null);
const confirmation = ref<InventaireCaisse | null>(null);
const inventaireEdite = ref<InventaireCaisse | null>(null);

const cle = (nature: "billet" | "piece", valeur: number) => `${nature}-${valeur}`;
const lignesCoupures = computed(() => [
  ...COUPURES_BILLETS.map((v) => ({ nature: "billet" as const, valeur: v })),
  ...COUPURES_PIECES.map((v) => ({ nature: "piece" as const, valeur: v })),
]);

const physique = computed(() =>
  lignesCoupures.value.reduce((s, c) => s + c.valeur * Math.max(0, Math.floor(quantites[cle(c.nature, c.valeur)] ?? 0)), 0),
);

const { data: theorique, error: erreurTheorique } = useSoldeTheoriqueCaisse(entrepriseId, compteId, dateInventaire);
const { data: historique } = useInventairesCaisse(entrepriseId, compteId);
const creer = useCreerInventaireCaisse(entrepriseId);
const modifier = useModifierInventaireCaisse(entrepriseId);
const enCours = computed(() => creer.isPending.value || modifier.isPending.value);

// Un seul inventaire par caisse et par mois : on repère celui du mois choisi.
const inventaireDuMois = computed(() => {
  const mois = dateInventaire.value.slice(0, 7);
  return (historique.value ?? []).find(
    (i) => i.date_inventaire.slice(0, 7) === mois && i.id !== inventaireEdite.value?.id,
  );
});

const soldeTheorique = computed(() => (theorique.value ? Number(theorique.value.solde_theorique) : null));
const ecart = computed(() => (soldeTheorique.value === null ? null : physique.value - soldeTheorique.value));
const libelleEcart = computed(() => {
  if (ecart.value === null) return "";
  if (ecart.value > 0) return "Excédent";
  if (ecart.value < 0) return "Déficit";
  return "Aucun écart";
});

watch(
  () => props.ouvert,
  (o) => {
    if (o) {
      dateInventaire.value = aujourdhui();
      typeInventaire.value = "ponctuel";
      commentaire.value = "";
      erreur.value = null;
      confirmation.value = null;
      inventaireEdite.value = null;
      for (const k of Object.keys(quantites)) quantites[k] = null;
    }
  },
);

function reinitialiser(): void {
  dateInventaire.value = aujourdhui();
  typeInventaire.value = "ponctuel";
  commentaire.value = "";
  erreur.value = null;
  inventaireEdite.value = null;
  for (const k of Object.keys(quantites)) quantites[k] = null;
}

/** Charge un inventaire existant dans le formulaire pour le corriger. */
function charger(inv: InventaireCaisse): void {
  erreur.value = null;
  confirmation.value = null;
  inventaireEdite.value = inv;
  dateInventaire.value = inv.date_inventaire.slice(0, 10);
  typeInventaire.value = inv.type_inventaire;
  commentaire.value = inv.commentaire ?? "";
  for (const k of Object.keys(quantites)) quantites[k] = null;
  for (const d of inv.detail) quantites[cle(d.nature as "billet" | "piece", d.valeur)] = d.quantite;
}

function imprimer(inv: InventaireCaisse): void {
  imprimerInventaireCaisse({
    raisonSociale: contexteActif.value?.entreprise.raison_sociale ?? "",
    libelleCompte: props.libelleCompte,
    inventaire: inv,
  });
}

function fermer(): void {
  emit("update:ouvert", false);
}

async function valider(): Promise<void> {
  erreur.value = null;
  const detail: CoupureSaisie[] = lignesCoupures.value
    .map((c) => ({ ...c, quantite: Math.max(0, Math.floor(quantites[cle(c.nature, c.valeur)] ?? 0)) }))
    .filter((c) => c.quantite > 0);
  try {
    if (inventaireEdite.value) {
      confirmation.value = await modifier.mutateAsync({
        id: inventaireEdite.value.id,
        donnees: {
          date_inventaire: dateInventaire.value,
          type_inventaire: typeInventaire.value,
          detail,
          commentaire: commentaire.value.trim() || null,
        },
      });
    } else {
      confirmation.value = await creer.mutateAsync({
        compte_comptable_id: props.compteComptableId,
        date_inventaire: dateInventaire.value,
        type_inventaire: typeInventaire.value,
        detail,
        commentaire: commentaire.value.trim() || null,
      });
    }
    reinitialiser();
  } catch (e) {
    erreur.value = messageErreur(e);
  }
}

function dateAffichee(iso: string): string {
  const [a, m, j] = iso.split("-");
  return `${j}/${m}/${a}`;
}
const libellesType: Record<string, string> = { ponctuel: "Ponctuel", periodique: "Périodique", annuel: "Annuel" };
function classeEcart(v: number): string {
  return v > 0 ? "text-success" : v < 0 ? "text-danger" : "text-text";
}
const champ =
  "rounded-md border border-border bg-surface px-3 py-1.5 text-sm text-text focus:outline-none focus:ring-2 focus:ring-primary/40";
</script>

<template>
  <Teleport to="body">
    <div v-if="ouvert" class="fixed inset-0 z-50 flex items-center justify-center bg-black/40 p-4" @click.self="fermer">
      <div class="max-h-[90vh] w-full max-w-4xl space-y-4 overflow-y-auto rounded-lg bg-surface p-5 shadow-xl">
        <div class="flex items-start justify-between gap-3">
          <div>
            <h2 class="text-base font-semibold text-text">
              {{ inventaireEdite ? `Modifier l'inventaire du ${dateAffichee(inventaireEdite.date_inventaire)}` : "Inventaire de caisse" }}
            </h2>
            <p class="text-xs text-text-muted">{{ libelleCompte }}</p>
          </div>
          <button type="button" class="text-sm text-text-muted hover:text-text" @click="fermer">Fermer</button>
        </div>

        <div class="grid gap-3 sm:grid-cols-2">
          <div>
            <label class="mb-1 block text-xs font-medium text-text-muted">Date de l'inventaire</label>
            <input v-model="dateInventaire" type="date" :class="champ" class="w-full" />
          </div>
          <div>
            <label class="mb-1 block text-xs font-medium text-text-muted">Type</label>
            <select v-model="typeInventaire" :class="champ" class="w-full">
              <option value="ponctuel">Ponctuel</option>
              <option value="periodique">Périodique</option>
              <option value="annuel">Annuel</option>
            </select>
          </div>
        </div>
        <p v-if="erreurTheorique" class="text-sm text-danger">{{ messageErreur(erreurTheorique) }}</p>
        <div
          v-if="inventaireDuMois"
          class="flex flex-wrap items-center justify-between gap-2 rounded-md bg-warning-bg px-3 py-2 text-sm text-text"
        >
          <span>
            Un inventaire existe déjà pour ce mois (du {{ dateAffichee(inventaireDuMois.date_inventaire) }}) : il n'est pas
            possible d'en créer un second, modifiez celui-ci.
          </span>
          <button type="button" class="rounded-md border border-border px-3 py-1 text-sm hover:bg-surface-muted" @click="charger(inventaireDuMois)">
            Modifier cet inventaire
          </button>
        </div>

        <div class="grid gap-6 md:grid-cols-2">
          <div v-for="groupe in [{ titre: 'Billets', nature: 'billet' as const }, { titre: 'Pièces', nature: 'piece' as const }]" :key="groupe.nature">
            <p class="mb-1 text-xs font-semibold uppercase tracking-wide text-text-muted">{{ groupe.titre }}</p>
            <div class="space-y-1">
              <div
                v-for="c in lignesCoupures.filter((x) => x.nature === groupe.nature)"
                :key="cle(c.nature, c.valeur)"
                class="grid grid-cols-[5.5rem_minmax(0,1fr)_6rem] items-center gap-3 text-sm"
              >
                <span class="whitespace-nowrap tabular-nums text-text">{{ formaterMontant(c.valeur) }} F</span>
                <input
                  v-model.number="quantites[cle(c.nature, c.valeur)]"
                  type="number"
                  min="0"
                  step="1"
                  placeholder="0"
                  :class="champ"
                  class="w-full min-w-0"
                />
                <span class="whitespace-nowrap text-right tabular-nums text-text-muted">
                  {{ formaterMontant(c.valeur * Math.max(0, Math.floor(quantites[cle(c.nature, c.valeur)] ?? 0))) || "0" }}
                </span>
              </div>
            </div>
          </div>
        </div>

        <div class="grid gap-3 sm:grid-cols-3">
          <div class="rounded-lg bg-primary/10 p-3">
            <p class="text-xs text-text-muted">Solde physique (décompte)</p>
            <p class="mt-1 text-lg font-semibold tabular-nums text-text">{{ formaterMontant(physique) || "0" }} F</p>
          </div>
          <div class="rounded-lg bg-primary/10 p-3">
            <p class="text-xs text-text-muted">Solde théorique (comptable)</p>
            <p class="mt-1 text-lg font-semibold tabular-nums text-text">
              {{ soldeTheorique === null ? "—" : `${formaterMontant(soldeTheorique) || "0"} F` }}
            </p>
          </div>
          <div class="rounded-lg bg-primary/10 p-3">
            <p class="text-xs text-text-muted">Écart {{ libelleEcart ? `· ${libelleEcart}` : "" }}</p>
            <p v-if="ecart !== null" class="mt-1 text-lg font-semibold tabular-nums" :class="classeEcart(ecart)">
              {{ ecart > 0 ? "+ " : ecart < 0 ? "− " : "" }}{{ formaterMontant(Math.abs(ecart)) || "0" }} F
            </p>
            <p v-else class="mt-1 text-lg font-semibold text-text">—</p>
          </div>
        </div>

        <div>
          <label class="mb-1 block text-xs font-medium text-text-muted">Commentaire (facultatif)</label>
          <input v-model="commentaire" maxlength="500" :class="champ" class="w-full" />
        </div>

        <p v-if="erreur" class="text-sm text-danger">{{ erreur }}</p>
        <div v-if="confirmation" class="flex flex-wrap items-center justify-between gap-2 rounded-md bg-success-bg px-3 py-2 text-sm text-success">
          <span>
            Inventaire enregistré : écart de {{ formaterMontant(confirmation.ecart) || "0" }} F
            ({{ Number(confirmation.ecart) > 0 ? "excédent" : Number(confirmation.ecart) < 0 ? "déficit" : "aucun écart" }}).
          </span>
          <button type="button" class="rounded-md border border-success px-3 py-1 hover:bg-surface" @click="imprimer(confirmation)">
            Imprimer pour signature
          </button>
        </div>
        <div class="flex justify-end gap-2">
          <button
            v-if="inventaireEdite"
            type="button"
            class="rounded-md border border-border px-3 py-1.5 text-sm text-text hover:bg-surface-muted"
            @click="reinitialiser"
          >
            Annuler la modification
          </button>
          <button type="button" class="rounded-md border border-border px-3 py-1.5 text-sm text-text hover:bg-surface-muted" @click="fermer">
            Fermer
          </button>
          <button
            type="button"
            :disabled="enCours || soldeTheorique === null || !!inventaireDuMois"
            class="rounded-md bg-primary px-3 py-1.5 text-sm font-medium text-primary-foreground hover:bg-primary-hover disabled:opacity-60"
            @click="valider"
          >
            {{ inventaireEdite ? "Enregistrer les modifications" : "Valider l'inventaire" }}
          </button>
        </div>
        <p class="text-xs text-text-muted">Un seul inventaire par caisse et par mois. Il se modifie et s'imprime, sans générer d'écriture.</p>

        <div v-if="historique?.length" class="border-t border-border pt-3">
          <p class="mb-2 text-xs font-semibold uppercase tracking-wide text-text-muted">Inventaires précédents</p>
          <table class="w-full text-sm">
            <thead class="text-xs text-text-muted">
              <tr>
                <th class="py-1 text-left font-medium">Date</th>
                <th class="py-1 text-left font-medium">Type</th>
                <th class="py-1 text-right font-medium">Théorique</th>
                <th class="py-1 text-right font-medium">Physique</th>
                <th class="py-1 text-right font-medium">Écart</th>
                <th class="py-1 text-right font-medium">Actions</th>
              </tr>
            </thead>
            <tbody>
              <tr
                v-for="i in historique"
                :key="i.id"
                class="border-t border-border"
                :class="inventaireEdite?.id === i.id ? 'bg-primary/10' : ''"
              >
                <td class="py-1 text-text">{{ dateAffichee(i.date_inventaire) }}</td>
                <td class="py-1 text-text">{{ libellesType[i.type_inventaire] }}</td>
                <td class="py-1 text-right tabular-nums text-text">{{ formaterMontant(i.solde_theorique) || "0" }}</td>
                <td class="py-1 text-right tabular-nums text-text">{{ formaterMontant(i.solde_physique) || "0" }}</td>
                <td class="py-1 text-right tabular-nums" :class="classeEcart(Number(i.ecart))">
                  {{ Number(i.ecart) > 0 ? "+ " : Number(i.ecart) < 0 ? "− " : "" }}{{ formaterMontant(Math.abs(Number(i.ecart))) || "0" }}
                </td>
                <td class="whitespace-nowrap py-1 text-right">
                  <button type="button" class="mr-2 text-primary hover:underline" @click="charger(i)">Modifier</button>
                  <button type="button" class="text-primary hover:underline" @click="imprimer(i)">Imprimer</button>
                </td>
              </tr>
            </tbody>
          </table>
        </div>
      </div>
    </div>
  </Teleport>
</template>