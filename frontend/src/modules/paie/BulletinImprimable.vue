<script setup lang="ts">
/**
 * Bulletin de paie imprimable (V6) : en-tête (logo, entreprise, employé,
 * fonction, période), lignes dans l'ordre figé à la création, totaux, net à
 * payer et coût total employeur. Tout vient du calcul ENREGISTRÉ avec le
 * bulletin (taux inclus) : une modification ultérieure des paramètres ne
 * change donc pas un bulletin déjà établi.
 */
import { computed } from "vue";
import { useRoute, useRouter } from "vue-router";

import { useAuth } from "@/core/auth/useAuth";
import { formaterMontant } from "@/core/ui/formatage";
import { useBulletin, useEmploye, useLogoPaie } from "./api";
import type { CalculBulletin } from "./types";

const route = useRoute();
const router = useRouter();
const { contexteActif } = useAuth();
const entrepriseId = computed(() => contexteActif.value?.entreprise.id);
const nomEntreprise = computed(() => {
  const e = contexteActif.value?.entreprise as unknown as Record<string, string> | undefined;
  return e?.nom ?? e?.raison_sociale ?? "";
});

const bulletinId = computed(() => String(route.params.id ?? "") || null);
const { data: bulletin, isLoading } = useBulletin(entrepriseId, bulletinId);
const employeId = computed(() => bulletin.value?.employe_id ?? null);
const { data: employe } = useEmploye(entrepriseId, employeId);
const { data: logo } = useLogoPaie(entrepriseId);

const resultat = computed(
  () => ((bulletin.value?.calcul as Record<string, unknown> | null | undefined)?.resultat ?? null) as CalculBulletin | null,
);
const parts = computed(() => {
  const saisie = (bulletin.value?.calcul as Record<string, unknown> | null | undefined)?.saisie as
    | { parts?: number | string }
    | undefined;
  return Number(saisie?.parts ?? 1);
});

function formaterDate(iso: string | undefined): string {
  if (!iso) return "";
  const [a, m, j] = iso.split("-");
  return `${j}/${m}/${a}`;
}
const periode = computed(() =>
  bulletin.value
    ? `Du ${formaterDate(bulletin.value.periode_debut)} au ${formaterDate(bulletin.value.periode_fin)}`
    : "",
);

function montant(v: string | null | undefined): string {
  return v === null || v === undefined || Number(v) === 0 ? "" : formaterMontant(v);
}
function imprimer(): void {
  window.print();
}
</script>

<template>
  <div class="space-y-4">
    <div class="flex items-center justify-between print:hidden">
      <h1 class="text-lg font-semibold text-text">Impression du bulletin</h1>
      <div class="flex gap-2">
        <button type="button" class="rounded-md border border-border px-3 py-1.5 text-sm text-text hover:bg-surface-muted" @click="router.back()">
          Retour
        </button>
        <button
          type="button"
          :disabled="!resultat"
          class="rounded-md bg-primary px-3 py-1.5 text-sm font-medium text-primary-foreground hover:bg-primary-hover disabled:opacity-60"
          @click="imprimer"
        >
          Imprimer / PDF
        </button>
      </div>
    </div>

    <p v-if="isLoading" class="text-sm text-text-muted">Chargement…</p>
    <p v-else-if="bulletin && !resultat" class="rounded-md bg-surface-muted px-3 py-4 text-sm text-text-muted print:hidden">
      Ce bulletin a été saisi manuellement : il ne contient pas le détail du calcul automatique à imprimer.
    </p>

    <section v-if="bulletin && resultat" id="zone-impression" class="space-y-5 rounded-lg border border-border bg-white p-6 text-black">
      <header class="flex flex-wrap items-start justify-between gap-4 border-b border-gray-300 pb-4">
        <div class="flex items-start gap-3">
          <img v-if="logo" :src="logo" alt="Logo" class="h-16 w-16 object-contain" />
          <div>
            <p class="text-base font-bold">{{ nomEntreprise || "Entreprise" }}</p>
            <p class="text-xs text-gray-600">BULLETIN DE PAIE</p>
          </div>
        </div>
        <div class="text-right text-sm">
          <p class="font-semibold">{{ employe ? `${employe.prenom} ${employe.nom}` : "" }}</p>
          <p class="text-gray-700">{{ employe?.poste || "" }}</p>
          <p v-if="employe" class="text-xs text-gray-600">Matricule {{ employe.matricule }}</p>
          <p class="mt-1 text-gray-700">{{ periode }} · {{ parts }} part{{ parts > 1 ? "s" : "" }}</p>
        </div>
      </header>

      <table class="w-full text-sm">
        <thead class="text-xs uppercase">
          <tr class="bg-gray-100">
            <th class="px-2 py-1.5 text-left font-medium">Désignation</th>
            <th class="px-2 py-1.5 text-right font-medium">Base</th>
            <th class="px-2 py-1.5 text-right font-medium">Taux</th>
            <th class="px-2 py-1.5 text-right font-medium">Gains</th>
            <th class="px-2 py-1.5 text-right font-medium">Retenues</th>
            <th class="px-2 py-1.5 text-right font-medium">Charges employeur</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="(l, i) in resultat.lignes.filter((x) => x.type_ligne !== 'total')" :key="i" class="border-b border-gray-200">
            <td class="px-2 py-1.5" :class="l.type_ligne === 'sous_total' ? 'font-semibold italic' : ''">{{ l.designation }}</td>
            <td class="px-2 py-1.5 text-right tabular-nums">{{ montant(l.base) }}</td>
            <td class="px-2 py-1.5 text-right tabular-nums">{{ l.taux_affiche ?? "" }}</td>
            <td class="px-2 py-1.5 text-right tabular-nums">{{ montant(l.gain) }}</td>
            <td class="px-2 py-1.5 text-right tabular-nums" :class="l.type_ligne === 'sous_total' ? 'font-semibold' : ''">
              {{ l.type_ligne === "sous_total" ? "= " : "" }}{{ montant(l.retenue) }}
            </td>
            <td class="px-2 py-1.5 text-right tabular-nums">{{ montant(l.charge_employeur) }}</td>
          </tr>
          <tr class="bg-gray-100 font-semibold">
            <td class="px-2 py-1.5">Totaux</td>
            <td></td>
            <td></td>
            <td class="px-2 py-1.5 text-right tabular-nums">{{ montant(resultat.total_gains) }}</td>
            <td class="px-2 py-1.5 text-right tabular-nums">{{ montant(resultat.total_retenues) }}</td>
            <td class="px-2 py-1.5 text-right tabular-nums">{{ montant(resultat.total_charges_employeur) }}</td>
          </tr>
        </tbody>
      </table>

      <div class="grid gap-3 sm:grid-cols-3">
        <div class="rounded border border-gray-300 p-3">
          <p class="text-xs text-gray-600">Brut imposable</p>
          <p class="text-lg font-semibold tabular-nums">{{ formaterMontant(resultat.brut_imposable) }} F</p>
        </div>
        <div class="rounded border-2 border-black p-3">
          <p class="text-xs text-gray-600">Net à payer</p>
          <p class="text-lg font-bold tabular-nums">{{ formaterMontant(resultat.net_a_payer) }} F</p>
        </div>
        <div class="rounded border border-gray-300 p-3">
          <p class="text-xs text-gray-600">Coût total employeur</p>
          <p class="text-lg font-semibold tabular-nums">{{ formaterMontant(resultat.cout_total_employeur) }} F</p>
        </div>
      </div>
    </section>
  </div>
</template>

<style>
@media print {
  body * {
    visibility: hidden;
  }
  #zone-impression,
  #zone-impression * {
    visibility: visible;
  }
  #zone-impression {
    position: absolute;
    left: 0;
    top: 0;
    width: 100%;
    border: none;
  }
}
</style>