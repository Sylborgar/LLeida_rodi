/* ============================================================
   RODI MOTOR SERVICES - Cámara de ruedas (JS puro)
   - Ruedas dinámicas: se empieza con una (FL) y se pueden añadir
   - Cada foto se muestra al recepcionista para VALIDARLA
     (Aceptar / Repetir) antes de guardarla
   - Bucle precheck (250 ms) -> 2 verdes seguidos -> captura
   ============================================================ */
"use strict";

// ---------- Referencias del DOM ----------
const video   = document.getElementById("video");
const canvas  = document.getElementById("mascara");
const ctx     = canvas.getContext("2d");
const elMensaje      = document.getElementById("mensaje");
const elPuntos       = document.getElementById("puntos");
const elMiniaturas   = document.getElementById("miniaturas");
const elTitulo       = document.getElementById("tituloPosicion");
const btnForzar      = document.getElementById("btnForzar");
const btnLinterna    = document.getElementById("btnLinterna");
const btnVolver      = document.getElementById("btnVolver");
const overlaySubida  = document.getElementById("overlayComprobando");
const checkMarcador  = document.getElementById("checkMarcador");
const pantallaEstado = document.getElementById("pantallaEstado");
const estadoTitulo   = document.getElementById("estadoTitulo");
const estadoTexto    = document.getElementById("estadoTexto");
const estadoIcono    = document.getElementById("estadoIcono");
const estadoAcciones = document.getElementById("estadoAcciones");
const overlayRevision = document.getElementById("overlayRevision");
const fotoRevision    = document.getElementById("fotoRevision");
const btnAceptarFoto  = document.getElementById("btnAceptarFoto");
const btnRepetirFoto  = document.getElementById("btnRepetirFoto");
const overlaySelector = document.getElementById("overlaySelector");
const selRuedas       = document.getElementById("selRuedas");
const selFotos        = document.getElementById("selFotos");
const selEstado       = document.getElementById("selEstado");
const btnEliminarSlot = document.getElementById("btnEliminarSlot");
const btnHacerFoto    = document.getElementById("btnHacerFoto");
const btnTerminarSel  = document.getElementById("btnTerminarSel");
const btnSelector     = document.getElementById("btnSelector");

// ---------- Estado ----------
const POSICIONES_BASE = ["FL", "FR", "RL", "RR"];
let posiciones = ["FL"];               // ruedas con fotos iniciadas
let selPos = null;                     // selección del panel selector
let selRol = null;
let stream = null;
let track  = null;
let guias  = {};                       // guías por rol (de GET /api/guias)
let orden  = ["rueda", "medida", "dot", "estado"];
let ladoFrame = 960;
let idxPos  = 0;                       // índice en posiciones
let idxRol  = 0;                       // índice en orden
let precheckActivo = false;
let precheckEnVuelo = false;           // nunca dos prechecks a la vez
let capturando = false;
let enRevision = false;                // foto mostrándose para validar
let pausaPrecheck = false;
let verdesSeguidos = 0;
let ultimoColor = "#fbc02d";
let torchActiva = false;
const hechos = {};                     // "FL·rueda" -> {url: objectURL|null}
const clave = (p, r) => p + "·" + r;

// ============================================================
// Utilidades básicas
// ============================================================
function dormir(ms) { return new Promise(r => setTimeout(r, ms)); }

function posicionActual() { return posiciones[idxPos]; }
function rolActual()      { return orden[idxRol]; }

function setMensaje(texto) {
    elMensaje.textContent = texto || "";
}

function mostrarPantallaEstado(icono, titulo, texto, acciones) {
    pantallaEstado.hidden = false;
    estadoIcono.className = "fa-solid " + icono;
    estadoTitulo.textContent = titulo;
    estadoTexto.innerHTML = texto || "";
    estadoAcciones.innerHTML = "";
    (acciones || []).forEach(a => {
        let el;
        if (a.boton) {
            // Acción con función (necesita gesto del usuario en iOS)
            el = document.createElement("button");
            el.type = "button";
            el.addEventListener("click", a.boton);
        } else {
            el = document.createElement("a");
            el.href = a.href;
        }
        el.className = a.clase;
        el.innerHTML = a.icono + "&nbsp; " + a.texto;
        estadoAcciones.appendChild(el);
    });
}

// ============================================================
// 1. Cámara
// ============================================================
async function abrirCamara() {
    stream = await navigator.mediaDevices.getUserMedia({
        video: { facingMode: "environment", width: { ideal: 1920 }, height: { ideal: 1440 } },
        audio: false
    });
    video.srcObject = stream;
    await video.play();
    track = stream.getVideoTracks()[0] || null;

    // Linterna: solo si el dispositivo la soporta (Chrome Android)
    try {
        const caps = track.getCapabilities ? track.getCapabilities() : {};
        if (caps && caps.torch) {
            btnLinterna.hidden = false;
        }
    } catch (e) { /* sin capabilities: oculto */ }
}

function pararCamara() {
    precheckActivo = false;
    if (stream) {
        stream.getTracks().forEach(t => t.stop());
        stream = null;
    }
}

// ============================================================
// 2. Máscara sobre el fotograma (coordenadas = fracciones del frame)
// ============================================================
function ajustarCanvas() {
    if (video.videoWidth && video.videoHeight) {
        canvas.width  = video.videoWidth;
        canvas.height = video.videoHeight;
        dibujarMascara(guias[rolActual()], ultimoColor, null);
    }
}

// Rectángulo redondeado como subpath de un Path2D
function pathRectRedondeado(path, x, y, w, h, r) {
    r = Math.min(r, w / 2, h / 2);
    path.moveTo(x + r, y);
    path.arcTo(x + w, y, x + w, y + h, r);
    path.arcTo(x + w, y + h, x, y + h, r);
    path.arcTo(x, y + h, x, y, r);
    path.arcTo(x, y, x + w, y, r);
    path.closePath();
}

// Forma de la guía como subpaths de un Path2D (en píxeles del frame)
function anadirForma(path, guia) {
    const W = canvas.width, H = canvas.height;
    if (!guia) return;
    if (guia.tipo === "circulo") {
        const r = guia.r * Math.min(W, H);
        path.arc(guia.cx * W, guia.cy * H, r, 0, Math.PI * 2);
    } else if (guia.forma === "banda") {
        const g = geomBanda(guia);
        path.moveTo(g.xTL, g.y0);
        path.quadraticCurveTo(g.cx, g.y0 - 2 * g.arco, g.xTR, g.y0);   // arco de la corona
        path.lineTo(g.xBR, g.y1);
        path.lineTo(g.xBL, g.y1);
        path.closePath();
    } else {
        const cx = guia.cx * W, cy = guia.cy * H;
        const ancho = guia.ancho * W;
        const alto = ancho / guia.aspecto;
        pathRectRedondeado(path, cx - ancho / 2, cy - alto / 2, ancho, alto, Math.min(28, alto * 0.14));
    }
}

// Banda de rodadura (rol estado): trapecio dentro del rectángulo de la guía (misma geometría que la API)
function geomBanda(guia) {
    const W = canvas.width, H = canvas.height;
    const cx = guia.cx * W, cy = guia.cy * H;
    const ancho = Math.min(guia.ancho * W, W), alto = Math.min(ancho / guia.aspecto, H);
    const y0 = Math.max(0, cy - alto / 2), y1 = Math.min(H, cy + alto / 2);
    const ta = ancho * (guia.arriba || 1) / 2;
    return { cx, y0, y1, alto: y1 - y0, arco: (guia.arco || 0) * (y1 - y0),
             xTL: cx - ta, xTR: cx + ta, xBL: cx - ancho / 2, xBR: cx + ancho / 2 };
}

// x del borde izquierdo / derecho del trapecio a la altura y
function bordeBanda(g, y, lado) {
    const t = (y - g.y0) / Math.max(1, g.y1 - g.y0);
    return lado < 0 ? g.xTL + (g.xBL - g.xTL) * t : g.xTR + (g.xBR - g.xTR) * t;
}

// Franja del TWI, divisores de zona y etiquetas encima de la guía de la banda
function dibujarExtrasBanda(guia) {
    const g = geomBanda(guia), W = canvas.width;
    const fs = Math.max(14, Math.round(W * 0.03));
    ctx.save();
    ctx.lineWidth = Math.max(3, Math.round(W * 0.003));
    ctx.setLineDash([fs * 0.7, fs * 0.5]);
    // divisores ZONA A | CENTRO | ZONA B (siguen la perspectiva del trapecio)
    ctx.strokeStyle = "rgba(48, 214, 120, 0.95)";
    for (const f of (guia.zonas || [])) {
        ctx.beginPath();
        ctx.moveTo(g.xTL + (g.xTR - g.xTL) * f, g.y0 - g.arco);
        ctx.lineTo(g.xBL + (g.xBR - g.xBL) * f, g.y1);
        ctx.stroke();
    }
    // franja del TWI
    if (guia.twi) {
        const ya = g.y0 + guia.twi[0] * g.alto, yb = g.y0 + guia.twi[1] * g.alto;
        const xa = bordeBanda(g, ya, -1) - fs * 0.3, xb = bordeBanda(g, yb, 1) + fs * 0.3;
        ctx.fillStyle = "rgba(255, 214, 0, 0.16)";
        ctx.fillRect(xa, ya, xb - xa, yb - ya);
        ctx.strokeStyle = "rgba(255, 214, 0, 0.95)";
        ctx.strokeRect(xa, ya, xb - xa, yb - ya);
        etiqueta("◀ TWI aquí", Math.min(W - fs * 6.2, xb + fs * 0.4), (ya + yb) / 2, fs, "#FFD600");
    }
    ctx.setLineDash([]);
    // etiquetas de zona abajo y consejo arriba
    const zs = guia.zonas || [1 / 3, 2 / 3], yz = g.y1 - fs * 1.2;
    const xz = f => g.xBL + (g.xBR - g.xBL) * f;
    [["ZONA A", (0 + zs[0]) / 2], ["CENTRO", (zs[0] + zs[1]) / 2], ["ZONA B", (zs[1] + 1) / 2]]
        .forEach(([t, f]) => etiqueta(t, xz(f), yz, fs * 0.85, "#30D678", true));
    etiqueta("Arco de arriba = borde de la rueda, con fondo claro detrás", g.cx, Math.max(fs, g.y0 - g.arco - fs * 1.1),
             fs * 0.7, "#FFFFFF", true);
    ctx.restore();
}

function etiqueta(texto, x, y, fs, color, centrada) {
    ctx.font = `700 ${Math.round(fs)}px "Fira Sans Condensed", system-ui, sans-serif`;
    const w = ctx.measureText(texto).width, pad = fs * 0.35;
    const x0 = centrada ? x - w / 2 : x;
    ctx.fillStyle = "rgba(20, 20, 20, 0.75)";
    ctx.fillRect(x0 - pad, y - fs * 0.75, w + 2 * pad, fs * 1.3);
    ctx.fillStyle = color;
    ctx.textBaseline = "middle";
    ctx.fillText(texto, x0, y - fs * 0.1);
}

function dibujarMascara(guia, color, circuloDetectado) {
    const W = canvas.width, H = canvas.height;
    if (!W || !H) return;
    ctx.clearRect(0, 0, W, H);

    // Oscurecer todo menos la guía (fill evenodd)
    const pTodo = new Path2D();
    pTodo.rect(0, 0, W, H);
    anadirForma(pTodo, guia);
    ctx.fillStyle = "rgba(0, 0, 0, 0.55)";
    ctx.fill(pTodo, "evenodd");

    if (!guia) return;

    // Borde de color de la guía
    const pBorde = new Path2D();
    anadirForma(pBorde, guia);
    ctx.lineWidth = Math.max(6, Math.round(W * 0.004));
    ctx.strokeStyle = color;
    ctx.stroke(pBorde);
    if (guia.forma === "banda") dibujarExtrasBanda(guia);

    // Rueda detectada: línea fina blanca semitransparente
    if (circuloDetectado && Array.isArray(circuloDetectado) && circuloDetectado.length === 3) {
        const pCirc = new Path2D();
        const m = Math.min(W, H);
        pCirc.arc(circuloDetectado[0] * W, circuloDetectado[1] * H, circuloDetectado[2] * m, 0, Math.PI * 2);
        ctx.lineWidth = 2;
        ctx.strokeStyle = "rgba(255, 255, 255, 0.7)";
        ctx.stroke(pCirc);
    }
}

// ============================================================
// 3. Fotogramas y envío
// ============================================================
function fotograma(ladoMax, calidad) {
    return new Promise((resolve, reject) => {
        if (!video.videoWidth) { reject(new Error("sin video")); return; }
        const vw = video.videoWidth, vh = video.videoHeight;
        const escala = Math.min(1, ladoMax / Math.max(vw, vh));
        const w = Math.max(1, Math.round(vw * escala));
        const h = Math.max(1, Math.round(vh * escala));
        const aux = document.createElement("canvas");
        aux.width = w; aux.height = h;
        aux.getContext("2d").drawImage(video, 0, 0, w, h);
        aux.toBlob(b => b ? resolve(b) : reject(new Error("toBlob fallo")), "image/jpeg", calidad);
    });
}

async function enviar(url, blob) {
    const fd = new FormData();
    fd.append("file", blob, "foto.jpg");
    const res = await fetch(url, { method: "POST", body: fd });
    if (!res.ok) throw new Error("HTTP " + res.status);
    return res.json();
}

// ============================================================
// 4. Progreso: puntos y miniaturas (ruedas dinámicas)
// ============================================================
function slotHecho(p, r) { return !!hechos[clave(p, r)]; }

function refrescarProgreso() {
    // Título
    elTitulo.textContent = posicionActual() + " · " + rolActual();

    // Puntos: un grupo por rueda añadida
    elPuntos.innerHTML = "";
    posiciones.forEach(p => {
        const grupo = document.createElement("div");
        grupo.className = "grupo-puntos";
        orden.forEach(r => {
            const punto = document.createElement("span");
            punto.className = "punto";
            if (slotHecho(p, r)) punto.classList.add("hecho");
            if (p === posicionActual() && r === rolActual()) punto.classList.add("actual");
            grupo.appendChild(punto);
        });
        elPuntos.appendChild(grupo);
    });

    // Miniaturas re-tocables
    elMiniaturas.innerHTML = "";
    posiciones.forEach(p => {
        orden.forEach(r => {
            const btn = document.createElement("button");
            btn.type = "button";
            btn.className = "mini";
            btn.title = p + " · " + r;
            const hecho = hechos[clave(p, r)];
            if (hecho) {
                btn.classList.add("hecho");
                if (hecho.url) {
                    const img = document.createElement("img");
                    img.src = hecho.url;
                    img.alt = p + " " + r;
                    btn.appendChild(img);
                } else {
                    btn.textContent = p;
                }
                const badge = document.createElement("span");
                badge.className = "badge-hecha";
                badge.innerHTML = "<i class='fa-solid fa-check'></i>";
                btn.appendChild(badge);
            } else {
                btn.textContent = p;
            }
            if (p === posicionActual() && r === rolActual()) btn.classList.add("actual");
            btn.title = "Toca para repetir o eliminar esta foto";
            btn.addEventListener("click", function () {
                if (!hecho) return;           // solo se gestionan las hechas
                abrirSelectorEn(p, r);        // selector: repetir o eliminar
            });
            elMiniaturas.appendChild(btn);
        });
    });
}

// Abrir el selector situado en un slot concreto (miniatura tocada):
// desde ahí se puede repetir ("Hacer esta foto") o eliminar
function abrirSelectorEn(p, r) {
    selPos = p;
    selRol = r;
    mostrarSelector();
}

function repetirFoto(p, r) {
    if (capturando || enRevision) return;
    const c = clave(p, r);
    if (hechos[c]) {
        if (hechos[c].url) URL.revokeObjectURL(hechos[c].url);
        delete hechos[c];
    }
    idxPos = posiciones.indexOf(p);
    idxRol = orden.indexOf(r);
    verdesSeguidos = 0;
    ultimoColor = COLORES.amarillo;
    refrescarProgreso();
    setMensaje(CONSEJOS[rolActual()] || "");
    dibujarMascara(guias[rolActual()], ultimoColor, null);
    if (!precheckActivo) {                 // si estábamos en una pantalla, reactiva
        precheckActivo = true;
        pantallaEstado.hidden = true;
        buclePrecheck();
    }
}

function totalHechas() {
    return Object.keys(hechos).length;
}

// ============================================================
// 5. Bucle de precheck (~250 ms, nunca en paralelo)
// ============================================================
async function buclePrecheck() {
    if (!precheckActivo || precheckEnVuelo || capturando || enRevision || pausaPrecheck) {
        if (precheckActivo) setTimeout(buclePrecheck, 250);
        return;
    }
    precheckEnVuelo = true;
    try {
        const blob = await fotograma(ladoFrame, 0.8);          // frame reducido, JPEG 0.8
        const r = await enviar("/api/precheck/" + rolActual(), blob);
        procesarPrecheck(r);
    } catch (e) {
        // Sin conexión o error de la API: avisa y reintenta sin romper el bucle
        setMensaje("Sin conexión con el análisis. Reintentando…");
        verdesSeguidos = 0;
    } finally {
        precheckEnVuelo = false;
    }
    if (precheckActivo) setTimeout(buclePrecheck, 250);
}

function procesarPrecheck(r) {
    const color = COLORES[r.estado] || COLORES.amarillo;
    ultimoColor = color;
    dibujarMascara(guias[rolActual()], color, r.circulo || null);
    setMensaje(r.mensaje || "");

    // Linterna automática si la escena está oscura (no en rueda entera)
    if (r.codigo === "oscura" && rolActual() !== "rueda") {
        encenderLinterna();
    }

    if (r.estado === "verde") {
        verdesSeguidos++;
        if (verdesSeguidos >= 2) {
            verdesSeguidos = 0;
            tomarFoto(false);              // captura automática
        }
    } else {
        verdesSeguidos = 0;
    }
}

// ============================================================
// 6. Captura -> VALIDACIÓN del recepcionista -> subida
// ============================================================
let revisionPendiente = null;   // {pos, rol, blob, url, forzada}

function tomarFoto(forzada) {
    if (capturando || enRevision) return;
    if (!stream || !video.videoWidth) return;
    capturando = true;
    pausaPrecheck = true;
    fotograma(999999, 0.92)                // resolución completa, JPEG 0.92
        .then(blob => {
            // Mostrar la foto para que el recepcionista la valide
            revisionPendiente = {
                pos: posicionActual(),
                rol: rolActual(),
                blob: blob,
                url: URL.createObjectURL(blob),
                forzada: !!forzada
            };
            enRevision = true;
            fotoRevision.src = revisionPendiente.url;
            overlayRevision.classList.add("activo");
            setMensaje("");
        })
        .catch(e => {
            setMensaje("Error al hacer la foto (" + e.message + "). Reintentando…");
            setTimeout(reanudarPrecheck, 1500);
        })
        .finally(() => { capturando = false; });
}

async function aceptarFoto() {
    if (!enRevision || !revisionPendiente) return;
    const { pos, rol, blob, url, forzada } = revisionPendiente;
    enRevision = false;
    overlayRevision.classList.remove("activo");
    overlaySubida.classList.add("activo");          // "Comprobando…"
    btnAceptarFoto.disabled = true;
    btnRepetirFoto.disabled = true;

    const urlSubida = "/api/capturas/" + encodeURIComponent(CAPTURA) +
                      "/ruedas/" + pos + "/fotos/" + rol;

    let r = null;
    let apiDisponible = true;
    try {
        r = await enviar(urlSubida, blob);
    } catch (errSubida) {
        apiDisponible = false;
    }

    if (apiDisponible && r && r.ok === true) {
        // ---- Aceptada por la API ----
        hechos[clave(pos, rol)] = { url: url };
        registrarFoto(pos, rol, forzada);
        dibujarMascara(guias[rol], COLORES.verde, null);
        checkMarcador.classList.add("activo");
        if (navigator.vibrate) navigator.vibrate(100);
        refrescarProgreso();
        await dormir(800);
        checkMarcador.classList.remove("activo");
        revisionPendiente = null;
        overlaySubida.classList.remove("activo");
        btnAceptarFoto.disabled = false;
        btnRepetirFoto.disabled = false;
        volverAlSelector();
    } else if (apiDisponible) {
        // ---- Rechazada por la API: primera incidencia gravedad "error" ----
        const incs = (r && r.incidencias) || [];
        const inc = incs.find(i => i.gravedad === "error") || incs[0];
        revisionPendiente = null;
        overlaySubida.classList.remove("activo");
        btnAceptarFoto.disabled = false;
        btnRepetirFoto.disabled = false;
        dibujarMascara(guias[rol], COLORES.rojo, null);
        setMensaje((inc && inc.mensaje) || "La foto no ha pasado la revisión. Inténtalo de nuevo.");
        await dormir(1500);
        reanudarPrecheck();
    } else {
        // ---- API no disponible: se registra en MySQL (forzada, sin verificación) ----
        hechos[clave(pos, rol)] = { url: url };
        registrarFoto(pos, rol, true);
        dibujarMascara(guias[rol], COLORES.verde, null);
        checkMarcador.classList.add("activo");
        if (navigator.vibrate) navigator.vibrate(100);
        setMensaje("Foto registrada (API no disponible: sin verificación).");
        refrescarProgreso();
        await dormir(800);
        checkMarcador.classList.remove("activo");
        revisionPendiente = null;
        overlaySubida.classList.remove("activo");
        btnAceptarFoto.disabled = false;
        btnRepetirFoto.disabled = false;
        volverAlSelector();
    }
}

function rechazarFoto() {
    if (revisionPendiente && revisionPendiente.url) {
        URL.revokeObjectURL(revisionPendiente.url);
    }
    revisionPendiente = null;
    enRevision = false;
    overlayRevision.classList.remove("activo");
    setMensaje(CONSEJOS[rolActual()] || "");
    reanudarPrecheck();
}

btnAceptarFoto.addEventListener("click", aceptarFoto);
btnRepetirFoto.addEventListener("click", rechazarFoto);

// Después de registrar una foto: siguiente rol de la MISMA rueda
// (las fotos añadidas se ven arriba como miniaturas; tocando una
// miniatura se abre el selector para repetirla o eliminarla)
function trasRegistrarFoto() {
    refrescarProgreso();
    const siguienteRol = idxRol < orden.length - 1;
    if (siguienteRol) {
        idxRol++;
        verdesSeguidos = 0;
        ultimoColor = COLORES.amarillo;
        setMensaje(CONSEJOS[rolActual()] || "");
        dibujarMascara(guias[rolActual()], ultimoColor, null);
        pausaPrecheck = false;
        buclePrecheck();
    } else {
        // Rueda completa: al selector (añadir otra rueda, eliminar fotos, terminar)
        volverAlSelector();
    }
}

function volverAlSelector() {
    precheckActivo = false;
    selPos = posicionActual();
    selRol = rolActual();
    renderSelector();
    overlaySelector.classList.add("activo");
}

// ============================================================
// 7. Selector: elegir rueda, foto y orden (dinámico)
// ============================================================
function siguientePosicionLibre() {
    return POSICIONES_BASE.find(p => !posiciones.includes(p)) || null;
}

function mostrarSelector() {
    precheckActivo = false;               // el bucle se detiene en el selector
    if (!selPos || !posiciones.includes(selPos)) selPos = posicionActual();
    if (!selRol || !orden.includes(selRol)) selRol = rolActual();
    renderSelector();
    overlaySelector.classList.add("activo");
}

function renderSelector() {
    // Chips de ruedas (las 4, con contador de hechas)
    selRuedas.innerHTML = "";
    POSICIONES_BASE.forEach(p => {
        const hechas = orden.filter(r => slotHecho(p, r)).length;
        const b = document.createElement("button");
        b.type = "button";
        b.className = "chip-slot" + (p === selPos ? " seleccionado" : "") +
                      (hechas === orden.length ? " completa" : "");
        b.innerHTML = "<span>" + p + "</span><span class='chip-sub'>" +
                      ETIQUETAS_POSICION[p] + " · " + hechas + "/" + orden.length + "</span>";
        b.addEventListener("click", function () {
            selPos = p;
            if (!posiciones.includes(p)) posiciones.push(p);   // al elegirla, se añade
            renderSelector();
        });
        selRuedas.appendChild(b);
    });

    // Chips de fotos (roles) de la rueda seleccionada
    selFotos.innerHTML = "";
    orden.forEach(r => {
        const hecha = slotHecho(selPos, r);
        const b = document.createElement("button");
        b.type = "button";
        b.className = "chip-slot" + (r === selRol ? " seleccionado" : "") +
                      (hecha ? " completa" : "");
        b.innerHTML = "<span>" + r.charAt(0).toUpperCase() + r.slice(1) + "</span><span class='chip-sub'>" +
                      (hecha ? "hecha ✓" : "sin foto") + "</span>";
        b.addEventListener("click", function () {
            selRol = r;
            renderSelector();
        });
        selFotos.appendChild(b);
    });

    // Estado del slot elegido
    const hecha = slotHecho(selPos, selRol);
    selEstado.innerHTML = hecha
        ? "<i class='fa-solid fa-circle-check' style='color:var(--verde-ok)'></i> Ya está hecha: <strong>repetirla</strong> o <strong>eliminarla</strong>."
        : "Sin hacer todavía.";
    btnEliminarSlot.hidden = !hecha;
    btnTerminarSel.hidden = totalHechas() === 0;
    // Botón principal con la selección, para que quede claro qué se va a hacer
    btnHacerFoto.innerHTML = "<i class='fa-solid fa-camera'></i>&nbsp; Hacer foto · " +
                             selPos + " · " + selRol.charAt(0).toUpperCase() + selRol.slice(1);
}

// Prepara el flujo de disparo para el slot elegido en el selector
function empezarFotoSeleccionada() {
    if (!posiciones.includes(selPos)) posiciones.push(selPos);
    idxPos = posiciones.indexOf(selPos);
    idxRol = orden.indexOf(selRol);
    verdesSeguidos = 0;
    ultimoColor = COLORES.amarillo;
    overlaySelector.classList.remove("activo");
    refrescarProgreso();
    setMensaje(CONSEJOS[rolActual()] || "");
    dibujarMascara(guias[rolActual()], ultimoColor, null);
    precheckActivo = true;
    buclePrecheck();
}

// Eliminar una foto concreta ya hecha (BD + estado local)
async function eliminarSlot() {
    if (!slotHecho(selPos, selRol)) return;
    if (!confirm("¿Eliminar la foto " + selPos + " · " + selRol + "? Tendrás que hacerla de nuevo.")) return;
    try {
        await fetch("registrar_foto.php", {
            method: "POST",
            headers: { "Content-Type": "application/json", "X-CSRF": CSRF },
            body: JSON.stringify({
                accion: "eliminar",
                id_expediente: EXP_ID,
                posicion: selPos,
                rol: selRol
            })
        });
    } catch (e) { /* seguimos aunque el registro falle */ }
    const c = clave(selPos, selRol);
    if (hechos[c] && hechos[c].url) URL.revokeObjectURL(hechos[c].url);
    delete hechos[c];
    refrescarProgreso();
    renderSelector();
}

function fin() {
    precheckActivo = false;
    overlaySelector.classList.remove("activo");
    pararCamara();
    refrescarProgreso();
    const nRuedas = posiciones.length;
    mostrarPantallaEstado(
        "fa-circle-check",
        totalHechas() + " fotos guardadas",
        "Fotos de " + nRuedas + " rueda" + (nRuedas === 1 ? "" : "s") +
        " (" + posiciones.join(", ") + ") registradas en el expediente.",
        [
            { href: "expediente.php?id=" + EXP_ID, clase: "boton-principal", icono: "<i class='fa-solid fa-folder-open'></i>", texto: "Volver al expediente" },
            { href: "panel.php", clase: "boton-secundario", icono: "<i class='fa-solid fa-house'></i>", texto: "Ir al panel" }
        ]
    );
}

// ============================================================
// 8. Guardar en MySQL tras cada ok:true (backend registrar_foto.php)
//    - Verificación server-side con GET .../check de la API
//    - foto_rueda (estado de UI) + informacion (ruta del archivo)
//    + Lanzar la LECTURA en segundo plano cuando toca (medida + dot)
// ============================================================
const estadoLectura = {};   // "FL" -> pendiente | lista | error

async function registrarFoto(pos, rol, forzada) {
    try {
        const r = await fetch("registrar_foto.php", {
            method: "POST",
            headers: { "Content-Type": "application/json", "X-CSRF": CSRF },
            body: JSON.stringify({
                id_expediente: EXP_ID,
                captura: CAPTURA,
                posicion: pos,
                rol: rol,
                forzada: forzada ? 1 : 0
            })
        });
        const body = await r.json().catch(() => ({}));
        lanzarLecturaSiToca(pos);
        return body;
    } catch (e) { /* el flujo de cámara no se interrumpe */ }
}

// En cuanto la rueda tiene medida + dot: lectura en segundo plano
// (no bloquea la cámara; el estado se consulta en la ficha)
function lanzarLecturaSiToca(pos) {
    if (estadoLectura[pos]) return;    // ya lanzada
    const rolesHechos = orden.filter(r => slotHecho(pos, r));
    if (rolesHechos.includes("medida") && rolesHechos.includes("dot")) {
        estadoLectura[pos] = "pendiente";
        fetch(`/api/capturas/${encodeURIComponent(CAPTURA)}/ruedas/${pos}/lectura`, { method: "POST" })
            .then(r => { estadoLectura[pos] = r.ok ? "lista" : "error"; })
            .catch(() => { estadoLectura[pos] = "error"; });
    }
}

// ============================================================
// 9. Linterna
// ============================================================
async function encenderLinterna() {
    if (!track || torchActiva) return;
    try {
        await track.applyConstraints({ advanced: [{ torch: true }] });
        torchActiva = true;
        btnLinterna.classList.add("activa");
    } catch (e) { /* silencioso */ }
}

async function apagarLinterna() {
    if (!track || !torchActiva) return;
    try {
        await track.applyConstraints({ advanced: [{ torch: false }] });
        torchActiva = false;
        btnLinterna.classList.remove("activa");
    } catch (e) { /* silencioso */ }
}

btnLinterna.addEventListener("click", function () {
    if (torchActiva) apagarLinterna(); else encenderLinterna();
});

// ============================================================
// 10. Cargar guías de la API (una vez al abrir)
// ============================================================
async function cargarGuias() {
    setMensaje("Cargando guías de la cámara…");
    try {
        const res = await fetch("/api/guias");
        if (!res.ok) throw new Error("HTTP " + res.status);
        const g = await res.json();
        ladoFrame = g.lado_frame || 960;
        if (Array.isArray(g.orden) && g.orden.length) orden = g.orden;
        guias = g.guias || {};
    } catch (e) {
        setMensaje("La API de análisis no responde. Reintentando…");
        setTimeout(cargarGuias, 2000);
        return;
    }
    setMensaje("");
    refrescarProgreso();
    // Abrimos el selector: el recepcionista elige rueda y foto
    mostrarSelector();
}

// ============================================================
// 11. Pantallas de arranque, permisos y errores
// ============================================================
const VOLVER_EXP = { href: "expediente.php?id=" + EXP_ID, clase: "boton-secundario", icono: "<i class='fa-solid fa-arrow-left'></i>", texto: "Volver al expediente" };

function contextoInseguro() {
    return !window.isSecureContext || !navigator.mediaDevices || !navigator.mediaDevices.getUserMedia;
}

// Pantalla inicial: en iOS getUserMedia necesita el toque del usuario
function pantallaInicio() {
    let texto = "Elige la rueda y la foto que quieras hacer, en el orden que prefieras. " +
                "Cada foto la revisarás antes de guardarla. Después podrás añadir más fotos o terminar.";
    if (contextoInseguro()) {
        texto = "Esta pantalla necesita HTTPS. Abre la web empezando por <strong style='color:var(--amarillo)'>https://</strong> (no http://).";
    }
    mostrarPantallaEstado(
        "fa-camera",
        "Cámara de ruedas",
        texto,
        [
            { boton: abrirCamaraYArrancar, clase: "boton-principal", icono: "<i class='fa-solid fa-camera'></i>", texto: "Abrir cámara" },
            VOLVER_EXP
        ]
    );
}

// Pantalla por tipo de error de cámara
function pantallaErrorCamara(e) {
    pararCamara();
    const nombre = (e && e.name) || "";

    if (contextoInseguro()) {
        const urlHttps = "https://" + location.host + location.pathname + location.search;
        mostrarPantallaEstado(
            "fa-lock",
            "Necesitas HTTPS",
            "La cámara solo funciona sobre HTTPS. Abre esta misma página con:<br>" +
            "<strong style='color:var(--amarillo); word-break:break-all'>" + urlHttps + "</strong>",
            [
                { href: urlHttps, clase: "boton-principal", icono: "<i class='fa-solid fa-lock'></i>", texto: "Abrir en HTTPS" },
                VOLVER_EXP
            ]
        );
        return;
    }

    if (nombre === "NotAllowedError" || nombre === "PermissionDeniedError") {
        mostrarPantallaEstado(
            "fa-video-slash",
            "Permiso de cámara bloqueado",
            "En el <strong>iPhone</strong>, permite la cámara para este sitio:<br>" +
            "<strong>1)</strong> Toca <strong>AA</strong> en la barra de direcciones → " +
            "<strong>Ajustes del sitio web</strong> → <strong>Cámara</strong> → <strong>Permitir</strong>.<br>" +
            "<strong>2)</strong> O en <strong>Ajustes → Apps → Safari → Cámara</strong> → Permitir.<br>" +
            "Después toca el botón de abajo y acepta el permiso.",
            [
                { boton: abrirCamaraYArrancar, clase: "boton-principal", icono: "<i class='fa-solid fa-video'></i>", texto: "Dar permiso e intentar de nuevo" },
                VOLVER_EXP
            ]
        );
        return;
    }

    if (nombre === "NotReadableError" || nombre === "TrackStartError") {
        mostrarPantallaEstado(
            "fa-camera-rotate",
            "Cámara ocupada",
            "La cámara la está usando otra aplicación. Ciérrala (o desbloquea el móvil) y vuelve a intentarlo.",
            [
                { boton: abrirCamaraYArrancar, clase: "boton-principal", icono: "<i class='fa-solid fa-rotate-right'></i>", texto: "Intentar de nuevo" },
                VOLVER_EXP
            ]
        );
        return;
    }

    if (nombre === "NotFoundError" || nombre === "OverconstrainedError") {
        mostrarPantallaEstado(
            "fa-camera",
            "Cámara no encontrada",
            "No se ha encontrado la cámara trasera del dispositivo. Comprueba que el dispositivo tiene cámara y inténtalo de nuevo.",
            [
                { boton: abrirCamaraYArrancar, clase: "boton-principal", icono: "<i class='fa-solid fa-rotate-right'></i>", texto: "Intentar de nuevo" },
                VOLVER_EXP
            ]
        );
        return;
    }

    mostrarPantallaEstado(
        "fa-triangle-exclamation",
        "No se pudo abrir la cámara",
        (e && e.message ? "Detalle: " + e.message + ". " : "") + "Comprueba el permiso y la conexión segura (HTTPS).",
        [
            { boton: abrirCamaraYArrancar, clase: "boton-principal", icono: "<i class='fa-solid fa-rotate-right'></i>", texto: "Intentar de nuevo" },
            VOLVER_EXP
        ]
    );
}

// Abrir cámara: se llama SIEMPRE desde un toque (gesto, requerido por iOS)
async function abrirCamaraYArrancar() {
    if (contextoInseguro()) {
        pantallaErrorCamara({ name: "insecure" });
        return;
    }
    pantallaEstado.hidden = true;
    setMensaje("Abriendo cámara…");
    try {
        await abrirCamara();
    } catch (e) {
        pantallaErrorCamara(e);
        return;
    }
    ajustarCanvas();
    dibujarMascara(null, ultimoColor, null);
    await cargarGuias();
}

// ============================================================
// 12. Fotos previas en BD + arranque y salida
// ============================================================
// Reconstruye las ruedas ya fotografiadas para CONTINUAR donde se dejó
function inicializarDesdeBD() {
    POSICIONES_BASE.forEach(p => {
        const roles = FOTOS_PREVIAS[p];
        if (roles && roles.length) {
            if (!posiciones.includes(p)) posiciones.push(p);
            roles.forEach(rol => {
                if (!hechos[clave(p, rol)]) hechos[clave(p, rol)] = { url: null };
            });
        }
    });
    // Empezar por la primera rueda que no esté completa
    idxPos = 0;
    let colocada = false;
    for (let i = 0; i < posiciones.length; i++) {
        const incompleta = orden.some(r => !hechos[clave(posiciones[i], r)]);
        if (incompleta) { idxPos = i; colocada = true; break; }
    }
    if (!colocada) idxPos = posiciones.length - 1;
}

function iniciar() {
    // Ruedas y fotos ya registradas en MySQL (continuar donde se dejó)
    inicializarDesdeBD();

    // Posición preseleccionada por URL (?pos=FL) desde "Añadir rueda"
    if (POS_INICIAL && POSICIONES_BASE.includes(POS_INICIAL)) {
        if (!posiciones.includes(POS_INICIAL)) posiciones.push(POS_INICIAL);
        idxPos = posiciones.indexOf(POS_INICIAL);
        selPos = POS_INICIAL;
    }

    refrescarProgreso();
    btnVolver.addEventListener("click", pararCamara);
    window.addEventListener("pagehide", pararCamara);
    window.addEventListener("beforeunload", pararCamara);
    video.addEventListener("loadedmetadata", ajustarCanvas);
    window.addEventListener("resize", ajustarCanvas);
    window.addEventListener("orientationchange", ajustarCanvas);

    btnForzar.addEventListener("click", function () {
        if (enRevision || capturando) return;
        if (!stream || !video.videoWidth) return;
        tomarFoto(true);                   // "Capturar igualmente"
    });

    btnSelector.addEventListener("click", function () {
        if (enRevision || capturando) return;
        mostrarSelector();                 // cambiar de rueda/foto en cualquier momento
    });

    // Botones del selector
    btnHacerFoto.addEventListener("click", function () {
        if (!selPos || !selRol) return;
        empezarFotoSeleccionada();
    });
    btnEliminarSlot.addEventListener("click", eliminarSlot);
    btnTerminarSel.addEventListener("click", function () {
        if (totalHechas() === 0) return;
        fin();
    });

    pantallaInicio();                      // la cámara se abre con un toque
}

iniciar();