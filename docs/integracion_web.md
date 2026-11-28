# Integración con la web: cámara → API → ficha de la rueda → MySQL

Para quien monta la web (frontend y backend con MySQL). La API de lectura de neumáticos es un servicio aparte (FastAPI) que **no toca MySQL**: recibe fotos y devuelve JSON. La web decide qué guarda y dónde.

## 1. Arquitectura

```mermaid
flowchart LR
    subgraph Movil["📱 Móvil del recepcionista (navegador)"]
        CAM["Pantalla cámara<br/>máscara roja/ámbar/verde"]
        FICHA["Pantalla ficha<br/>campos con colores"]
    end

    subgraph Servidor["🖥️ Servidor (HTTPS)"]
        APACHE["Apache :443"]
        WEB["Web app<br/>(frontend + backend)"]
        DB[("MySQL<br/>Expediente · Informacion · Informe")]
        API["API lectura neumáticos<br/>FastAPI / uvicorn :8000"]
        DISK[("data/wheels/<br/>info/ (fotos)<br/>processed/ (lectura.json)")]
    end

    GEM["☁️ Gemini<br/>Flash-Lite: check<br/>Flash: extracción"]

    CAM -- "/ y /app" --> APACHE
    FICHA --> APACHE
    APACHE -- "/" --> WEB
    APACHE -- "/api/*  (ProxyPass)" --> API
    WEB <--> DB
    API <--> DISK
    API -- "HTTPS + GEMINI_API_KEY" --> GEM
```

- **Mismo dominio:** la web sirve en `/` y la API en `/api/`, así que no hace falta CORS.
- **`captura` = id del expediente** (p. ej. `EXP-1234` o `8958NBR_20261128`); solo se admiten letras, números, `_` y `-`.
- **`posicion`:** `FL`, `FR`, `RL`, `RR` (delantera/trasera, izquierda/derecha).

## 2. Flujo de una rueda

```mermaid
sequenceDiagram
    autonumber
    actor R as Recepcionista (móvil)
    participant W as Web (JS)
    participant A as API /api
    participant G as Gemini
    participant B as Backend web + MySQL

    W->>A: GET /guias
    A-->>W: orden de fotos + máscaras + lado_frame

    loop Para cada foto (rueda, medida, dot, estado)
        loop cada ~250 ms hasta 2 verdes seguidos
            W->>A: POST /precheck/{rol} (fotograma 960 px)
            A-->>W: {estado: rojo|amarillo|verde, mensaje}
        end
        W->>A: POST /capturas/{exp}/ruedas/{pos}/fotos/{rol} (foto completa)
        A->>G: check rápido (Flash-Lite)
        A-->>W: {ok, incidencias[]} (si ok=false, repetir)
    end

    W->>A: POST /capturas/{exp}/ruedas/{pos}/lectura
    A->>G: 2 lecturas en paralelo (Flash, si está saturado Flash-Lite)
    A-->>W: LecturaRueda: por campo valor + confianza + nivel
    W->>R: ficha con colores (verde/ámbar/rojo)
    R->>W: corrige lo ámbar/rojo y confirma
    W->>A: PUT /capturas/{exp}/ruedas/{pos}/lectura {valores}
    A-->>W: LecturaRueda confirmada (confirmado=true)
    W->>B: guardar JSON en Informe (y rutas de fotos en Informacion)
```

Las 4 ruedas son independientes. La lectura (paso `POST .../lectura`) se puede lanzar para cada rueda **en cuanto tiene sus fotos**, mientras se fotografía la siguiente: así, al acabar, las fichas ya están.

## 3. Endpoints

| Método y ruta | Cuándo | Respuesta | Tiempo |
|---|---|---|---|
| `GET /api/guias` | Al abrir la cámara | Orden de las fotos, máscaras, `lado_frame` | instantáneo |
| `POST /api/precheck/{rol}` (multipart `file`) | Cada ~250 ms | `{estado, codigo, mensaje, circulo?, ms}` | 10–50 ms |
| `POST /api/capturas/{exp}/ruedas/{pos}/fotos/{rol}` (multipart `file`) | Con 2 verdes seguidos | `{ok, incidencias[{gravedad, mensaje}], ...}` | 1–3 s |
| `GET /api/capturas/{exp}/ruedas/{pos}/check` | Opcional: qué falta | `{ok, faltan[], repetir[]}` | instantáneo |
| `POST /api/capturas/{exp}/ruedas/{pos}/lectura` | Con las fotos `medida` + `dot` (+ `rueda`) hechas | `LecturaRueda` | 5–30 s (más si Gemini va saturado) |
| `GET /api/capturas/{exp}/ruedas/{pos}/lectura` | Volver a abrir la ficha | `LecturaRueda` guardada (404 si no hay) | instantáneo |
| `PUT /api/capturas/{exp}/ruedas/{pos}/lectura` | El técnico confirma | `LecturaRueda` con `confirmado: true` | instantáneo |
| `GET /api/confianza/umbrales` | Una vez | `{alta, media, colores}` | instantáneo |

Documentación interactiva (probar desde el navegador): `https://<dominio>/api/docs`.

`rol`: `rueda` (rueda entera), `medida` (primer plano de la medida), `dot` (primer plano del DOT), `estado` (banda de rodadura: solo se guarda y se pasa el check de calidad; no interviene en la lectura del flanco).

## 4. La ficha: qué devuelve `/lectura` y cómo pintarla

```json
{
  "captura": "EXP-1234", "posicion": "FL",
  "campos": {
    "marca":        {"valor": "Nexen",     "confianza": 0.99, "nivel": "alta",  "motivos": [], "extra": {}},
    "modelo":       {"valor": "N blue S",  "confianza": 0.97, "nivel": "alta",  "motivos": [], "extra": {}},
    "medida":       {"valor": "205/55R16", "confianza": 1.0,  "nivel": "alta",  "motivos": [],
                     "extra": {"ancho_mm": 205, "perfil": 55, "construccion": "R", "llanta_pulgadas": 16.0}},
    "indice_carga": {"valor": "91", "confianza": 1.0, "nivel": "alta", "extra": {"kg": 615}},
    "velocidad":    {"valor": "V",  "confianza": 1.0, "nivel": "alta", "extra": {"kmh": 240}},
    "dot":          {"valor": "DOT 1A50F WX1R 2125", "confianza": 0.74, "nivel": "media",
                     "motivos": ["las lecturas no coinciden: DOT 1A5OF WX1R 2125 | DOT 1A5DF WX1R 2125"],
                     "extra": {"semana": 21, "anio": 2025, "antiguedad_anios": 1.5}}
  },
  "confianza_global": 0.74,
  "needs_review": true,
  "umbrales": {"alta": 0.85, "media": 0.6},
  "modelo": "gemini-flash-latest",
  "confirmado": false
}
```

Cada campo también lleva `lecturas` (lo que leyó Gemini en cada intento), `regla` y `foto`.

**Colores:** usad el `nivel` que viene en cada campo (no recalculéis con la confianza):

| `nivel` | Color | Qué hace el técnico |
|---|---|---|
| `alta` | 🟢 `#43a047` | Nada (puede aceptarlo tal cual) |
| `media` | 🟡 `#fbc02d` | Echa un vistazo; enseñadle `motivos[0]` |
| `baja` | 🔴 `#e53935` | Lo confirma o lo escribe a mano |

```js
const API = "/api";

async function leerRueda(exp, pos) {
  const r = await fetch(`${API}/capturas/${exp}/ruedas/${pos}/lectura`, { method: "POST" });
  if (!r.ok) throw new Error((await r.json()).detail);       // 404 faltan fotos · 502 Gemini caído
  return r.json();
}

function pintarFicha(lectura, umbrales) {                     // umbrales = GET /api/confianza/umbrales
  for (const [campo, c] of Object.entries(lectura.campos)) {
    const input = document.querySelector(`[name="${campo}"]`);
    input.value = c.valor ?? "";
    input.style.borderColor = umbrales.colores[c.nivel];
    input.title = c.motivos.join("\n");                       // por qué no es verde
  }
}

async function confirmar(exp, pos, lecturaOriginal) {
  const valores = {};                                         // solo lo que el técnico ha cambiado
  for (const [campo, c] of Object.entries(lecturaOriginal.campos)) {
    const v = document.querySelector(`[name="${campo}"]`).value || null;
    if (v !== c.valor) valores[campo] = v;
  }
  const r = await fetch(`${API}/capturas/${exp}/ruedas/${pos}/lectura`, {
    method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ valores }),
  });
  return r.json();                                            // -> guardar en MySQL (Informe.jsons)
}
```

`needs_review: false` significa que todos los campos clave (medida, índice, velocidad, DOT) están en verde. Aun así, **pedid siempre la confirmación del técnico**: la confianza todavía no está calibrada con suficientes fotos (ver `notebooks/02_extraccion.ipynb`) y se ha visto algún error del año del DOT en verde.

## 5. Qué se guarda en MySQL (tablas de `docs_context/data_sql.md`)

La API guarda en disco; la web copia lo que necesita a MySQL **después de la confirmación**:

| Tabla | Qué guardar | De dónde |
|---|---|---|
| `Expediente` | Ya existe; su `ID` es la `captura` | — |
| `Informacion` | `id_expediente` + `imagenes`: rutas de las fotos por rueda y rol (`data/wheels/info/<exp>/<pos>/<rol>.jpg`) o JSON con ellas | `LecturaRueda.fotos` o la convención de rutas |
| `Informe` | `id_expediente`, `id_informacion`, `jsons`: el JSON de `PUT .../lectura` de las 4 ruedas, p.ej. `{"FL": {...}, "FR": {...}, "RL": {...}, "RR": {...}}` | Respuesta del `PUT` |

Si preferís no depender del disco de la API, guardad también la respuesta del `PUT` completa: lleva todo (valores, confianza, motivos y quién lo corrigió).

## 6. Despliegue en el servidor

```bash
git clone https://github.com/Sylborgar/LLeida_rodi.git /opt/lleida_rodi
cd /opt/lleida_rodi
python3 -m venv .venv && . .venv/bin/activate
pip install -e .
cp .env.example .env && nano .env            # GEMINI_API_KEY=...
uvicorn api.main:app --app-dir src --host 127.0.0.1 --port 8000 --root-path /api --workers 2
```

Como servicio (`/etc/systemd/system/rodi-api.service`):

```ini
[Unit]
Description=Rodi API lectura neumaticos
After=network.target

[Service]
WorkingDirectory=/opt/lleida_rodi
EnvironmentFile=/opt/lleida_rodi/.env
ExecStart=/opt/lleida_rodi/.venv/bin/uvicorn api.main:app --app-dir src --host 127.0.0.1 --port 8000 --root-path /api --workers 2
Restart=always
User=www-data

[Install]
WantedBy=multi-user.target
```

```bash
sudo chown -R www-data /opt/lleida_rodi/data
sudo systemctl enable --now rodi-api
```

Apache (`a2enmod proxy proxy_http headers`):

```apache
<VirtualHost *:443>
    # ... SSL y la web como siempre ...
    ProxyPreserveHost On
    ProxyPass        /api/ http://127.0.0.1:8000/ timeout=120
    ProxyPassReverse /api/ http://127.0.0.1:8000/
    LimitRequestBody 20971520        # fotos de hasta 20 MB
</VirtualHost>
```

`timeout=120` es importante: la lectura con Gemini puede pasar de los 60 s por defecto si el modelo va saturado.

**La cámara del navegador solo funciona con HTTPS** (o en `localhost`).

## 7. Probar sin la web

```bash
# precheck de un fotograma
curl -F file=@foto.jpg https://<dominio>/api/precheck/rueda
# subir las fotos de una rueda
for rol in rueda medida dot; do curl -F file=@$rol.jpg https://<dominio>/api/capturas/TEST1/ruedas/FL/fotos/$rol; done
# leer
curl -X POST https://<dominio>/api/capturas/TEST1/ruedas/FL/lectura
# confirmar corrigiendo el DOT
curl -X PUT -H "Content-Type: application/json" -d '{"valores":{"dot":"DOT 1UA 8KD0FF 1624"}}' \
     https://<dominio>/api/capturas/TEST1/ruedas/FL/lectura
```

## 8. Seguridad mínima (para la demo vale; para producción, no)

- La API no tiene autenticación: cualquiera que llegue a `/api` puede subir fotos. Mínimo: proteger `/api` con la misma sesión de la web (p. ej. `Require` en Apache, o un token en una cabecera que valide la API).
- `GEMINI_API_KEY` solo en `.env` del servidor (no se sube a git; `.gitignore` ya lo excluye).
- Las fotos son de clientes: `data/` no se sube a git.
