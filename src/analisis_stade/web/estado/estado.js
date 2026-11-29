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
const iaPedido = {};   // una petición automática del mapa con IA por rueda

const COLOR = { ilegal: "#e5484d", cambiar: "#f08c00", planificar: "#F6D000", correcto: "#30a46c" };
const $ = id => document.getElementById(id);
const fmt = v => (v === null || v === undefined) ? "—" : Number(v).toFixed(1).replace(".", ",");
const fmt2 = v => (v === null || v === undefined) ? "—" : Number(v).toFixed(2).replace(".", ",");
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

/* ---------- perfil de la corona en mm (SVG, como el notebook 05) ---------- */
function perfilSVG(p, ranuras) {
  const NS = "http://www.w3.org/2000/svg";
  const W = 640, H = 230, ml = 40, mr = 10, mt = 28, mb = 34;
  const xs = p.x_mm, ys = p.depth_mm;
  const xmax = Math.max(...xs, 1);
  const ymax = Math.max(5, Math.ceil(Math.max(...ys, ...ranuras.map(r => r.mm || 0)) + 1));
  const X = v => ml + v / xmax * (W - ml - mr), Y = v => mt + (1 - (v + 0.5) / (ymax + 0.5)) * (H - mt - mb);
  const svg = document.createElementNS(NS, "svg");
  svg.setAttribute("viewBox", `0 0 ${W} ${H}`);
  svg.setAttribute("role", "img");
  svg.setAttribute("aria-label", "Profundidad de cada ranura a lo largo de la corona, en mm");
  const add = (tag, at, txt) => { const e = document.createElementNS(NS, tag); for (const k in at) e.setAttribute(k, at[k]); if (txt !== undefined) e.textContent = txt; svg.append(e); return e; };
  for (let v = 0; v <= ymax; v++) {   // rejilla y eje y
    add("line", { x1: ml, x2: W - mr, y1: Y(v), y2: Y(v), stroke: "#5a5b5b", "stroke-width": 0.5 });
    add("text", { x: ml - 6, y: Y(v) + 4, "text-anchor": "end", fill: "#b1b0b0", "font-size": 11 }, v);
  }
  for (const [v, col, t] of [[1.6, COLOR.ilegal, "mín. legal 1,6"], [2.2, COLOR.cambiar, "cambiar 2,2"], [4, COLOR.planificar, "planificar 4"]]) {
    add("line", { x1: ml, x2: W - mr, y1: Y(v), y2: Y(v), stroke: col, "stroke-width": 1.2, "stroke-dasharray": "6 4" });
    add("text", { x: W - mr - 2, y: Y(v) - 3, "text-anchor": "end", fill: col, "font-size": 10.5 }, t);
  }
  add("path", { d: xs.map((x, i) => (i ? "L" : "M") + X(x).toFixed(1) + " " + Y(ys[i]).toFixed(1)).join(" "),
                fill: "none", stroke: "#ffffff", "stroke-width": 1.6, "stroke-linejoin": "round" });
  ranuras.forEach((r, k) => {
    if (r.x_mm === null || r.x_mm === undefined || r.mm === null) return;
    add("circle", { cx: X(r.x_mm), cy: Y(r.mm), r: 5, fill: COLOR[r.status] || "#7b7c7c", stroke: "#fff", "stroke-width": 1.5 });
    add("text", { x: X(r.x_mm), y: Y(r.mm) - 10 - (k % 2) * 13, "text-anchor": "middle", fill: "#fff", "font-size": 11.5, "font-weight": 600 },
        `#${r.id} ${fmt2(r.mm)}±${fmt2(r.unc)}`);
  });
  add("text", { x: ml + (W - ml - mr) / 2, y: H - 6, "text-anchor": "middle", fill: "#b1b0b0", "font-size": 11 }, "posición en la corona (mm)");
  add("text", { x: 12, y: mt - 12, fill: "#b1b0b0", "font-size": 11 }, "profundidad (mm)");
  return svg;
}

/* ---------- vista del coche ---------- */
function pintarTabla() {
  const tb = $("resBody"); tb.textContent = "";
  const ruedas = (resumen && resumen.ruedas) || {};
  $("resumen").hidden = !Object.keys(ruedas).length;
  for (const p of POS) {
    const r = ruedas[p];
    if (!r) continue;
    const tr = el("tr"); if (p === sel) tr.className = "sel";
    const c1 = el("td"); c1.append(el("b", p), " " + NOMBRE[p]);
    const mm = r.min_mm !== null ? fmt2(r.min_mm) + " ± " + fmt2(r.unc) + " mm" + (r.needs_review ? " ⚠" : "") : "sin medida";
    const cam = el("td", r.cambiar || "—", "cam"); cam.style.color = COLOR[r.status] || "";
    const cf = r.confianza;
    const nivel = cf === null || cf === undefined ? "" : (cf >= 0.75 ? "alta" : cf >= 0.5 ? "media" : "baja");
    const c5 = el("td", cf === null || cf === undefined ? "—" : Math.round(cf * 100) + " % (" + nivel + ")", nivel ? "conf-" + nivel : "");
    tr.append(c1, el("td", r.medida || "—"), el("td", mm), cam, c5);
    tr.addEventListener("click", () => { sel = p; pintarCoche(); cargarFicha(); });
    tb.append(tr);
  }
}

function pintarCoche() {
  pintarTabla();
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

  const img = f.imagenes || {};
  // mapa de calor con IA (Depth Anything + Roboflow): se genera solo la 1.ª vez que se abre la rueda
  const ia = f.mapa_ia;
  $("iaImg").hidden = !img.mapa_ia;
  if (img.mapa_ia) $("iaImg").src = new URL(img.mapa_ia, API) + "?t=" + Date.now();
  const idd = $("iaDatos"); idd.textContent = "";
  if (ia) {
    const z = ia.depth_mm || {};
    if (Object.values(z).some(v => v !== null && v !== undefined)) {
      const li = el("li"); li.append("Zonas (orientativo) ", el("b", Object.keys(ZONA).map(k => ZONA[k] + " " + fmt(z[k])).join(" · ") + " mm"));
      idd.append(li);
    }
    if (ia.roboflow && ia.roboflow.class) idd.append(el("li", `Roboflow: ${ia.roboflow.class} (confianza ${Math.round((ia.roboflow.confidence || 0) * 100)} %)`));
    if (ia.relativo) idd.append(el("li", "Mapa RELATIVO: el pipeline no ha podido dar mm con esta foto; el color solo compara zonas de la misma banda (rojo = menos relieve)."));
    idd.append(el("li", `Confianza ${fmt(ia.confidence)}` + (ia.reason ? " · " + ia.reason : "")));
  }
  $("iaVacio").hidden = !!img.mapa_ia;
  $("iaVacio").textContent = !f.mapa_ia_disponible ? "El mapa con IA no está instalado en este servidor (Depth Anything necesita torch y transformers)."
    : !f.fotos.estado ? "Falta la foto «estado»." : (ia ? "No se pudo generar el mapa con esta foto." : "Generando el mapa con IA…");
  $("iaBtn").hidden = !(f.mapa_ia_disponible && f.fotos.estado);
  $("iaBtn").textContent = ia ? "Regenerar mapa con IA" : "Generar mapa con IA";
  if (f.mapa_ia_disponible && f.fotos.estado && !ia && !iaPedido[sel]) {
    iaPedido[sel] = true;
    accion($("iaBtn"), () => api(`${encodeURIComponent(CAP)}/${sel}/mapa_ia`, { method: "POST" }));
  }

  // mapa de calor (visión clásica, orientativo)
  $("mapaImg").hidden = !img.heatmap;
  if (img.heatmap) $("mapaImg").src = new URL(img.heatmap, API) + "?t=" + Date.now();
  $("mapaVacio").hidden = !!img.heatmap;

  // visión clásica: silueta + perfil en mm + tabla de ranuras
  const s = f.silueta;
  const src = n => new URL(img[n], API) + "?t=" + Date.now();
  const midio = !!(s && s.min_mm !== null && s.min_mm !== undefined);
  $("recImg").hidden = !img.recorte;
  if (img.recorte) $("recImg").src = src("recorte");
  $("fotoImg").hidden = !(img.estado && !img.recorte);       // si no se localizó la rueda: la foto tal cual
  if (img.estado && !img.recorte) $("fotoImg").src = src("estado");
  $("silImg").hidden = !(img.silueta && midio);
  if (img.silueta) $("silImg").src = src("silueta");
  $("pasoSil").hidden = $("silImg").hidden;
  $("silVacio").hidden = !!f.fotos.estado;
  $("silBtn").hidden = !f.fotos.estado;
  const per = $("perfil");
  per.textContent = "";
  per.hidden = !(midio && s.perfil && s.perfil.x_mm && s.perfil.x_mm.length);
  $("pasoPerfil").hidden = per.hidden;
  if (!per.hidden) per.append(perfilSVG(s.perfil, s.ranuras || []));
  const tb = $("silTabla").querySelector("tbody"); tb.textContent = "";
  const rr = (s && s.ranuras) || [];
  $("silTabla").hidden = !rr.length;
  for (const r of rr) {
    const tr = el("tr"), c1 = el("td"), pt = el("span", "", "pt");
    pt.style.background = COLOR[r.status] || "var(--nada)";
    c1.append(pt, "#" + r.id);
    const st = el("td", TXT[r.status] || "—", "st"); st.style.color = COLOR[r.status] || "";
    tr.append(c1, el("td", (r.zona || "—") + (r.principal ? "" : " (fuera de los 3/4 centrales)")),
              el("td", fmt2(r.mm) + " ± " + fmt2(r.unc) + " mm"), st);
    tb.append(tr);
  }
  const sd = $("silDatos"); sd.textContent = "";
  if (s) {
    if (s.min_mm !== null) {
      const li = el("li"); li.append("Mínimo ", el("b", fmt2(s.min_mm) + " ± " + fmt2(s.unc) + " mm")); sd.append(li);
      sd.append(el("li", `Confianza ${fmt(s.confidence)} · ${s.legal_status || ""}` +
        (s.ancho_seccion_mm ? ` · escala con ancho de sección ${s.ancho_seccion_mm} mm` : "")));
    } else {
      sd.append(el("li", "La foto no sirve para la visión clásica: " + (s.error || (s.warnings || [])[0] || "la silueta no se ve")));
      sd.append(el("li", "Repetir la foto «estado»: rueda de pie, móvil de frente a la banda, y que el borde de arriba de " +
        "la rueda se vea recortado contra un fondo claro y liso (pared), sin suelo ni objetos justo al lado."));
    }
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
  $("mSom").open = !!w;      // plegado salvo que ya haya una medida con linterna

  // conclusión: estado + predicción + recomendación + motivo (texto de la API)
  const c = fu.conclusion;
  $("fConc").hidden = !c;
  if (c) {
    $("fConc").className = "conclusion " + (c.estado || "");
    $("cBadge").className = "badge " + (c.estado || "");
    $("cBadge").textContent = c.estado ? TXT[c.estado] : "SIN MEDIDA";
    $("cTitulo").textContent = c.titulo;
    $("cPred").textContent = c.prediccion;
    $("cRec").textContent = c.recomendacion;
    $("cMot").textContent = c.motivo;
  }
  const av = $("fMotivos"); av.textContent = "";
  const items = fu.needs_review ? (fu.motivos || []) : [];
  av.hidden = !items.length;
  if (items.length) { av.append(el("b", "Avisos para el técnico")); const ul = el("ul"); items.forEach(t => ul.append(el("li", t))); av.append(ul); }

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

$("iaBtn").addEventListener("click", () => accion($("iaBtn"), () =>
  api(`${encodeURIComponent(CAP)}/${sel}/mapa_ia`, { method: "POST" })));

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
