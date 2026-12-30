"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { api, fmtDate, fmtDay, fmtGain, fmtMoney, fmtQty, plural } from "./lib/api";
import { CONCLUSIONS } from "./lib/conclusions";
import { ASSET_CLASSES } from "./inteligencia/shared";

const pct = (value) => `${Number(value).toLocaleString("es-MX", { maximumFractionDigits: 1 })} %`;
const month = (iso) => new Date(`${iso}T00:00:00Z`).toLocaleDateString("es-MX", { month: "long", year: "numeric", timeZone: "UTC" });
const SHOWN = 3;

const difference = (r) => `${r.ticker} (${fmtQty(String(r.quantity_diff).replace("-", ""))} ${Number(r.quantity_diff) > 0 ? "más" : "menos"} en el reporte)`;

/** Cada aviso dice el hecho con su fecha y lleva a la pantalla donde se ve completo; nunca qué comprar o vender. */
const NOTICES = {
  alert: (i) => ({ title: i.title, text: i.text, href: "/tecnico?tab=alerts", link: "Ver en Técnico" }),
  policy: (i) => ({
    title: i.type === "min_cash" ? "Efectivo por debajo de tu mínimo" : `${ASSET_CLASSES[i.subject] ?? i.subject}: arriba de tu máximo`,
    text: `Es el ${pct(i.weight_pct)} de tu portafolio; tu límite es ${pct(i.limit_pct)}.`, href: "/inteligencia", link: "Ver en Inteligencia",
  }),
  policy_review: (i) => ({
    title: "Toca revisar tu política de inversión",
    text: `La guardaste el ${fmtDay(i.since)} y pediste revisarla cada ${plural(i.months, "mes", "meses")}. Si sigue igual, guárdala otra vez.`, href: "/inteligencia", link: "Ver en Inteligencia",
  }),
  decision_review: (i) => ({
    title: `Pediste volver a ver ${i.ticker}`,
    text: `El ${fmtDay(i.since)} anotaste «${CONCLUSIONS[i.conclusion]}»: ${i.note.length > 140 ? `${i.note.slice(0, 140).trimEnd()}…` : i.note}`, href: `/accion/${encodeURIComponent(i.ticker)}`, link: `Ver ${i.ticker}`,
  }),
  move: (i) => ({
    title: `${i.ticker} ${Number(i.pct) > 0 ? "subió" : "bajó"} ${pct(String(i.pct).replace("-", ""))}`,
    text: `En su sesión del ${fmtDay(i.date)}: ${fmtGain(i.change, i.currency)} ${i.currency} en lo que tienes.`, href: `/accion/${encodeURIComponent(i.ticker)}`, link: `Ver ${i.ticker}`,
  }),
  difference: (i) => ({
    title: "Tu libro y GBM no tienen los mismos títulos",
    text: `${i.rows.slice(0, SHOWN).map(difference).join(", ")}${i.rows.length > SHOWN ? ` y ${i.rows.length - SHOWN} más` : ""}, según el reporte del ${fmtDate(i.as_of)}. Si falta un movimiento, captúralo.`,
    href: "/movimientos", link: "Ir a Movimientos",
  }),
  dividend_tax: (i) => ({
    title: `El ${fmtDay(i.due)} vence el 10 % de tus dividendos`,
    text: `Por lo cobrado en ${month(i.month)}: ${i.tax_mxn == null ? "falta un tipo de cambio para calcularlo" : fmtMoney(i.tax_mxn, "MXN")}. La app no sabe si ya lo pagaste; confírmalo con tu contador.`,
    href: "/ventas", link: "Ver en Ventas",
  }),
  year_end: (i) => ({
    title: `El ejercicio ${i.year} cierra el 31 de diciembre`,
    text: `Llevas ${fmtMoney(i.gained_mxn, "MXN")} ganados en ventas de acciones y ${fmtMoney(String(i.losses_mxn).replace("-", ""), "MXN")} de pérdidas sin vender en ${plural(i.count, "emisora", "emisoras")}. Son cifras de referencia.`,
    href: "/ventas", link: "Ver en Ventas",
  }),
  tax_year_changed: (i) => ({
    title: `Cambiaron las cifras de ${i.year}`,
    text: "Lo tienes marcado como declarado y tu libro ya no da lo mismo. Revisa con tu contador si hace falta corregir la declaración.", href: "/ventas", link: "Ver en Ventas",
  }),
  tax_return: (i) => ({
    title: `En abril se presenta la declaración anual de ${i.year}`,
    text: "Ese año tuviste ventas o dividendos. Si ya la presentaste, márcalo en «Tus ejercicios».", href: "/ventas", link: "Ver en Ventas",
  }),
};

/** Avisos de hoy. `version` cambia cuando llegan precios nuevos; sin portafolio no se pide nada. */
export function useAttention(version) {
  const [items, setItems] = useState([]);
  const [failed, setFailed] = useState(false);
  useEffect(() => {
    if (!version) return undefined;
    let alive = true;
    api("/api/v1/portfolio/attention")
      .then((d) => { if (alive) { setItems(d.items); setFailed(false); } })
      .catch(() => { if (alive) setFailed(true); });
    return () => { alive = false; };
  }, [version]);
  return { items, failed };
}

/** Lo que merece una mirada hoy. Sin avisos no ocupa espacio. */
export default function Attention({ attention: { items, failed } }) {
  if (failed && !items.length) return <p className="notice" role="status">No se pudo comprobar si hay algo que revisar hoy.</p>;
  if (!items.length) return null;
  return (
    <section className="card attention" aria-labelledby="attention-title">
      <h2 id="attention-title">Qué revisar hoy</h2>
      <ul>
        {items.map((item, index) => {
          const { title, text, href, link } = NOTICES[item.kind](item);
          return <li key={`${item.kind}-${item.id ?? item.ticker ?? item.subject ?? item.account ?? item.year ?? index}`}>
            <p><strong>{title}</strong><span className="muted small">{text}</span></p>
            <Link href={href} className="small">{link}</Link>
          </li>;
        })}
      </ul>
    </section>
  );
}
