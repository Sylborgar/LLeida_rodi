Necesito que integres en nuestra web app (UI y servidor) la **API de lectura de neumáticos** que ya existe en el repo `https://github.com/Sylborgar/LLeida_rodi`. Antes de escribir código, mira cómo está hecha nuestra web (lenguaje del backend, framework del frontend, cómo se conecta a MySQL y cómo se sirve con Apache) y adapta todo lo de abajo a ese stack. Si algo no lo puedes deducir del código, pregúntame en vez de inventarlo.

## Contexto

Somos un equipo de la HackEPS con el reto de Rodi Motor Services. En la recepción del taller, un recepcionista hace con el móvil fotos de las 4 ruedas de un coche. Un servicio aparte (la API, en Python/FastAPI) comprueba las fotos y lee del flanco del neumático la marca, el modelo, la medida, el índice de carga, el código de velocidad y el DOT (fecha de fabricación) con Gemini. Por cada campo devuelve una confianza y un nivel (`alta` / `media` / `baja`). Un técnico revisa la ficha, corrige lo dudoso y confirma.

**Reparto:**
- **La API** (repo LLeida_rodi) **no toca MySQL**: recibe fotos, guarda archivos en su disco y devuelve JSON.
- **Nuestra web** hace las pantallas, guarda en MySQL lo que el técnico confirma y nunca llama a Gemini directamente.

Documentación del repo que tienes que leer:
- `docs/integracion_web.md`: arquitectura, diagramas, endpoints, ejemplo de JSON, Apache y systemd.
- `docs/camara_precheck.md` y `docs/prompt_camara_ui.md`: la pantalla de cámara con máscara y captura automática.
- `docs_context/data_sql.md`: nuestras tablas MySQL.

## Arquitectura

```
Móvil (navegador, HTTPS)
   │
Apache :443 ── "/" ──────► nuestra web (frontend + backend) ◄──► MySQL
   │
   └──── "/api/*" (ProxyPass) ──► API FastAPI 127.0.0.1:8000 (repo LLeida_rodi) ◄──► disco data/wheels/
                                          └──► Gemini
```

Mismo dominio: el frontend llama a `/api/...` sin CORS. `captura` en las rutas = **ID del expediente** (solo `[A-Za-z0-9_-]`, máximo 64 caracteres). `posicion` ∈ `FL`, `FR`, `RL`, `RR`.

## Contrato de la API (no lo cambies; si necesitas algo distinto, dímelo)

| Método y ruta | Cuerpo | Respuesta | Tiempo |
|---|---|---|---|
| `GET /api/guias` | — | `{lado_frame, orden: ["rueda","medida","dot","estado"], guias: {rol: {tipo, cx, cy, r?, ancho?, aspecto?}}}` | inmediato |
| `POST /api/precheck/{rol}` | multipart `file` (fotograma reducido a `lado_frame`, JPEG 0.8) | `{estado: "rojo"\|"amarillo"\|"verde", codigo, mensaje, circulo?, ms}` | 10–50 ms |
| `POST /api/capturas/{exp}/ruedas/{pos}/fotos/{rol}` | multipart `file` (foto completa, JPEG 0.92) | `{ok, rol, incidencias: [{codigo, gravedad: "error"\|"aviso", mensaje}], ...}` | 1–3 s |
| `GET /api/capturas/{exp}/ruedas/{pos}/check` | — | `{ok, faltan: [rol], repetir: [rol]}` | inmediato |
| `POST /api/capturas/{exp}/ruedas/{pos}/lectura` | — | `LecturaRueda` (abajo). 404 si faltan las fotos de medida y dot; 502 si Gemini falla | 5–30 s, a veces más |
| `GET /api/capturas/{exp}/ruedas/{pos}/lectura` | — | la última `LecturaRueda` guardada; 404 si no hay | inmediato |
| `PUT /api/capturas/{exp}/ruedas/{pos}/lectura` | JSON `{"valores": {"campo": "valor corregido", ...}}` (solo los campos cambiados; `{}` = aceptar todo) | `LecturaRueda` con `confirmado: true`; 400 si el campo no existe | inmediato |
| `GET /api/confianza/umbrales` | — | `{alta: 0.85, media: 0.6, colores: {alta: "#43a047", media: "#fbc02d", baja: "#e53935"}}` | inmediato |

`LecturaRueda`:
```json
{
  "captura": "EXP-1234", "posicion": "FL",
  "campos": {
    "<marca|modelo|medida|indice_carga|velocidad|dot>": {
      "valor": "205/55R16",
      "confianza": 0.93,
      "nivel": "alta | media | baja",
      "motivos": ["por qué no es verde, frases para el técnico"],
      "extra": {"ancho_mm": 205, "kg": 615, "kmh": 240, "semana": 21, "anio": 2025, "antiguedad_anios": 1.5},
      "lecturas": ["texto crudo lectura 1", "texto crudo lectura 2"],
      "regla": "ok | corregido | invalido | vacio",
      "foto": "medida"
    }
  },
  "confianza_global": 0.74,
  "needs_review": true,
  "umbrales": {"alta": 0.85, "media": 0.6},
  "modelo": "gemini-flash-latest",
  "lecturas": 2,
  "fotos": {"rueda": "...", "medida": "...", "dot": "..."},
  "confirmado": false
}
```
`extra` solo lleva las claves que tocan a cada campo: medida → `ancho_mm, perfil, construccion, llanta_pulgadas`; indice_carga → `kg`; velocidad → `kmh`; dot → `semana, anio, antiguedad_anios`.

## Qué tienes que hacer

### 1. Servidor
- Despliega la API como servicio (systemd) y configura Apache con `ProxyPass /api/ http://127.0.0.1:8000/ timeout=120` y `LimitRequestBody 20971520`. Está todo en `docs/integracion_web.md`, apartado 6. El `timeout=120` es obligatorio: la lectura puede pasar de 60 s.
- `GEMINI_API_KEY` va solo en el `.env` del repo de la API en el servidor. Nunca en el frontend, ni en nuestro repo, ni en MySQL.
- Comprueba que funciona con los `curl` del apartado 7 de `docs/integracion_web.md` antes de tocar la UI.

### 2. Pantalla de cámara
Sigue `docs/prompt_camara_ui.md` (máscara, precheck cada 250 ms, captura automática con 2 verdes seguidos, botón «Capturar igualmente», linterna y progreso de 16 fotos). Por cada rueda hay 4 fotos en el orden de `GET /api/guias`.

**Novedad respecto a ese documento:** cuando una rueda ya tiene `medida` y `dot` con `ok: true`, lanza en segundo plano `POST /api/capturas/{exp}/ruedas/{pos}/lectura` **sin bloquear la cámara**. El recepcionista sigue con la rueda siguiente. Guarda la promesa o el estado por rueda: pendiente, lista o error.

### 3. Pantalla «Ficha de neumáticos» (técnico)
- 4 tarjetas, una por rueda (FL, FR, RL, RR). Cada una tiene una miniatura de la foto `rueda` y un formulario con los 6 campos: marca, modelo, medida, índice de carga, velocidad y DOT.
- Si la lectura aún no está, la tarjeta muestra un spinner «Leyendo neumático…» y hace `GET .../lectura` cada 3 s hasta que deje de dar 404. Si da 502, muestra un botón «Reintentar lectura», que vuelve a hacer el `POST`.
- **Color de cada campo = `nivel` que manda la API.** No lo recalcules con la confianza. Usa los colores de `GET /api/confianza/umbrales`:
  - `alta` (verde): el valor se puede aceptar.
  - `media` (ámbar): enseña `motivos[0]` debajo del campo.
  - `baja` (rojo): el campo se resalta y el foco va ahí primero. Si `valor` es `null`, el campo queda vacío con el texto «No se ha podido leer».
- Junto a cada campo, en gris pequeño, enseña el dato derivado de `extra`:
  - índice de carga: «615 kg»;
  - velocidad: «240 km/h»;
  - DOT: «semana 21/2025 · 1,5 años». Si `antiguedad_anios` > 6, añade una alerta naranja: «Neumático de más de 6 años».
- Al tocar un campo, se abre la foto de la que sale (`foto`: rueda, medida o dot) a pantalla completa con zoom, para que el técnico lo compare.
- Si `needs_review` es `true`, la tarjeta lleva un aviso «Revisar». Aunque sea `false`, **el técnico siempre tiene que pulsar «Confirmar»**: la confianza todavía no está calibrada.
- **«Confirmar rueda»** hace `PUT .../lectura` con solo los campos que el técnico haya cambiado. Si no ha cambiado nada, manda `{"valores": {}}`. La respuesta trae todo en verde, `confirmado: true` y los `extra` recalculados.
- Si se puede, que el layout tenga en cuenta que las 4 ruedas suelen tener la misma medida. Si la medida de una no coincide con las demás, resáltalo.

### 4. Guardar en MySQL
Tablas de `docs_context/data_sql.md`: `Expediente` (ya existe; su ID es la `captura`), `Informacion` e `Informe`.
- Al subir cada foto con `ok: true`, registra en `Informacion` (`id_expediente`, `imagenes`) la ruta de la foto: `data/wheels/info/<exp>/<pos>/<rol>.jpg` en el servidor de la API. Puede ser un JSON del tipo `{"FL": {"rueda": "...", "medida": "...", "dot": "...", "estado": "..."}, ...}` en una sola fila por expediente, o una fila por foto. Elige lo que encaje con el esquema y explícamelo.
- Cuando las 4 ruedas estén confirmadas, guarda en `Informe` (`id_expediente`, `id_informacion`, `jsons`) un JSON `{"FL": <respuesta del PUT>, "FR": ..., "RL": ..., "RR": ...}`.
- Hazlo desde **nuestro backend**, no desde el navegador. El backend puede volver a pedir `GET /api/capturas/{exp}/ruedas/{pos}/lectura` para no fiarse del JSON del cliente.

## Qué NO hacer
- No llamar a Gemini desde la web ni poner la clave en ningún sitio nuestro.
- No recalcular niveles ni colores: usar `nivel`.
- No dar la ficha por buena sin el «Confirmar» del técnico.
- No cambiar las rutas ni los nombres de campo de la API.
- No subir fotos de clientes a git.

## Criterios de aceptación
1. Con `curl` contra `https://<dominio>/api/...` funcionan precheck, subida, lectura, `GET` y `PUT`.
2. En el móvil (HTTPS): se hacen las 16 fotos con la máscara, las lecturas se lanzan solas y no bloquean la cámara.
3. La ficha enseña los 6 campos por rueda con su color. Los ámbar y rojos explican el motivo y se pueden corregir viendo la foto.
4. Al confirmar las 4 ruedas, en MySQL queda una fila en `Informe` con el JSON de las 4 y las rutas de las fotos en `Informacion`.
5. Si Gemini falla (502), la ficha deja reintentar y no se pierde nada de lo ya hecho.

Cuando acabes, explícame qué archivos has creado o cambiado, cómo has guardado las fotos en `Informacion` y cómo lo pruebo de principio a fin.
