/**
 * Formatage des montants pour l'affichage : séparateur de milliers,
 * convention française/OHADA (espace entre les groupes de 3 chiffres,
 * virgule décimale). Les montants viennent du backend en `Decimal`
 * sérialisé en chaîne par Pydantic — cette fonction accepte les deux.
 */
export function formaterMontant(valeur: number | string | null | undefined): string {
  if (valeur === null || valeur === undefined || valeur === "") return "";
  const nombre = typeof valeur === "string" ? Number(valeur) : valeur;
  if (Number.isNaN(nombre)) return String(valeur);
  // V6 : le FCFA n'a pas de décimales — arrondi à l'entier, au franc supérieur
  // dès 0,5 (demi supérieur, symétrique pour les négatifs).
  return new Intl.NumberFormat("fr-FR", { maximumFractionDigits: 0 }).format(arrondirMontant(nombre));
}

/**
 * Arrondi au franc entier : 0,5 et plus → franc supérieur ; en dessous → franc
 * inférieur (« demi supérieur »). Symétrique pour les montants négatifs.
 */
export function arrondirMontant(nombre: number): number {
  const arrondi = Math.sign(nombre) * Math.round(Math.abs(nombre) + 1e-9);
  return arrondi === 0 ? 0 : arrondi; // évite « -0 »
}

/**
 * Formatage d'un horodatage (date + heure) pour l'affichage. Le backend
 * sérialise ses `datetime` en ISO 8601 (ex. "2026-10-09T13:20:01.727207") ;
 * affiché brut, ce format est illisible — cette fonction le rend en
 * "09/10/2026 13:20" (fr-FR). Reprend le motif déjà utilisé localement dans
 * journal_activite/FilCommentaires, centralisé ici pour les nouveaux usages.
 */
export function formaterDate(valeur: string | null | undefined): string {
  if (!valeur) return "";
  const date = new Date(valeur);
  if (Number.isNaN(date.getTime())) return valeur;
  return date.toLocaleString("fr-FR", { dateStyle: "short", timeStyle: "short" });
}