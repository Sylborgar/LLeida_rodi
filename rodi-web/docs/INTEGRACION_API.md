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
