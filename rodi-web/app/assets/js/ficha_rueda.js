/* ============================================================
   RODI MOTOR SERVICES - Ficha de la rueda (semáforo + confirmación)
   - GET /api/.../lectura (o POST si no hay lectura aún)
   - Colores por `nivel` de la API (no se recalculan)
   - Corrección de campos comparando con la foto
   - Confirmar -> PUT -> backend guarda en MySQL
   ============================================================ */
"use strict";

const $ = (id) => document.getElementById(id);
const esperar = (ms) => new Promise(r => setTimeout(r, ms));

let umbrales = { alta: 0.85, media: 0.6, colores: COLORES };
let lecturaOriginal = null;
let confirmada = false;

// ---------- Utilidades ----------
async function apiGet(url) {
    const r = await fetch(url);
    let body = null;
    try { body = await r.json(); } catch (e) { /* sin cuerpo */ }
    if (!r.ok) {
        const err = new Error((body && body.detail) || ("HTTP " + r.status));
        err.status = r.status;
        err.body = body;
        throw err;
    }
    return body;
}

function setEstado(html) { $("estadoFicha").innerHTML = html; }
function ocultarEstado() { $("estadoFicha").innerHTML = ""; }

function spinnerEstado(texto) {
    setEstado(`<div class="estado-caja">
        <div class="spinner" style="margin: 0 auto 14px;"></div>
        ${texto}
    </div>`);
}

// ---------- Semáforo por campo ----------
function pintarCampo(campo, c, foco) {
    const input = $("f_" + campo);
    const icono = $("icono_" + campo);
    const motivo = $("motivo_" + campo);
    const color = umbrales.colores[c.nivel] || COLORES.media;

    input.value = c.valor ?? "";
    input.style.borderColor = color;
    input.title = (c.motivos || []).join("\n");

    icono.className = "cl-icono fa-solid " + (ICONOS[c.nivel] || "fa-circle-question");
    icono.style.color = color;

    // Motivo (media/baja): el primero de la API
    const motivoTexto = (c.nivel !== "alta" && (c.motivos || [])[0]);
    if (motivoTexto) {
        motivo.hidden = false;
        motivo.querySelector("span").textContent = motivoTexto;
    } else {
        motivo.hidden = true;
    }

    // Datos derivados de extra (en gris pequeño)
    const extra = $("extra_" + campo);
    const e = c.extra || {};
    let extraTexto = "";
    if (campo === "indice_carga" && e.kg) extraTexto = e.kg + " kg";
    if (campo === "velocidad" && e.kmh) extraTexto = e.kmh + " km/h";
    if (campo === "dot" && e.anio) {
        extraTexto = "semana " + (e.semana ?? "?") + "/" + e.anio +
                     " · " + String(e.antiguedad_anios ?? "?").replace(".", ",") + " años";
    }
    extra.innerHTML = extraTexto;

    // DOT de más de 6 años: alerta naranja
    if (campo === "dot" && (e.antiguedad_anios ?? 0) > 6) {
        extra.innerHTML += `<span class="cl-alerta-anios">
            <i class="fa-solid fa-triangle-exclamation"></i> Neumático de más de 6 años</span>`;
    }

    // Botón para comparar con la foto de origen
    const btnFoto = $("foto_" + campo);
    if (c.foto) {
        btnFoto.hidden = false;
        btnFoto.dataset.foto = c.foto;
    } else {
        btnFoto.hidden = true;
    }

    // Foco inicial: primer campo rojo (baja)
    if (foco && c.nivel === "baja" && document.activeElement.tagName !== "INPUT") {
        input.focus();
    }
}

// Comparar la medida con las demás ruedas del expediente
async function avisarMedidaDistinta() {
    const cMedida = (lecturaOriginal.campos || {}).medida;
    if (!cMedida || !cMedida.valor) return;
    for (const p of POSICIONES) {
        if (p === POS) continue;
        try {
            const l = await apiGet(`${API}/capturas/${CAPTURA}/ruedas/${p}/lectura`);
            const otra = ((l.campos || {}).medida || {}).valor;
            if (otra && otra !== cMedida.valor) {
                const aviso = document.createElement("div");
                aviso.className = "cl-alerta-medida";
                aviso.innerHTML = `<i class="fa-solid fa-triangle-exclamation"></i>
                    Medida distinta a la de la rueda ${p} (${otra})`;
                $("avisosExtra").appendChild(aviso);
            }
        } catch (e) { /* esa rueda no tiene lectura: se ignora */ }
    }
}

let nivelApiPorCampo = {};   // nivel que trajo la API (para restaurar al vaciar)
let valorApiPorCampo = {};

// Marca un campo como VALIDADO a mano (verde), con o sin valor
function aplicarValidado(campo, valor) {
    const input = $("f_" + campo);
    input.value = valor ?? "";
    input.style.borderColor = COLORES.alta;
    const icono = $("icono_" + campo);
    icono.className = "cl-icono fa-solid fa-circle-check";
    icono.style.color = COLORES.alta;
    $("motivo_" + campo).hidden = true;
    $("extra_" + campo).innerHTML = "corregido a mano";
}

function pintar(lectura) {
    lecturaOriginal = lectura;
    ocultarEstado();
    $("tarjetaLectura").hidden = false;

    $("badgeRevisar").hidden = !(lectura.needs_review === true);
    let focoPendiente = true;
    for (const campo of CAMPOS) {
        const c = (lectura.campos || {})[campo] || { valor: null, nivel: "baja", motivos: ["Sin lectura"], extra: {} };
        nivelApiPorCampo[campo] = c.nivel || "baja";
        valorApiPorCampo[campo] = c.valor;
        pintarCampo(campo, c, focoPendiente);
        if (c.nivel === "baja") focoPendiente = false;
    }
    $("badgeConfirmada").hidden = true;

    // Correcciones manuales guardadas: prioridad sobre la lectura IA (verde)
    for (const campo of CAMPOS) {
        if (Object.prototype.hasOwnProperty.call(OVERRIDES, campo)) {
            aplicarValidado(campo, OVERRIDES[campo]);
        }
    }
    avisarMedidaDistinta();
}

// ---------- Comparar con la foto ----------
function abrirFoto(fotoRol) {
    $("imgFoto").src = `/fotos-api/${CAPTURA}/${POS}/${fotoRol}.jpg`;
    $("overlayFotoTexto").textContent = `Foto «${fotoRol}» de la rueda ${POS}. Toca fuera para cerrar.`;
    $("overlayFoto").classList.add("activa");
}
document.querySelectorAll(".cl-ver-foto").forEach(btn => {
    btn.addEventListener("click", function (e) {
        e.stopPropagation();
        if (this.dataset.foto) abrirFoto(this.dataset.foto);
    });
});
$("btnCerrarFoto").addEventListener("click", () => $("overlayFoto").classList.remove("activa"));
$("overlayFoto").addEventListener("click", function (e) {
    if (e.target === this) this.classList.remove("activa");
});

// Tocar el campo también abre su foto
CAMPOS.forEach(campo => {
    $("f_" + campo).addEventListener("click", function () {
        const foto = $("foto_" + campo).dataset.foto;
        if (foto) abrirFoto(foto);
    });
});

// ---------- Cargar la lectura ----------
async function cargarFicha() {
    spinnerEstado("Leyendo neumático con IA…<br><small>Puede tardar hasta 30 segundos.</small>");
    try {
        const lectura = await apiGet(`${API}/capturas/${CAPTURA}/ruedas/${POS}/lectura`);
        pintar(lectura);
    } catch (e) {
        if (e.status === 404) {
            // Sin lectura: lanzar POST (si falta alguna foto, la API lo dice)
            await lanzarLectura();
        } else if (e.status === 502) {
            estadoGeminiCaido();
        } else {
            setEstado(`<div class="estado-caja">
                <i class="fa-solid fa-triangle-exclamation" style="color:var(--rojo-error); font-size:2rem;"></i><br>
                ${e.message}<br><br>
                <button type="button" class="boton-principal" onclick="cargarFicha()">
                <i class="fa-solid fa-rotate-right"></i> Reintentar</button>
            </div>`);
        }
    }
}

async function lanzarLectura() {
    // Comprobar primero qué fotos faltan (GET check)
    try {
        const check = await apiGet(`${API}/capturas/${CAPTURA}/ruedas/${POS}/check`);
        if ((check.faltan || []).length > 0) {
            setEstado(`<div class="estado-caja">
                <i class="fa-solid fa-camera vacio-icono" style="color:var(--texto-apagado); font-size:2rem;"></i><br>
                Faltan fotos de esta rueda: <strong style="color:#fff">${(check.faltan || []).join(", ")}</strong><br><br>
                <a href="camara_ruedas.php?exp=${EXP_ID}&pos=${POS}" class="boton-principal enlace-secundario"
                   style="display:inline-flex; align-items:center; justify-content:center;">
                <i class="fa-solid fa-camera"></i>&nbsp; Abrir cámara</a>
            </div>`);
            return;
        }
    } catch (e) { /* sin check: seguimos y dejamos que la lectura lo diga */ }

    spinnerEstado("Leyendo neumático con IA…<br><small>Puede tardar hasta 30 segundos.</small>");
    try {
        const lectura = await apiPost(`${API}/capturas/${CAPTURA}/ruedas/${POS}/lectura`);
        pintar(lectura);
    } catch (e) {
        if (e.status === 502) estadoGeminiCaido();
        else if (e.status === 404) {
            setEstado(`<div class="estado-caja">
                <i class="fa-solid fa-camera vacio-icono" style="color:var(--texto-apagado); font-size:2rem;"></i><br>
                Faltan fotos para poder leer la rueda.<br><br>
                <a href="camara_ruedas.php?exp=${EXP_ID}&pos=${POS}" class="boton-principal enlace-secundario"
                   style="display:inline-flex; align-items:center; justify-content:center;">
                <i class="fa-solid fa-camera"></i>&nbsp; Abrir cámara</a>
            </div>`);
        } else {
            setEstado(`<div class="estado-caja">
                <i class="fa-solid fa-triangle-exclamation" style="color:var(--rojo-error); font-size:2rem;"></i><br>
                ${e.message}<br><br>
                <button type="button" class="boton-principal" onclick="cargarFicha()">
                <i class="fa-solid fa-rotate-right"></i> Reintentar</button>
            </div>`);
        }
    }
}

function estadoGeminiCaido() {
    setEstado(`<div class="estado-caja">
        <i class="fa-solid fa-robot" style="color:var(--rojo-error); font-size:2rem;"></i><br>
        El servicio de lectura (Gemini) no responde.<br>
        <strong style="color:#fff">No se ha perdido nada:</strong> las fotos siguen guardadas.<br><br>
        <button type="button" class="boton-principal" id="btnReintentarLectura">
        <i class="fa-solid fa-rotate-right"></i> Reintentar lectura</button>
        <br><a href="expediente.php?id=${EXP_ID}" class="boton-secundario enlace-secundario"
        style="display:inline-flex; align-items:center; justify-content:center; margin-top:12px;">
        Volver al expediente</a>
    </div>`);
    $("btnReintentarLectura").addEventListener("click", lanzarLectura);
}

async function apiPost(url) {
    const r = await fetch(url, { method: "POST" });
    let body = null;
    try { body = await r.json(); } catch (e) { /* */ }
    if (!r.ok) {
        const err = new Error((body && body.detail) || ("HTTP " + r.status));
        err.status = r.status;
        err.body = body;
        throw err;
    }
    return body;
}

// ---------- Guardar cambios (correcciones manuales a MySQL) ----------
async function guardarCambios() {
    if (!lecturaOriginal) return;
    const btn = $("btnConfirmar");
    btn.disabled = true;
    btn.innerHTML = "<i class='fa-solid fa-spinner fa-spin'></i>&nbsp; Guardando…";

    // Limpiar avisos anteriores
    document.querySelectorAll("#tarjetaLectura .mensaje-ok, #tarjetaLectura .mensaje-error")
        .forEach(el => el.remove());

    try {
        const valores = {};
        for (const campo of CAMPOS) {
            const c = (lecturaOriginal.campos || {})[campo] || { valor: null };
            const v = $("f_" + campo).value.trim() || null;
            if (v !== c.valor) valores[campo] = v;
        }
        if (Object.keys(valores).length === 0) {
            const aviso = document.createElement("div");
            aviso.className = "mensaje-ok";
            aviso.innerHTML = "<i class='fa-solid fa-circle-check'></i> Sin cambios que guardar.";
            $("tarjetaLectura").prepend(aviso);
            return;
        }
        const r = await fetch("guardar_correccion.php", {
            method: "POST",
            headers: { "Content-Type": "application/json", "X-CSRF": CSRF },
            body: JSON.stringify({ id_expediente: EXP_ID, posicion: POS, valores })
        });
        const b = await r.json().catch(() => ({}));
        if (!r.ok || !b.ok) throw new Error(b.error || ("HTTP " + r.status));

        // Los campos guardados quedan VALIDADOS a mano (verde) al instante
        for (const campo of Object.keys(valores)) {
            lecturaOriginal.campos[campo] = lecturaOriginal.campos[campo] || { extra: {}, motivos: [] };
            lecturaOriginal.campos[campo].valor = valores[campo];
            nivelApiPorCampo[campo] = "alta";
            valorApiPorCampo[campo] = valores[campo];
            aplicarValidado(campo, valores[campo]);
        }
        const aviso = document.createElement("div");
        aviso.className = "mensaje-ok";
        aviso.innerHTML = "<i class='fa-solid fa-circle-check'></i> Cambios guardados en el expediente.";
        $("tarjetaLectura").prepend(aviso);
    } catch (e) {
        const aviso = document.createElement("div");
        aviso.className = "mensaje-error";
        aviso.textContent = "Error al guardar: " + e.message;
        $("tarjetaLectura").prepend(aviso);
    } finally {
        btn.disabled = false;
        btn.innerHTML = "<i class='fa-solid fa-floppy-disk'></i>&nbsp; Guardar cambios";
    }
}
$("btnConfirmar").addEventListener("click", guardarCambios);

// ---------- Validación en vivo: escribir en un campo lo valida al instante ----------
CAMPOS.forEach(campo => {
    $("f_" + campo).addEventListener("input", function () {
        if (this.value.trim() !== "") {
            aplicarValidado(campo, this.value);
            $("extra_" + campo).innerHTML = "escrito a mano — pulsa «Guardar cambios»";
        } else {
            const c = (lecturaOriginal.campos || {})[campo] ||
                      { valor: valorApiPorCampo[campo], nivel: nivelApiPorCampo[campo] || "baja", extra: {}, motivos: [] };
            pintarCampo(campo, c, false);
        }
    });
});

// ---------- Arranque ----------
(async function () {
    // Umbrales de la API (una vez). Si falla, usa los por defecto.
    try {
        const u = await apiGet(`${API}/confianza/umbrales`);
        if (u && u.colores) umbrales = u;
    } catch (e) { /* valores por defecto */ }
    cargarFicha();
})();