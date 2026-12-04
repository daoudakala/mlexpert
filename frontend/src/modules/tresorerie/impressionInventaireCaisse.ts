/**
 * Impression du procès-verbal d'inventaire de caisse, à faire signer.
 * Aucune dépendance : on écrit une page HTML dans un iframe caché puis on
 * lance l'impression du navigateur (l'utilisateur peut aussi « enregistrer en PDF »).
 */
import { formaterMontant } from "@/core/ui/formatage";
import type { InventaireCaisse } from "./apiCaisse";

function esc(v: string): string {
  return v.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");
}
const montant = (v: number | string): string => `${formaterMontant(v) || "0"} F`;
const dateFr = (iso: string): string => {
  const [a, m, j] = iso.slice(0, 10).split("-");
  return `${j}/${m}/${a}`;
};
const TYPES: Record<string, string> = { ponctuel: "Ponctuel", periodique: "Périodique", annuel: "Annuel" };

export function imprimerInventaireCaisse(p: {
  raisonSociale: string;
  libelleCompte: string;
  inventaire: InventaireCaisse;
}): void {
  const inv = p.inventaire;
  const ecart = Number(inv.ecart);
  const sens = ecart > 0 ? "Excédent de caisse" : ecart < 0 ? "Déficit de caisse" : "Aucun écart";
  const lignes = (nature: string) =>
    inv.detail
      .filter((d) => d.nature === nature)
      .sort((a, b) => b.valeur - a.valeur)
      .map(
        (d) =>
          `<tr><td>${montant(d.valeur)}</td><td class="n">${d.quantite}</td><td class="n">${montant(d.montant)}</td></tr>`,
      )
      .join("") || `<tr><td colspan="3" class="vide">Aucun</td></tr>`;
  const total = (nature: string) => inv.detail.filter((d) => d.nature === nature).reduce((s, d) => s + d.montant, 0);

  const html = `<!doctype html><html lang="fr"><head><meta charset="utf-8"><title>Inventaire de caisse ${dateFr(inv.date_inventaire)}</title>
<style>
  @page { size: A4; margin: 18mm; }
  body { font-family: Arial, Helvetica, sans-serif; font-size: 12px; color: #111; }
  h1 { font-size: 18px; text-align: center; margin: 0 0 4px; text-transform: uppercase; }
  .sous { text-align: center; color: #444; margin-bottom: 18px; }
  .infos { width: 100%; margin-bottom: 16px; border-collapse: collapse; }
  .infos td { padding: 3px 0; } .infos td:first-child { width: 28%; color: #444; }
  .cols { display: flex; gap: 20px; }
  .cols > div { flex: 1; }
  table.t { width: 100%; border-collapse: collapse; margin-bottom: 14px; }
  table.t th, table.t td { border: 1px solid #999; padding: 4px 6px; }
  table.t th { background: #eee; text-align: left; }
  .n { text-align: right; font-variant-numeric: tabular-nums; }
  .vide { text-align: center; color: #777; }
  tfoot td { font-weight: bold; }
  .synthese td { padding: 5px 8px; border: 1px solid #999; }
  .synthese td:first-child { width: 60%; }
  .com { margin: 14px 0; padding: 8px; border: 1px solid #ccc; min-height: 28px; }
  .sig { display: flex; gap: 30px; margin-top: 36px; }
  .sig > div { flex: 1; border-top: 1px solid #111; padding-top: 6px; text-align: center; height: 90px; }
  .pied { margin-top: 20px; font-size: 10px; color: #666; text-align: center; }
</style></head><body>
<h1>Procès-verbal d'inventaire de caisse</h1>
<div class="sous">${esc(p.raisonSociale)}</div>
<table class="infos">
  <tr><td>Caisse</td><td><b>${esc(p.libelleCompte)}</b></td></tr>
  <tr><td>Date de l'inventaire</td><td><b>${dateFr(inv.date_inventaire)}</b></td></tr>
  <tr><td>Type</td><td>${esc(TYPES[inv.type_inventaire] ?? inv.type_inventaire)}</td></tr>
</table>
<div class="cols">
  <div><table class="t"><thead><tr><th>Billets</th><th class="n">Nombre</th><th class="n">Montant</th></tr></thead>
    <tbody>${lignes("billet")}</tbody><tfoot><tr><td colspan="2">Total billets</td><td class="n">${montant(total("billet"))}</td></tr></tfoot></table></div>
  <div><table class="t"><thead><tr><th>Pièces</th><th class="n">Nombre</th><th class="n">Montant</th></tr></thead>
    <tbody>${lignes("piece")}</tbody><tfoot><tr><td colspan="2">Total pièces</td><td class="n">${montant(total("piece"))}</td></tr></tfoot></table></div>
</div>
<table class="synthese" style="width:100%;border-collapse:collapse">
  <tr><td>Solde physique (décompte)</td><td class="n">${montant(inv.solde_physique)}</td></tr>
  <tr><td>Solde théorique (comptable)</td><td class="n">${montant(inv.solde_theorique)}</td></tr>
  <tr><td><b>Écart — ${sens}</b></td><td class="n"><b>${ecart > 0 ? "+ " : ecart < 0 ? "− " : ""}${montant(Math.abs(ecart))}</b></td></tr>
</table>
<div class="com"><b>Observations :</b> ${esc(inv.commentaire ?? "")}</div>
<div class="sig"><div>Le caissier<br /><small>Nom, date et signature</small></div><div>Le responsable<br /><small>Nom, date et signature</small></div><div>Le comptable / Contrôle<br /><small>Nom, date et signature</small></div></div>
<div class="pied">Document établi le ${dateFr(new Date().toISOString())} — ${esc(p.raisonSociale)}</div>
</body></html>`;

  const iframe = document.createElement("iframe");
  iframe.style.cssText = "position:fixed;right:0;bottom:0;width:0;height:0;border:0;";
  document.body.appendChild(iframe);
  const doc = iframe.contentDocument;
  if (!doc || !iframe.contentWindow) {
    iframe.remove();
    return;
  }
  doc.open();
  doc.write(html);
  doc.close();
  const lancer = () => {
    iframe.contentWindow?.focus();
    iframe.contentWindow?.print();
    setTimeout(() => iframe.remove(), 1500);
  };
  setTimeout(lancer, 150);
}