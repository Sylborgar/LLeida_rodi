/* Estado de la rueda · página autónoma servida por la API en /estado/?captura=EXP-0003[&pos=FL][&embed=1]
   Rutas relativas: funciona igual en local (/estado/) y detrás de Apache (/api/estado/). */
"use strict";
const q = new URLSearchParams(location.search);
const CAP = q.get("captura") || "";
const EMBED = q.get("embed") === "1";
const API = new URL("./", location.href);          // .../estado/
const POS = ["FL", "FR", "RL", "RR"];
const NOMBRE = { FL: "Delantera izq.", FR: "Delantera der.", RL: "Trasera izq.", RR: "Trasera der." };
const TXT = { ilegal: "ILEGAL", cambiar: "CAMBIAR", planificar: "PLANIFICAR", correcto: "CORRECTO" };
const LEGAL = { CUMPLE: "cumple el mínimo legal", NO_CUMPLE: "NO cumple el mínimo legal", DUDOSO: "dudoso respecto al mínimo legal" };
const ZONA = { zone_a: "A", center: "C", zone_b: "B" };
let sel = q.get("pos"), resumen = null;

const $ = id => document.getElementById(id);
const fmt = v => (v === null || v === undefined) ? "—" : Number(v).toFixed(1).replace(".", ",");
const el = (tag, txt, cls) => { const e = document.createElement(tag); if (txt !== undefined) e.textContent = txt; if (cls) e.className = cls; return e; };

if (EMBED) document.body.classList.add("embed");
$("capTit").textContent = CAP ? "· " + CAP : "";

function altura() {   // el iframe del expediente se ajusta al contenido
  if (EMBED && parent !== window) parent.postMessage({ type: "rodi-estado-height", h: document.documentElement.scrollHeight }, "*");
}
new ResizeObserver(altura).observe(document.body);

async function api(path, opts) {
  const r = await fetch(new URL(path, API), opts);
  const b = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(b.detail || ("HTTP " + r.status));
  return b;
}

/* ---------- vista del coche ---------- */
function pintarCoche() {
  const c = $("coche");
  c.querySelectorAll(".rueda").forEach(b => b.remove());
  for (const p of POS) {
    const r = (resumen && resumen.ruedas[p]) || null;
    const b = el("button", undefined, "rueda" + (p === sel ? " sel" : ""));
    b.type = "button";
    b.dataset.status = r && r.status ? r.status : "";
    b.disabled = !r;
    const t = el("b"); t.append(el("span", "", "punto"), p);
    b.append(t, el("span", r ? (r.min_mm !== null ? fmt(r.min_mm) + " mm" + (r.needs_review ? " ⚠" : "") : "sin medida") : "sin fotos"));
    b.title = NOMBRE[p];
    b.addEventListener("click", () => { sel = p; pintarCoche(); cargarFicha(); });
    c.append(b);
  }
}

async function cargarResumen() {
  if (!CAP) { $("avisoGlobal").hidden = false; $("avisoGlobal").textContent = "Falta ?captura=EXP-XXXX en la dirección."; return; }
  try {
    resumen = await api(encodeURIComponent(CAP));
  } catch (e) {
    $("avisoGlobal").hidden = false; $("avisoGlobal").textContent = "No se puede cargar: " + e.message; return;
  }
  const hay = Object.keys(resumen.ruedas);
  if (!hay.length) { $("avisoGlobal").hidden = false; $("avisoGlobal").textContent = "Todavía no hay fotos de ninguna rueda en este expediente."; }
  if (!sel || !resumen.ruedas[sel]) sel = hay[0] || null;
  pintarCoche();
  if (sel) cargarFicha();
}

/* ---------- ficha ---------- */
async function cargarFicha(datos) {
  const f = datos || await api(`${encodeURIComponent(CAP)}/${sel}`).catch(e => ({ error: e.message }));
  if (f.error) { $("avisoGlobal").hidden = false; $("avisoGlobal").textContent = f.error; return; }
  $("ficha").hidden = false;
  const fu = f.fusion, fl = f.flanco || {};
  $("fPos").textContent = `${sel} · ${NOMBRE[sel]}`;
  const partes = [fl.medida || "medida sin leer"];
  if (fl.dot) partes.push(fl.dot + (fl.antiguedad_anios != null ? ` (${fmt(fl.antiguedad_anios)} años)` : ""));
  $("fFlanco").textContent = partes.join(" · ");
  const bd = $("fBadge");
  bd.className = "badge " + (fu.status || "");
  bd.textContent = fu.status ? TXT[fu.status] + (f.confirmado ? " ✓" : "") : "SIN MEDIDA";

  // escala 0-8 mm
  const pc = v => Math.max(0, Math.min(100, v / 8 * 100));
  if (fu.min_mm !== null) {
    $("fMarca").style.display = "block"; $("fMarca").style.left = pc(fu.min_mm) + "%";
    const u = fu.unc || 0;
    $("fUnc").style.display = u ? "block" : "none";
    $("fUnc").style.left = pc(fu.min_mm - u) + "%"; $("fUnc").style.width = (pc(fu.min_mm + u) - pc(fu.min_mm - u)) + "%";
    const v = $("fValor"); v.textContent = "";
    v.append(el("b", fmt(fu.min_mm)), ` ± ${fmt(fu.unc)} mm · `, LEGAL[fu.legal] || "", ` · fuente: ${fu.fuente.join(" + ")}`);
  } else {
    $("fMarca").style.display = "none"; $("fUnc").style.display = "none";
    $("fValor").textContent = "Sin medida todavía.";
  }

  // silueta
  const s = f.silueta;
  const img = f.imagenes || {};
  $("silImg").hidden = !img.silueta;
  if (img.silueta) $("silImg").src = new URL(img.silueta, API) + "?t=" + Date.now();
  $("silVacio").hidden = !!f.fotos.estado;
  $("silBtn").hidden = !f.fotos.estado;
  const sd = $("silDatos"); sd.textContent = "";
  if (s) {
    if (s.min_mm !== null) {
      const li = el("li"); li.append("Mínimo ", el("b", fmt(s.min_mm) + " ± " + fmt(s.unc) + " mm")); sd.append(li);
      if (s.grooves_mm && s.grooves_mm.length) sd.append(el("li", "Ranuras: " + s.grooves_mm.map(fmt).join(" · ") + " mm"));
      sd.append(el("li", `Confianza ${fmt(s.confidence)} · ${s.legal_status || ""}`));
    } else sd.append(el("li", "Sin medida: " + (s.error || (s.warnings || [])[0] || "la silueta no se ve")));
  }

  // sombra
  const w = f.sombra;
  $("somImg").hidden = !img.sombra;
  if (img.sombra) $("somImg").src = new URL(img.sombra, API) + "?t=" + Date.now();
  const wd = $("somDatos"); wd.textContent = "";
  if (!w) wd.append(el("li", "Sin foto con linterna (opcional: mejora la medida y comprueba el TWI)."));
  else {
    const z = w.zones_mm || {};
    const li = el("li"); li.append("Zonas ", el("b", Object.keys(ZONA).map(k => ZONA[k] + " " + fmt(z[k])).join(" · ") + " mm")); wd.append(li);
    if (w.twi_text) wd.append(el("li", "TWI: " + w.twi_text));
    if (!w.verified) wd.append(el("li", "⚠ " + (w.reason || "no verificada")));
    else wd.append(el("li", `Confianza ${fmt(w.confidence)}`));
  }
  $("somSubir").open = !w;

  // motivos y recomendaciones
  const lista = (cont, titulo, items) => {
    cont.textContent = ""; cont.hidden = !items.length;
    if (!items.length) return;
    cont.append(el("b", titulo)); const ul = el("ul"); items.forEach(t => ul.append(el("li", t))); cont.append(ul);
  };
  lista($("fMotivos"), fu.needs_review ? "Revisar" : "Notas", fu.motivos || []);
  lista($("fRecs"), "Recomendación", fu.recomendaciones || []);

  const g = f.profundimetro;
  $("gInfo").textContent = g ? `Guardado: ${fmt(g.mm)} mm (${g.fecha}). Manda sobre los análisis.` : "Si la mides con el profundímetro, ese valor manda y sirve para calibrar.";
  $("confBtn").textContent = f.confirmado ? "Confirmado ✓ (volver a confirmar)" : "Confirmar estado de la rueda";
  $("fAct").textContent = f.actualizado ? "Actualizado " + f.actualizado.replace("T", " ") : "";
  altura();
}

async function accion(btn, fn) {
  btn.disabled = true; const t = btn.textContent; btn.textContent = "Analizando…";
  try { const f = await fn(); await cargarFicha(f); resumen = await api(encodeURIComponent(CAP)); pintarCoche(); }
  catch (e) { alert("Error: " + e.message); }
  finally { btn.disabled = false; btn.textContent = t; }
}

$("silBtn").addEventListener("click", () => accion($("silBtn"), () =>
  api(`${encodeURIComponent(CAP)}/${sel}/silueta`, { method: "POST" })));

$("somForm").addEventListener("submit", ev => {
  ev.preventDefault();
  const fd = new FormData(ev.target);
  if (!fd.get("linterna2") || !fd.get("linterna2").size) fd.delete("linterna2");
  accion($("somBtn"), () => api(`${encodeURIComponent(CAP)}/${sel}/sombra`, { method: "POST", body: fd }));
});

$("gBtn").addEventListener("click", () => {
  const mm = parseFloat(String($("gMm").value).replace(",", "."));
  if (!(mm >= 0 && mm <= 20)) { alert("Introduce los mm (0-20)"); return; }
  accion($("gBtn"), () => api(`${encodeURIComponent(CAP)}/${sel}/profundimetro`, {
    method: "POST", headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ mm, zona: $("gZona").value || null })
  }));
});

$("confBtn").addEventListener("click", () => accion($("confBtn"), () =>
  api(`${encodeURIComponent(CAP)}/${sel}/confirmar`, { method: "POST" })));

cargarResumen();
