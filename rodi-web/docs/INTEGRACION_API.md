# Contrato de la API de análisis (LLeida_rodi)

La web **no llama a Gemini**: todo pasa por la API FastAPI servida en el mismo
dominio bajo `/api` (proxy de Apache con `timeout=120`). La API guarda fotos y
lecturas en su disco (`data/wheels/`) y devuelve JSON. **No toca MySQL.**

## Autenticación

La API no autentica por sí misma: Apache la protege con la cookie de sesión de
la web (`rodi_api`, creada en el login). Sin esa cookie → 403.

## Endpoints usados por la web

| Método y ruta | Cuerpo | Respuesta | Uso |
|---|---|---|---|
| `GET /api/guias` | — | `{lado_frame, orden[], guias{rol:{tipo,cx,cy,r?,ancho?,aspecto?}}}` | Al abrir la cámara: orden y máscaras (nunca hardcodear) |
| `POST /api/precheck/{rol}` | multipart `file` (frame reducido a `lado_frame`, JPEG 0.8) | `{estado: rojo\|amarillo\|verde, codigo, mensaje, circulo?, ms}` | Bucle cada ~250 ms, nunca dos en paralelo |
| `POST /api/capturas/{captura}/ruedas/{pos}/fotos/{rol}` | multipart `file` (frame completo, JPEG 0.92) | `{ok, incidencias[{codigo,gravedad,mensaje}], ...}` | Con 2 verdes seguidos o «Capturar igualmente». Errores: 400 captura/pos, 415 no-imagen |
| `GET /api/capturas/{captura}/ruedas/{pos}/check` | — | `{ok, faltan[], repetir[]}` | Qué falta al reabrir una rueda |
| `POST /api/capturas/{captura}/ruedas/{pos}/lectura` | — | `LecturaRueda` (404 si faltan medida/dot; 502 si Gemini falla) | 5–30 s. Lectura con IA en 2º plano |
| `GET /api/capturas/{captura}/ruedas/{pos}/lectura` | — | `LecturaRueda` guardada | Polling de la ficha (cada 3 s) |
| `PUT /api/capturas/{captura}/ruedas/{pos}/lectura` | JSON `{"valores": {campo: valor}}` ({} = aceptar todo) | `LecturaRueda` con `confirmado: true`; 400 si el campo no existe | Correcciones manuales del técnico |
| `GET /api/confianza/umbrales` | — | `{alta, media, colores{}}` | Colores del semáforo (una vez) |

## LecturaRueda (resumen)

```json
{
  "captura": "EXP-0003", "posicion": "FL",
  "campos": {
    "<marca|modelo|medida|indice_carga|velocidad|dot>": {
      "valor": "205/55R16", "confianza": 0.93,
      "nivel": "alta | media | baja",
      "motivos": ["por qué no es verde"],
      "extra": {"ancho_mm":205,"perfil":55,"construccion":"R","llanta_pulgadas":16},
      "lecturas": ["cruda 1", "cruda 2"],
      "regla": "ok | corregido | invalido | vacio",
      "foto": "medida"
    }
  },
  "confianza_global": 0.74, "needs_review": true,
  "umbrales": {"alta": 0.85, "media": 0.6},
  "modelo": "gemini-3.5-flash",
  "fotos": {"rueda": "...", "medida": "...", "dot": "..."},
  "confirmado": false
}
```

## Reglas del backend web (lo que guarda MySQL)

1. **No fiarse del cliente**: tras el PUT de confirmación, el backend re-lee
   `GET .../lectura` y comprueba `confirmado: true` antes de guardar.
2. **Correcciones manuales** (`lectura_manual`) se guardan en MySQL **sin PUT**:
   la confirmación se aplica al generar el informe.
3. **Rutas de fotos** (`Informacion`) se registran tras verificar server-side
   el `check` de la API (una fila por foto, etiqueta `POS_rol`).
4. **`Informe.jsons`** se monta cuando todas las ruedas fotografiadas están
   confirmadas: `{"FL": <lectura confirmada>, ...}`.
5. **Colores del semáforo**: siempre el `nivel` de la API. Nunca recalcular
   con la confianza.

## Posiciones

`FL` (delantera izq.) · `FR` (delantera der.) · `RL` (trasera izq.) · `RR` (trasera der.).
No se usan `BL`/`BR`.

## Carrocería: vídeo 360° y modelo 3D

El recepcionista graba una vuelta al coche y la sube desde el expediente. La API detecta los daños (YOLO en CPU, sin Gemini), los asigna a una pieza y los muestra en el modelo 3D (`web_utils/coche.glb`). La sesión de daños usa **el código del expediente** (`EXP-0003`).

| Método y ruta | Cuerpo | Respuesta | Uso |
|---|---|---|---|
| `POST /api/damage/analyze` | multipart `video` + `session=EXP-0003` | `{session_id, status:"processing"}` al momento. 400 sesión inválida, 409 ya analizando, 415 no es vídeo | Botón «Grabar / subir vídeo 360°». El análisis va **en segundo plano** (1-3 min), así que el proxy no corta a los 120 s |
| `GET /api/damage/{sesion}/status` | — | `{status: none\|processing\|done\|error, progress 0-1, n_damages?, error?}` | Polling cada 3 s mientras `processing` |
| `GET /api/damage/{sesion}` | — | `damages.json` (ver abajo). 404 si no hay análisis | Lista de daños en `expediente.php` (server-side) |
| `GET /api/damage/viewer/?session=EXP-0003&embed=1&lang=es` | — | Visor 3D (three.js en local, sin CDN) | `<iframe>` en el expediente |
| `GET /api/damage/results/{sesion}/crops/dmg_001.jpg` | — | Vista general con elipse numerada (`_zoom.jpg` = ampliación) | Miniaturas y **fotos del informe PDF** |
| `GET /api/damage/sessions` | — | `[{session_id, video, created_at, n_damages}]` | Solo para la demo |

`damages.json` (resumen; un elemento por daño ya agrupado entre fotogramas):

```json
{
  "session": "EXP-0003", "video": "EXP-0003.mp4",
  "damages": [{
    "id": 1, "class": "dent", "label_es": "Golpe", "label_ca": "Cop",
    "part": "right_quarter_panel", "part_es": "Aleta trasera derecha", "side": "right",
    "confidence": 0.89, "n_frames": 3, "time_s": [25.5, 26.0],
    "best_frame": "crops/dmg_001.jpg", "zoom_frame": "crops/dmg_001_zoom.jpg", "color": "#e4572e"
  }],
  "views": {"front": "crops/view_front.jpg", "right": "...", "back": "...", "left": "..."},
  "warnings": []
}
```

El nivel del semáforo en la web es `alta` si confidence ≥ 0,75, `media` si ≥ 0,5 y `baja` en el resto.

**Visor incrustado ↔ página**: al tocar un daño de la lista, la página manda `iframe.contentWindow.postMessage({type:"rodi-damage-select", id}, origin)`. Al tocar un marcador en el 3D, el visor responde con el mismo mensaje para resaltar la fila.

**Apache**: `LimitRequestBody` sube a 500 MB **solo** en `<Location "/api/damage/analyze">`; el resto sigue en 20 MB. **systemd**: `YOLO_CONFIG_DIR` apunta a `data/.ultralytics` (www-data no tiene HOME). **Instalación**: `setup_vm.sh` instala `.[damage]` (torch CPU + ultralytics) y baja los pesos con `scripts/download_damage_weights.py` (~85 MB, una vez).

**MySQL**: de momento no se guarda nada. Para el informe hay que copiar `damages[]` a una tabla (`id_expediente, num, clase, pieza, confianza, foto`) al generarlo, igual que se hace con las ruedas.

## Estado de la banda (profundidad del dibujo)

Usa la foto `estado` que la app ya sube. La API la analiza sola y **no toca MySQL**: guarda en `data/wheels/processed/<captura>/<pos>/estado.json`. Hay dos análisis y una fusión:

- **Silueta** (siempre que haya foto `estado`): mide las muescas del borde superior de la banda. La escala sale del ancho de sección leído en el flanco (`lectura.json`) y, si no hay lectura, se usan 205 mm. Tarda menos de 1 s.
- **Sombra + TWI** (opcional): una foto más con una **linterna a un lado, a unos 45°**, que se sube desde la propia página. La foto `estado` hace de foto ambiente y su guía hace de contorno de la banda.
- **Fusión**:
  - el profundímetro manda;
  - si no, un TWI a ras significa ilegal;
  - si los dos métodos coinciden, se hace una media ponderada;
  - si no coinciden, se toma el más bajo y se marca `needs_review`.

| Método y ruta | Cuerpo | Respuesta | Uso |
|---|---|---|---|
| `GET /api/estado/?captura=EXP-0003&embed=1` | — | Página HTML con la vista del coche y la ficha de cada rueda | `<iframe>` en el expediente. Ajusta su altura con `postMessage({type:"rodi-estado-height", h})` |
| `GET /api/estado/{captura}` | — | `{captura, ruedas:{FL:{min_mm, unc, status, legal, needs_review, fuente, medida, confirmado, fotos}}}` | Resumen de las 4 ruedas |
| `GET /api/estado/{captura}/{pos}` | — | Ficha: `flanco`, `silueta`, `sombra`, `fusion{min_mm, unc, status, legal, fuente[], needs_review, motivos[], recomendaciones[]}`, `imagenes` | Si falta, la silueta se calcula sola |
| `POST /api/estado/{captura}/{pos}/silueta` | — | Ficha | Reanalizar |
| `POST /api/estado/{captura}/{pos}/sombra` | multipart `linterna` (+ `linterna2`, `ambiente`), `lado=auto\|left\|right` | Ficha | Foto con linterna. 415 si no es imagen |
| `POST /api/estado/{captura}/{pos}/profundimetro` | JSON `{"mm": 2.4, "zona": "zone_a"}` | Ficha | Manda sobre los análisis. También se añade a `data/wheels/labels/profundimetro.csv`, para calibrar |
| `POST /api/estado/{captura}/{pos}/confirmar` | — | Ficha con `confirmado: true` | El técnico valida |

`status` puede valer `ilegal` (< 1,6), `cambiar` (≤ 2,2), `planificar` (≤ 4) o `correcto`. `legal` puede valer `CUMPLE`, `NO_CUMPLE` o `DUDOSO` (1,6 mm cae dentro de ±2σ).

**MySQL**: de momento no se guarda nada. Si hace falta para el informe, el PHP puede copiar `GET /api/estado/{captura}` a una tabla al generarlo, igual que se hace con los daños.
