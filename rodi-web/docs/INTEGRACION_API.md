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
