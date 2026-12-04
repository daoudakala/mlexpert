<script setup lang="ts">
/**
 * Lettrage manuel (cahier des charges, section 8.2) : rapproche entre
 * elles des lignes d'un même compte lettrable qui s'annulent — typiquement
 * une facture et son règlement. S'applique aussi bien à un compte général
 * lettrable qu'à un compte collectif de tiers (411/401) ; dans ce second
 * cas, on exige de choisir un tiers précis AVANT d'afficher quoi que ce
 * soit, sans quoi la liste mélangerait les factures/règlements de tous les
 * clients ou fournisseurs de l'entreprise (le backend refuserait de toute
 * façon de lettrer des lignes de tiers différents — voir
 * ServiceComptabilite.lettrer côté backend).
 *
 * Règles (point VIII du cahier V2) : au moins deux lignes, du MÊME compte,
 * d'au moins DEUX JOURNAUX différents, avec total débit = total crédit ;
 * chaque lettrage reçoit une lettre (A, B, … Z, AA…) unique pour le compte.
 * Un lettrage peut être annulé (délettrage). Le bouton « Lettrage
 * automatique » rapproche les paires débit/crédit de même montant issues de
 * journaux différents.
 *
 * Deux onglets : les lignes NON lettrées (candidates, à cocher pour former
 * un lettrage dont le solde doit tomber à zéro) et les lignes déjà
 * lettrées (regroupées par code, avec un bouton pour annuler un groupe).
 *
 * Rapprochement des tiers (section 8.3) : au-dessus de la liste des
 * candidates, un bandeau de suggestions propose des regroupements dont le
 * solde tombe déjà à zéro (voir proposerGroupesLettrage.ts) — un clic
 * préremplit juste la sélection, la validation reste manuelle via le
 * bouton "Lettrer" habituel et tous ses contrôles.
 */
import { computed, reactive, ref } from "vue";

import { useAuth } from "@/core/auth/useAuth";
import { messageErreur } from "@/core/api/erreurs";
import ConfirmDialog from "@/core/ui/ConfirmDialog.vue";
import { formaterMontant } from "@/core/ui/formatage";
import {
  exporterLettrage,
  useComptesEntreprise,
  useLignesLettrage,
  useMutationsLettrage,
} from "./api";
import { useListeTiers } from "@/modules/tiers/api";
import { proposerGroupesLettrage } from "./proposerGroupesLettrage";
import type { LigneLettrage as LigneLettrageBase } from "./types";

// Le backend renvoie aussi le code du journal de l'écriture porteuse.
type LigneLettrage = LigneLettrageBase & { code_journal?: string | null };

const { contexteActif, aPermission } = useAuth();
const entrepriseId = computed(() => contexteActif.value?.entreprise.id);

const { data: comptes } = useComptesEntreprise(entrepriseId);
// V6 : tout compte général de bilan (classes 1 à 5) est lettrable, qu'il soit
// ou non marqué « lettrable » ; les classes 6 et 7 n'ont pas de lettrage.
const comptesLettrables = computed(() =>
  (comptes.value ?? [])
    .filter((c) => c.classe >= 1 && c.classe <= 5)
    .sort((a, b) => a.numero.localeCompare(b.numero)),
);

const compteId = ref<string | null>(null);
const compteActif = computed(() => comptesLettrables.value.find((c) => c.id === compteId.value) ?? null);

const { data: tiersListe } = useListeTiers(entrepriseId, computed(() => ({ actifsSeulement: true })));
const tiersId = ref<string | null>(null);

// Un compte collectif exige un tiers choisi pour afficher quoi que ce soit
// (voir la note de tête de fichier) ; un compte lettrable ordinaire n'en a
// pas besoin.
const pretAAfficher = computed(() => !!compteId.value && (!compteActif.value?.est_collectif || !!tiersId.value));

function surChangementCompte(): void {
  tiersId.value = null;
  viderLettres();
  messageLettrage.value = null;
  erreurLettrage.value = null;
}

const onglet = ref<"non-lettrees" | "lettrees">("non-lettrees");

const filtresNonLettrees = computed(() => ({
  tiersId: tiersId.value,
  lettrees: false as const,
}));
const { data: lignesNonLettrees, isLoading: chargementNonLettrees } = useLignesLettrage(
  entrepriseId,
  computed(() => (pretAAfficher.value ? compteId.value : null)),
  filtresNonLettrees,
);

const filtresLettrees = computed(() => ({
  tiersId: tiersId.value,
  lettrees: true as const,
}));
const { data: lignesLettrees, isLoading: chargementLettrees } = useLignesLettrage(
  entrepriseId,
  computed(() => (pretAAfficher.value ? compteId.value : null)),
  filtresLettrees,
);

const groupesLettres = computed(() => {
  const groupes = new Map<string, LigneLettrage[]>();
  for (const ligne of lignesLettrees.value ?? []) {
    const code = ligne.code_lettrage!;
    if (!groupes.has(code)) groupes.set(code, []);
    groupes.get(code)!.push(ligne);
  }
  return Array.from(groupes.entries());
});

// --- Sélection pour un nouveau lettrage -------------------------------------

// V7 : on saisit une LETTRE directement sur chaque ligne (comme dans un tableur). Les lignes
// qui portent la même lettre forment un lettrage, valide quand débit = crédit, avec au moins
// deux journaux, et si la lettre n'est pas déjà prise sur ce compte.

const lettres = reactive<Record<string, string>>({}); // id de ligne → lettre saisie

function saisirLettre(ligne: LigneLettrage, valeur: string): void {
  const v = valeur.toUpperCase().replace(/[^A-Z]/g, "").slice(0, 3);
  if (v) lettres[ligne.id] = v;
  else delete lettres[ligne.id];
}

function viderLettres(): void {
  for (const k of Object.keys(lettres)) delete lettres[k];
}

// Lettres déjà utilisées (lettrages enregistrés) sur ce compte.
const lettresServeur = computed(
  () => new Set((lignesLettrees.value ?? []).map((l) => l.code_lettrage).filter((c): c is string => !!c)),
);

function lettreDepuisRang(rang: number): string {
  let lettre = "";
  let r = rang + 1;
  while (r > 0) {
    const reste = (r - 1) % 26;
    lettre = String.fromCharCode(65 + reste) + lettre;
    r = Math.floor((r - 1) / 26);
  }
  return lettre;
}

// Première lettre libre : ni déjà enregistrée, ni déjà saisie à l'écran.
const prochaineLettreLibre = computed(() => {
  const prises = new Set<string>([...lettresServeur.value, ...Object.values(lettres)]);
  for (let r = 0; ; r++) {
    const l = lettreDepuisRang(r);
    if (!prises.has(l)) return l;
  }
});

interface GroupeSaisi {
  lettre: string;
  lignes: LigneLettrage[];
  debit: number;
  credit: number;
  equilibre: boolean;
  plusieursJournaux: boolean;
  lettreLibre: boolean;
  valide: boolean;
}

const groupesSaisis = computed<GroupeSaisi[]>(() => {
  const parLettre = new Map<string, LigneLettrage[]>();
  for (const l of lignesNonLettrees.value ?? []) {
    const lettre = lettres[l.id];
    if (!lettre) continue;
    if (!parLettre.has(lettre)) parLettre.set(lettre, []);
    parLettre.get(lettre)!.push(l);
  }
  return Array.from(parLettre.entries())
    .sort(([a], [b]) => a.length - b.length || a.localeCompare(b))
    .map(([lettre, lignes]) => {
      const debit = lignes.reduce((s, l) => s + Number(l.debit), 0);
      const credit = lignes.reduce((s, l) => s + Number(l.credit), 0);
      const equilibre = Math.abs(debit - credit) < 0.005;
      const plusieursJournaux = new Set(lignes.map((l) => l.code_journal ?? "")).size >= 2;
      const lettreLibre = !lettresServeur.value.has(lettre);
      return {
        lettre,
        lignes,
        debit,
        credit,
        equilibre,
        plusieursJournaux,
        lettreLibre,
        valide: lignes.length >= 2 && equilibre && plusieursJournaux && lettreLibre,
      };
    });
});

const groupesValides = computed(() => groupesSaisis.value.filter((g) => g.valide));

function raisonGroupe(g: GroupeSaisi): string {
  if (!g.lettreLibre) return `La lettre ${g.lettre} est déjà utilisée sur ce compte.`;
  if (g.lignes.length < 2) return "Il faut au moins deux lignes avec cette lettre.";
  if (!g.equilibre) return `Non équilibré : écart ${formaterMontant(g.debit - g.credit)}.`;
  if (!g.plusieursJournaux) return "Il faut des lignes d'au moins deux journaux différents.";
  return "";
}

// --- Rapprochement des tiers : suggestions automatiques ---------------------

// Seules les propositions couvrant au moins deux journaux sont valides.
const propositions = computed(() =>
  proposerGroupesLettrage(lignesNonLettrees.value ?? []).filter(
    (p) => new Set(p.lignes.map((l: LigneLettrage) => l.code_journal ?? "")).size >= 2,
  ),
);

function selectionnerProposition(lignes: LigneLettrage[]): void {
  // Attribue la prochaine lettre libre à toutes les lignes de la suggestion.
  const lettre = prochaineLettreLibre.value;
  for (const l of lignes) lettres[l.id] = lettre;
}

const { lettrer, delettrer, lettrerAutomatiquement } = useMutationsLettrage(entrepriseId);


const erreurLettrage = ref<string | null>(null);
// V7 : confirmation affichée après un lettrage réussi, avec la lettre attribuée.
const messageLettrage = ref<string | null>(null);

async function soumettreLettrage(): Promise<void> {
  erreurLettrage.value = null;
  messageLettrage.value = null;
  const aValider = [...groupesValides.value]; // instantané : la liste se recharge après chaque lettrage
  const faits: string[] = [];
  for (const g of aValider) {
    try {
      const r = await lettrer.mutateAsync({
        ligne_ecriture_ids: g.lignes.map((l) => l.id),
        code_lettrage: g.lettre,
      });
      faits.push(r.code_lettrage);
      for (const l of g.lignes) delete lettres[l.id];
    } catch (e) {
      erreurLettrage.value = `Lettre ${g.lettre} : ${messageErreur(e)}`;
      break;
    }
  }
  if (faits.length > 0) {
    messageLettrage.value = `Lettrage ${faits.join(", ")} enregistré${faits.length > 1 ? "s" : ""} : total débit = total crédit.`;
  }
}

const exportEnCours = ref(false);
async function exporter(): Promise<void> {
  if (!compteId.value) return;
  exportEnCours.value = true;
  erreurLettrage.value = null;
  try {
    await exporterLettrage(entrepriseId, compteId.value, tiersId.value);
  } catch (e) {
    erreurLettrage.value = messageErreur(e);
  } finally {
    exportEnCours.value = false;
  }
}

const messageAuto = ref<string | null>(null);

async function lettrerAuto(): Promise<void> {
  if (!compteId.value) return;
  erreurLettrage.value = null;
  messageAuto.value = null;
  try {
    const r = await lettrerAutomatiquement.mutateAsync({ compteId: compteId.value, tiersId: tiersId.value });
    messageAuto.value =
      r.lettrages_crees > 0
        ? `${r.lettrages_crees} lettrage(s) créé(s) : ${r.codes.join(", ")}.`
        : "Aucune paire à rapprocher automatiquement.";
  } catch (e) {
    erreurLettrage.value = messageErreur(e);
  }
}

// V7 : le délettrage demande une confirmation (action qui défait un rapprochement).
const groupeAAnnuler = ref<string | null>(null);
const annulationOuverte = ref(false);

function demanderDelettrage(code: string): void {
  groupeAAnnuler.value = code;
  annulationOuverte.value = true;
}

function totalDebit(lignes: LigneLettrage[]): number {
  return lignes.reduce((s, l) => s + Number(l.debit), 0);
}
function totalCredit(lignes: LigneLettrage[]): number {
  return lignes.reduce((s, l) => s + Number(l.credit), 0);
}

async function confirmerDelettrage(): Promise<void> {
  if (groupeAAnnuler.value) await delettrerGroupe(groupeAAnnuler.value);
  groupeAAnnuler.value = null;
}

async function delettrerGroupe(code: string): Promise<void> {
  if (!compteId.value) return;
  erreurLettrage.value = null;
  messageLettrage.value = null;
  try {
    messageLettrage.value = `Lettrage ${code} annulé : les lignes sont de nouveau disponibles.`;
    await delettrer.mutateAsync({ codeLettrage: code, compteId: compteId.value });
  } catch (e) {
    messageLettrage.value = null;
    erreurLettrage.value = messageErreur(e);
  }
}
</script>

<template>
  <div class="space-y-4">
    <h1 class="text-lg font-semibold text-text">Lettrage manuel</h1>

    <div class="flex flex-wrap items-end gap-4 rounded-lg border border-border bg-surface p-4">
      <div>
        <label class="mb-1 block text-sm font-medium text-text">Compte</label>
        <select
          v-model="compteId"
          class="w-64 rounded-md border border-border px-3 py-2 text-sm text-text"
          @change="surChangementCompte"
        >
          <option :value="null" disabled>— Choisir —</option>
          <option v-for="c in comptesLettrables" :key="c.id" :value="c.id">{{ c.numero }} — {{ c.libelle }}</option>
        </select>
      </div>
      <div v-if="compteActif?.est_collectif">
        <label class="mb-1 block text-sm font-medium text-text">Tiers (obligatoire — compte collectif)</label>
        <select v-model="tiersId" class="w-64 rounded-md border border-border px-3 py-2 text-sm text-text">
          <option :value="null" disabled>— Choisir —</option>
          <option v-for="t in tiersListe" :key="t.id" :value="t.id">{{ t.code }} — {{ t.raison_sociale }}</option>
        </select>
      </div>
    </div>

    <p v-if="compteId && !pretAAfficher" class="text-sm text-text-muted">
      Choisis un tiers pour afficher ses lignes — ce compte collectif porte les comptes de plusieurs
      tiers à la fois.
    </p>

    <template v-if="pretAAfficher">
      <div class="flex justify-end">
        <button
          type="button"
          :disabled="exportEnCours"
          class="rounded-md border border-border px-3 py-1.5 text-sm text-text hover:bg-surface-muted disabled:opacity-60"
          @click="exporter"
        >
          {{ exportEnCours ? "Export…" : "Exporter (Excel)" }}
        </button>
      </div>
      <div class="flex gap-2 border-b border-border">
        <button
          type="button"
          class="px-3 py-2 text-sm"
          :class="onglet === 'non-lettrees' ? 'border-b-2 border-primary font-medium text-text' : 'text-text-muted'"
          @click="onglet = 'non-lettrees'"
        >
          Non lettrées
        </button>
        <button
          type="button"
          class="px-3 py-2 text-sm"
          :class="onglet === 'lettrees' ? 'border-b-2 border-primary font-medium text-text' : 'text-text-muted'"
          @click="onglet = 'lettrees'"
        >
          Lettrées
        </button>
      </div>

      <div v-if="onglet === 'non-lettrees'" class="space-y-3">
        <div v-if="aPermission('lettrage.creer')" class="flex flex-wrap items-center gap-3">
          <button
            type="button"
            :disabled="lettrerAutomatiquement.isPending.value"
            class="rounded-md border border-border px-3 py-1.5 text-sm text-text hover:bg-surface-muted disabled:opacity-60"
            @click="lettrerAuto"
          >
            Lettrage automatique
          </button>
          <span v-if="messageAuto" class="text-sm text-text-muted">{{ messageAuto }}</span>
        </div>
        <div v-if="propositions.length > 0" class="space-y-2 rounded-lg border border-border bg-surface p-4">
          <h2 class="text-sm font-semibold text-text">Suggestions de rapprochement</h2>
          <p class="text-xs text-text-muted">
            Ces regroupements se soldent déjà à zéro — clique sur « Sélectionner » pour leur attribuer une
            lettre libre ; la validation reste manuelle (bouton « Lettrer »).
          </p>
          <ul class="divide-y divide-border text-sm">
            <li
              v-for="(p, index) in propositions"
              :key="index"
              class="flex items-center justify-between py-2"
            >
              <span class="text-text">
                {{ p.lignes.map((l) => l.reference_piece || l.numero || "—").join(" + ") }}
                <span class="text-text-muted">— {{ formaterMontant(p.montant) }}</span>
              </span>
              <button
                type="button"
                class="text-sm text-primary hover:underline"
                @click="selectionnerProposition(p.lignes)"
              >
                Sélectionner
              </button>
            </li>
          </ul>
        </div>

        <div class="overflow-hidden rounded-lg border border-border">
          <table class="w-full text-sm">
            <thead class="bg-surface-muted text-left text-xs font-medium uppercase text-text-muted">
              <tr>
                <th class="px-3 py-2">Lettre</th>
                <th class="px-3 py-2">Date</th>
                <th class="px-3 py-2">Journal</th>
                <th class="px-3 py-2">N°</th>
                <th class="px-3 py-2">Référence</th>
                <th class="px-3 py-2">Libellé</th>
                <th class="px-3 py-2 text-right">Débit</th>
                <th class="px-3 py-2 text-right">Crédit</th>
              </tr>
            </thead>
            <tbody class="divide-y divide-border">
              <tr v-if="chargementNonLettrees"><td colspan="8" class="px-3 py-4 text-center text-text-muted">Chargement…</td></tr>
              <tr v-else-if="(lignesNonLettrees ?? []).length === 0">
                <td colspan="8" class="px-3 py-4 text-center text-text-muted">Aucune ligne non lettrée.</td>
              </tr>
              <tr
                v-for="l in lignesNonLettrees"
                :key="l.id"
                class="hover:bg-surface-muted"
                :class="{ 'bg-primary/5': !!lettres[l.id] }"
              >
                <td class="px-3 py-2">
                  <input
                    :value="lettres[l.id] ?? ''"
                    maxlength="3"
                    placeholder="—"
                    :disabled="!aPermission('lettrage.creer')"
                    :aria-label="`Lettre de la ligne ${l.numero ?? ''}`"
                    class="w-14 rounded-md border border-border px-2 py-1 text-center text-sm font-medium uppercase text-text"
                    @input="saisirLettre(l, ($event.target as HTMLInputElement).value)"
                  />
                </td>
                <td class="px-3 py-2 text-text">{{ l.date_ecriture }}</td>
                <td class="px-3 py-2 text-text">{{ l.code_journal ?? "—" }}</td>
                <td class="px-3 py-2 text-text">{{ l.numero ?? "—" }}</td>
                <td class="px-3 py-2 text-text">{{ l.reference_piece ?? "—" }}</td>
                <td class="px-3 py-2 text-text">{{ l.libelle_ligne ?? l.libelle_ecriture }}</td>
                <td class="px-3 py-2 text-right text-text">{{ Number(l.debit) > 0 ? formaterMontant(l.debit) : "" }}</td>
                <td class="px-3 py-2 text-right text-text">{{ Number(l.credit) > 0 ? formaterMontant(l.credit) : "" }}</td>
              </tr>
            </tbody>
          </table>
        </div>

        <div v-if="aPermission('lettrage.creer')" class="space-y-3 rounded-lg border border-border bg-surface p-4">
          <p v-if="groupesSaisis.length === 0" class="text-sm text-text-muted">
            Saisissez une lettre dans la colonne « Lettre » (ex. {{ prochaineLettreLibre }}) sur les lignes à rapprocher :
            les lignes qui portent la même lettre doivent s'équilibrer (total débit = total crédit).
          </p>
          <ul v-else class="space-y-1 text-sm">
            <li v-for="g in groupesSaisis" :key="g.lettre" class="flex flex-wrap items-center gap-x-3 gap-y-1">
              <strong class="w-10 text-text">{{ g.lettre }}</strong>
              <span class="text-text-muted">
                {{ g.lignes.length }} ligne(s) — débit {{ formaterMontant(g.debit) }} · crédit {{ formaterMontant(g.credit) }}
              </span>
              <span :class="g.valide ? 'text-success' : 'text-danger'">
                {{ g.valide ? "Équilibré — prêt à lettrer" : raisonGroupe(g) }}
              </span>
            </li>
          </ul>
          <p v-if="erreurLettrage" class="text-sm text-danger">{{ erreurLettrage }}</p>
          <p v-if="messageLettrage" class="text-sm text-success">{{ messageLettrage }}</p>
          <div class="flex justify-end gap-2">
            <button
              v-if="groupesSaisis.length > 0"
              type="button"
              class="rounded-md border border-border px-3 py-1.5 text-sm text-text hover:bg-surface-muted"
              @click="viderLettres"
            >
              Effacer les lettres
            </button>
            <button
              type="button"
              :disabled="groupesValides.length === 0 || lettrer.isPending.value"
              class="rounded-md bg-primary px-3 py-1.5 text-sm font-medium text-primary-foreground hover:bg-primary-hover disabled:opacity-40"
              @click="soumettreLettrage"
            >
              Lettrer<template v-if="groupesValides.length > 0"> ({{ groupesValides.length }})</template>
            </button>
          </div>
        </div>
      </div>

      <div v-else class="space-y-3">
        <p v-if="chargementLettrees" class="text-sm text-text-muted">Chargement…</p>
        <p v-else-if="groupesLettres.length === 0" class="text-sm text-text-muted">Aucun lettrage pour le moment.</p>
        <p v-if="erreurLettrage" class="text-sm text-danger">{{ erreurLettrage }}</p>
        <p v-if="messageLettrage" class="text-sm text-success">{{ messageLettrage }}</p>
        <div v-for="[code, lignes] in groupesLettres" :key="code" class="overflow-hidden rounded-lg border border-border">
          <div class="flex items-center justify-between bg-surface-muted px-3 py-2">
            <span class="text-sm font-medium text-text">
              Lettre {{ code }}
              <span class="ml-2 text-xs font-normal text-text-muted">
                Débit {{ formaterMontant(totalDebit(lignes)) }} · Crédit {{ formaterMontant(totalCredit(lignes)) }}
              </span>
            </span>
            <button
              v-if="aPermission('lettrage.annuler')"
              type="button"
              class="text-sm text-danger hover:underline"
              @click="demanderDelettrage(code)"
            >
              Annuler ce lettrage
            </button>
          </div>
          <table class="w-full text-sm">
            <thead class="text-left text-xs font-medium uppercase text-text-muted">
              <tr>
                <th class="px-3 py-2">Date</th>
                <th class="px-3 py-2">Journal</th>
                <th class="px-3 py-2">N°</th>
                <th class="px-3 py-2">Référence</th>
                <th class="px-3 py-2">Libellé</th>
                <th class="px-3 py-2 text-right">Débit</th>
                <th class="px-3 py-2 text-right">Crédit</th>
              </tr>
            </thead>
            <tbody class="divide-y divide-border">
              <tr v-for="l in lignes" :key="l.id">
                <td class="px-3 py-2 text-text">{{ l.date_ecriture }}</td>
                <td class="px-3 py-2 text-text">{{ l.code_journal ?? "—" }}</td>
                <td class="px-3 py-2 text-text">{{ l.numero ?? "—" }}</td>
                <td class="px-3 py-2 text-text">{{ l.reference_piece ?? "—" }}</td>
                <td class="px-3 py-2 text-text">{{ l.libelle_ligne ?? l.libelle_ecriture }}</td>
                <td class="px-3 py-2 text-right text-text">{{ Number(l.debit) > 0 ? formaterMontant(l.debit) : "" }}</td>
                <td class="px-3 py-2 text-right text-text">{{ Number(l.credit) > 0 ? formaterMontant(l.credit) : "" }}</td>
              </tr>
            </tbody>
          </table>
        </div>
      </div>
    </template>

    <ConfirmDialog
      v-model:ouvert="annulationOuverte"
      titre="Annuler ce lettrage ?"
      :message="`Le lettrage ${groupeAAnnuler} sera annulé : ses lignes redeviendront non lettrées et la lettre sera de nouveau disponible.`"
      libelle-confirmer="Annuler le lettrage"
      dangereux
      @confirmer="confirmerDelettrage"
    />
  </div>
</template>