# Cámara con máscara y captura automática

La máscara se pone **roja → amarilla → verde** mientras se enfoca la rueda. Cuando está verde, la foto se hace sola.

```
cada ~250 ms:   fotograma 960 px ──► POST /api/precheck/{rol}        (~10-50 ms, sin Gemini)
                                     ◄── {estado, mensaje, circulo}  → pintar la máscara

2 verdes seguidos:  foto a resolución completa ──► POST /api/capturas/{c}/ruedas/{pos}/fotos/{rol}
                                                   ◄── {ok, incidencias}   (~1-2 s, Gemini)
                    ok  → ✓ verde fijo, pasar a la foto siguiente
                    !ok → enseñar incidencias[0].mensaje y volver al bucle
```

Roles, en este orden para cada rueda (posiciones `FL`, `FR`, `RL`, `RR`):

| rol | foto | máscara |
|---|---|---|
| `rueda` | rueda entera, de frente | círculo |
| `medida` | primer plano de las letras de la medida (205/55R16 94V) | rectángulo apaisado |
| `dot` | primer plano del código DOT | rectángulo apaisado |
| `estado` | banda de rodadura (surcos del dibujo), para el desgaste | rectángulo alto |

En `estado` no interviene Gemini: el precheck y la subida solo comprueban la calidad y que se vean los surcos.

## Endpoints

### `GET /api/guias`
Forma de la máscara para cada rol. Se pide al abrir la cámara: no copiéis los números en el JS.
```json
{ "lado_frame": 960,
  "orden": ["rueda", "medida", "dot", "estado"],
  "guias": {
    "rueda":  {"tipo": "circulo", "cx": 0.5, "cy": 0.5, "r": 0.42},
    "medida": {"tipo": "rect", "cx": 0.5, "cy": 0.5, "ancho": 0.9, "aspecto": 2.5},
    "dot":    {"tipo": "rect", "cx": 0.5, "cy": 0.5, "ancho": 0.9, "aspecto": 2.5},
    "estado": {"tipo": "rect", "cx": 0.5, "cy": 0.5, "ancho": 0.9, "aspecto": 0.8} } }
```
Cómo pasar a píxeles del fotograma (W × H):
- **círculo:** centro `(cx·W, cy·H)`, radio `r · min(W, H)`.
- **rect:** centro `(cx·W, cy·H)`, ancho `ancho·W`, alto `ancho·W / aspecto`.

### `POST /api/precheck/{rol}`  (multipart, campo `file`)
Se envía el fotograma completo (no el recorte) reducido a `lado_frame` en el lado largo, en JPEG 0.8.
```json
{ "estado": "rojo | amarillo | verde",
  "codigo": "sin_rueda | lejos | cerca | descentrada | sin_texto | sin_dibujo | oscura | sobreexpuesta | desenfocada | reflejo | ok",
  "mensaje": "Acércate: la rueda debe llenar el círculo.",
  "circulo": [0.5, 0.5, 0.42],
  "metricas": {}, "ms": 33.7 }
```
- **rojo:** no se ve lo que toca (no hay rueda en el círculo o no hay texto en el rectángulo).
- **amarillo:** se ve, pero la foto no tiene calidad suficiente (movida, oscura, reflejo).
- **verde:** la foto vale.
- `mensaje` va tal cual debajo de la máscara.
- `circulo` solo aparece en `rueda`: es la rueda detectada, en el mismo formato que la guía. Opcionalmente se puede dibujar fino para que el recepcionista vea qué se ha detectado.

### `POST /api/capturas/{captura}/ruedas/{posicion}/fotos/{rol}`  (multipart, `file`)
Recibe la foto final a resolución completa. Devuelve `{ok, incidencias:[{mensaje,...}], ...}`. `captura` es el id de la sesión, por ejemplo `8958NBR_20261128`.

## Ejemplo mínimo (JS)

```html
<div class="visor">
  <video id="video" playsinline muted autoplay></video>
  <canvas id="mascara"></canvas>
  <p id="mensaje"></p>
</div>
<style>
  .visor { position: relative; width: 100%; aspect-ratio: 3/4; overflow: hidden; background: #000; }
  /* MISMO object-fit en vídeo y canvas: así la máscara se recorta igual que el vídeo */
  .visor video, .visor canvas { position: absolute; inset: 0; width: 100%; height: 100%; object-fit: cover; }
</style>
```

```js
const API = "/api";
const COLOR = { rojo: "#e53935", amarillo: "#fbc02d", verde: "#43a047" };
const video = document.getElementById("video");
const mascara = document.getElementById("mascara");
const msg = document.getElementById("mensaje");

async function abrirCamara() {
  const stream = await navigator.mediaDevices.getUserMedia({
    video: { facingMode: "environment", width: { ideal: 1920 }, height: { ideal: 1440 } }, audio: false,
  });
  video.srcObject = stream;
  await video.play();
  // canvas con el tamaño REAL del fotograma: las coordenadas de la guía son las del fotograma
  mascara.width = video.videoWidth;
  mascara.height = video.videoHeight;
  return stream;
}

function dibujarMascara(guia, color) {
  const W = mascara.width, H = mascara.height, ctx = mascara.getContext("2d");
  ctx.clearRect(0, 0, W, H);
  const forma = new Path2D(), cx = guia.cx * W, cy = guia.cy * H;
  if (guia.tipo === "circulo") {
    forma.arc(cx, cy, guia.r * Math.min(W, H), 0, 2 * Math.PI);
  } else {
    const w = guia.ancho * W, h = w / guia.aspecto;
    forma.roundRect(cx - w / 2, cy - h / 2, w, h, 24);
  }
  const fuera = new Path2D();
  fuera.rect(0, 0, W, H);
  fuera.addPath(forma);
  ctx.fillStyle = "rgba(0,0,0,0.55)";
  ctx.fill(fuera, "evenodd");                       // oscurece todo menos la guía
  ctx.lineWidth = 10; ctx.strokeStyle = color;
  ctx.stroke(forma);                                // borde de color
}

function fotograma(ladoMax, calidad = 0.8) {
  const s = Math.min(1, ladoMax / Math.max(video.videoWidth, video.videoHeight));
  const c = document.createElement("canvas");
  c.width = Math.round(video.videoWidth * s);
  c.height = Math.round(video.videoHeight * s);
  c.getContext("2d").drawImage(video, 0, 0, c.width, c.height);
  return new Promise((ok) => c.toBlob(ok, "image/jpeg", calidad));
}

async function enviar(url, blob) {
  const fd = new FormData();
  fd.append("file", blob, "foto.jpg");
  const r = await fetch(url, { method: "POST", body: fd });
  if (!r.ok) throw new Error(await r.text());
  return r.json();
}

/** Bucle de una foto: termina cuando Gemini da ok. Devuelve la respuesta del check. */
async function capturarRol(captura, posicion, rol, conf) {
  const guia = conf.guias[rol];
  let verdes = 0;
  while (true) {
    const p = await enviar(`${API}/precheck/${rol}`, await fotograma(conf.lado_frame));
    dibujarMascara(guia, COLOR[p.estado]);
    msg.textContent = p.mensaje;
    verdes = p.estado === "verde" ? verdes + 1 : 0;

    if (verdes >= 2) {                               // estable: foto buena a resolución completa
      msg.textContent = "Comprobando…";
      const foto = await fotograma(4000, 0.92);
      const res = await enviar(`${API}/capturas/${captura}/ruedas/${posicion}/fotos/${rol}`, foto);
      if (res.ok) {
        dibujarMascara(guia, COLOR.verde);
        msg.textContent = "✓ Foto correcta";
        return res;
      }
      dibujarMascara(guia, COLOR.rojo);
      msg.textContent = res.incidencias.find((i) => i.gravedad === "error")?.mensaje ?? "Repite la foto";
      verdes = 0;
      await new Promise((r) => setTimeout(r, 1500)); // deja leer el mensaje
    }
    await new Promise((r) => setTimeout(r, 250));
  }
}

// Uso:
// const conf = await (await fetch(`${API}/guias`)).json();
// await abrirCamara();
// for (const rol of conf.orden) await capturarRol("8958NBR_20261128", "FL", rol, conf);
```

Notas:
- **HTTPS obligatorio:** sin HTTPS, `getUserMedia` no funciona en el móvil.
- **Botón "capturar igualmente":** que llame directamente a `fotos/{rol}` con `fotograma(4000, 0.92)`, por si el precheck se equivoca durante la demo.
- **Linterna (solo Chrome Android):** `stream.getVideoTracks()[0].applyConstraints({ advanced: [{ torch: true }] })`. Ayuda mucho a leer el relieve: conviene tenerla encendida en `medida` y `dot`.
- **Texto en horizontal:** el rectángulo de `medida` y `dot` es apaisado. El recepcionista tiene que girar el móvil para que el texto quede en horizontal dentro del rectángulo.
- **Un fotograma cada vez:** no se envía el siguiente hasta tener la respuesta del anterior. El bucle de arriba ya lo hace así con `await`.

## Apache (servidor HTTPS)

La API (FastAPI) corre en el mismo servidor y Apache le reenvía `/api`:

```apache
# a2enmod proxy proxy_http headers
<VirtualHost *:443>
    # ... SSL y la web de la app como siempre ...
    ProxyPreserveHost On
    ProxyPass        /api/ http://127.0.0.1:8000/
    ProxyPassReverse /api/ http://127.0.0.1:8000/
    LimitRequestBody 20971520        # fotos de hasta 20 MB
</VirtualHost>
```

```bash
uvicorn api.main:app --app-dir src --host 127.0.0.1 --port 8000 --root-path /api --workers 2
```

Si la web y la API están en el mismo dominio, no hace falta CORS. Si no, arrancad con `CORS_ORIGINS=https://dominio-de-la-web`.

## Ajustar umbrales

Están en `src/read_flanc/precheck.py` (`UmbralesPrecheck`). Para comprobarlos con fotos nuevas:
```bash
python scripts/calibrar_precheck.py
```
