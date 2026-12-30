"use client";

import { useRouter } from "next/navigation";
import { useEffect, useRef, useState } from "react";
import { api } from "./lib/api";
import { destinations, seek } from "./lib/goTo";
import Icon from "./lib/Icon";

/** «Ir a…»: abre cualquier emisora, pantalla o sección desde donde estés (Ctrl+K). Solo navega. */
export default function GoTo({ screens }) {
  const router = useRouter();
  const dialog = useRef(null), input = useRef(null), stopSeeking = useRef(null);
  const [text, setText] = useState("");
  const [at, setAt] = useState(0);
  const [symbols, setSymbols] = useState([]);
  const [failed, setFailed] = useState(false);
  const items = destinations(text, screens, symbols);
  const current = Math.min(at, items.length - 1);

  function open() {
    if (document.querySelector("dialog[open]")) return; // no se encima a una confirmación
    setText(""); setAt(0); setFailed(false);
    dialog.current.showModal();
    input.current.focus();
    api("/api/v1/technical/symbols").then(setSymbols).catch(() => setFailed(true));
  }
  useEffect(() => {
    const onKey = (e) => {
      if ((e.ctrlKey || e.metaKey) && !e.altKey && !e.shiftKey && e.key.toLowerCase() === "k") { e.preventDefault(); open(); }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);
  useEffect(() => () => stopSeeking.current?.(), []);

  function go(item) {
    dialog.current.close();
    stopSeeking.current?.();
    const [path, id] = item.href.split("#");
    // Con la misma dirección el enrutador no haría nada, aunque ya hayas cambiado de pestaña a mano.
    if (!id && path.includes("?") && path === window.location.pathname + window.location.search) { window.location.reload(); return; }
    router.push(path);
    if (id) stopSeeking.current = seek(id);
  }
  function onKeyDown(e) {
    const step = { ArrowDown: 1, ArrowUp: -1 }[e.key];
    if (step && items.length) {
      e.preventDefault();
      const next = (current + step + items.length) % items.length;
      setAt(next);
      document.getElementById(`goto-${next}`)?.scrollIntoView({ block: "nearest" });
    }
    if (e.key === "Enter" && !e.nativeEvent.isComposing) { e.preventDefault(); if (items[current]) go(items[current]); }
  }

  return <>
    <button type="button" className="goto-open" title="Buscar (Ctrl+K)" aria-haspopup="dialog" aria-label="Ir a…" onClick={open}>
      <Icon name="search" size={19} /><span className="lbl">Ir a…</span><kbd aria-hidden="true">Ctrl K</kbd>
    </button>
    <dialog ref={dialog} className="goto-dialog" aria-label="Ir a" onClick={(e) => { if (e.target === dialog.current) dialog.current.close(); }}>
      <div className="goto-panel">
        <div className="goto-search">
          <Icon name="search" size={18} />
          <input ref={input} type="text" role="combobox" aria-label="Destino" aria-expanded="true" aria-controls="goto-list" aria-activedescendant={items.length ? `goto-${current}` : undefined}
            value={text} onChange={(e) => { setText(e.target.value); setAt(0); }} onKeyDown={onKeyDown} placeholder="NVDA, dividendos, respaldos…" autoComplete="off" spellCheck={false} maxLength={60} />
          <button type="button" className="ghost" aria-label="Cerrar" onClick={() => dialog.current.close()}><Icon name="close" size={18} /></button>
        </div>
        <ul id="goto-list" role="listbox" aria-label="Destinos">
          {items.map((item, i) => <li key={item.key} id={`goto-${i}`} role="option" aria-selected={i === current} onPointerMove={() => { if (i !== current) setAt(i); }} onClick={() => go(item)}>
            <span className="goto-name"><strong>{item.title}</strong>{item.sub && <small>{item.sub}</small>}</span><span className="goto-tag">{item.tag}</span>
          </li>)}
        </ul>
        {!items.length && <p className="muted" role="status">No encuentro «{text.trim()}» en la app. <button type="button" className="ghost" onClick={() => go({ href: "/tecnico" })}>Buscarla en Técnico</button></p>}
        {failed && <p className="muted small" role="status">No se pudieron cargar las emisoras; las pantallas sí funcionan.</p>}
      </div>
    </dialog>
  </>;
}
