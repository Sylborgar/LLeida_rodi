Necesito que implementes la pantalla de cámara de nuestra web app para hacer las fotos de las ruedas de un coche en la recepción de un taller. La usa un recepcionista con el móvil. La app es una web (no nativa), servida por Apache con HTTPS. El backend de análisis de fotos es una API FastAPI que ya existe, en el mismo dominio bajo `/api`.

## Qué tiene que hacer la cámara

Para cada una de las 4 ruedas (posiciones `FL`, `FR`, `RL`, `RR`) hay que hacer 4 fotos, en este orden:

| rol | qué se fotografía | máscara | consejo al recepcionista |
|---|---|---|---|
| `rueda` | la rueda entera, de frente | círculo | "Encuadra la rueda entera dentro del círculo" |
| `medida` | primer plano de las letras del flanco con la medida (p. ej. `205/55R16 94V`) | rectángulo apaisado | "Gira el móvil para que el texto quede horizontal dentro del rectángulo" |
| `dot` | primer plano del código DOT (p. ej. `DOT 1A50F WX1R 2125`) | rectángulo apaisado | "Busca el óvalo que empieza por DOT" |
| `estado` | la banda de rodadura (los surcos del dibujo), para ver el desgaste | rectángulo alto | "Encuadra los surcos de la banda de rodadura" |

No te inventes el orden ni las máscaras: léelos de `GET /api/guias` (ver abajo).

## Comportamiento de la pantalla

1. **Vídeo:** abre la cámara trasera con `navigator.mediaDevices.getUserMedia({ video: { facingMode: "environment", width: { ideal: 1920 }, height: { ideal: 1440 } }, audio: false })` y muestra el vídeo a pantalla completa.
2. **Máscara:** encima del vídeo, dibuja en un `<canvas>` la guía de la foto actual. Todo lo de fuera de la guía va oscurecido (negro al 55 %) y la guía lleva un borde grueso de color:
   - 🔴 rojo `#e53935`: no se ve lo que toca.
   - 🟡 amarillo `#fbc02d`: se ve, pero la calidad no llega (movida, oscura, reflejo).
   - 🟢 verde `#43a047`: la foto vale.
3. **Mensaje:** debajo de la máscara, en grande, el `mensaje` que devuelve la API (por ejemplo "Acércate: la rueda debe llenar el círculo.").
4. **Bucle de precheck:** cada ~250 ms, coge un fotograma del vídeo, redúcelo a `lado_frame` px en el lado largo, codifícalo en JPEG con calidad 0.8 y envíalo a `POST /api/precheck/{rol}`. Pinta la máscara con el `estado` de la respuesta. **No envíes un fotograma nuevo hasta recibir la respuesta del anterior.**
5. **Captura automática:** con **2 respuestas `verde` seguidas**, haz la foto a resolución completa (el fotograma del vídeo a tamaño real, JPEG 0.92) y súbela a `POST /api/capturas/{captura}/ruedas/{posicion}/fotos/{rol}`. Mientras esperas, enseña "Comprobando…" con un spinner. Esta llamada tarda 1-2 s.
   - `ok: true`: borde verde fijo con ✓, vibración corta (`navigator.vibrate(100)`), una miniatura de la foto y, tras ~1 s, se pasa a la foto siguiente.
   - `ok: false`: borde rojo, enseña el `mensaje` de la primera incidencia con `gravedad: "error"` durante ~1,5 s y vuelve al bucle de precheck.
6. **Botón "Capturar igualmente":** siempre visible y discreto. Hace la foto y la sube aunque la máscara no esté verde. Es por si el detector se equivoca.
7. **Linterna:** botón de linterna. Solo funciona en Chrome para Android: `track.applyConstraints({ advanced: [{ torch: true }] })`. Si `track.getCapabilities().torch` no existe, ocúltalo. En `medida`, `dot` y `estado`, enciéndela automáticamente si el `codigo` es `oscura`.
8. **Progreso:** arriba, la rueda (`FL`…) y el rol actual, con 16 puntos (4 ruedas × 4 fotos) que se van marcando. Se debe poder repetir una foto ya hecha tocando su miniatura.
9. **Al cerrar o salir:** para la cámara con `stream.getTracks().forEach(t => t.stop())`.

## Detalle crítico: que la máscara coincida con lo que se analiza

Las coordenadas de la guía son **fracciones del fotograma del vídeo** (`video.videoWidth × video.videoHeight`), no de la pantalla. Para que coincidan:

- Da al `<canvas>` el tamaño real del fotograma: `canvas.width = video.videoWidth; canvas.height = video.videoHeight`.
- Pon el `<video>` y el `<canvas>` uno encima del otro con el mismo CSS: `position:absolute; inset:0; width:100%; height:100%; object-fit:cover`. Así el canvas se recorta igual que el vídeo.
- Envía a la API **el fotograma entero**, no el recorte de la guía: la API ya sabe dónde está la guía.
- Si cambia la orientación del móvil, vuelve a leer `videoWidth`/`videoHeight` y ajusta el tamaño del canvas.

Cómo pasar la guía a píxeles del fotograma (W × H):
- `circulo`: centro `(cx·W, cy·H)`, radio `r · min(W, H)`.
- `rect`: centro `(cx·W, cy·H)`, ancho `ancho·W`, alto `ancho·W / aspecto`, con las esquinas redondeadas.

Para oscurecer fuera de la guía, usa `Path2D` con todo el rectángulo del canvas más la guía y `ctx.fill(path, "evenodd")`. El borde de color va en otro `Path2D` solo con la guía y `ctx.stroke(guia)`.

## API (ya existe, no hay que hacerla)

Todas las llamadas son al mismo dominio, prefijo `/api`. Las imágenes van en `multipart/form-data` en el campo `file`.

### `GET /api/guias`
Se llama una vez al abrir la cámara.
```json
{
  "lado_frame": 960,
  "orden": ["rueda", "medida", "dot", "estado"],
  "guias": {
    "rueda":  {"tipo": "circulo", "cx": 0.5, "cy": 0.5, "r": 0.42},
    "medida": {"tipo": "rect", "cx": 0.5, "cy": 0.5, "ancho": 0.9, "aspecto": 2.5},
    "dot":    {"tipo": "rect", "cx": 0.5, "cy": 0.5, "ancho": 0.9, "aspecto": 2.5},
    "estado": {"tipo": "rect", "cx": 0.5, "cy": 0.5, "ancho": 0.9, "aspecto": 0.8}
  }
}
```

### `POST /api/precheck/{rol}`
Recibe un fotograma reducido. Responde en ~10-50 ms y no guarda nada.
```json
{
  "rol": "rueda",
  "estado": "rojo",
  "codigo": "lejos",
  "mensaje": "Acércate: la rueda debe llenar el círculo.",
  "circulo": [0.5, 0.48, 0.31],
  "metricas": {},
  "ms": 33.7
}
```
- `estado`: `rojo` | `amarillo` | `verde`.
- `codigo`: `sin_rueda`, `lejos`, `cerca`, `descentrada`, `sin_texto`, `sin_dibujo`, `oscura`, `sobreexpuesta`, `desenfocada`, `reflejo` u `ok`.
- `circulo`: solo en `rueda`. Es la rueda detectada, en el formato de la guía. Dibújalo con una línea fina blanca semitransparente para que el recepcionista vea qué ha detectado.

### `POST /api/capturas/{captura}/ruedas/{posicion}/fotos/{rol}`
Recibe la foto final. Responde en ~1-2 s y la guarda en el servidor.
```json
{
  "ok": false,
  "incidencias": [
    {"codigo": "falta_dot", "gravedad": "error", "mensaje": "No se ve el código DOT. Busca la ventanita ovalada que empieza por DOT."}
  ]
}
```
- `captura`: id de la sesión de recepción, por ejemplo `<matrícula>_<AAAAMMDD>` (`8958NBR_20261128`). Solo letras, números, `_` y `-`, máximo 64 caracteres.
- `posicion`: `FL` | `FR` | `RL` | `RR`.
- Errores: `400` si `captura` o `posicion` no son válidas, `415` si el archivo no es una imagen.

## Requisitos técnicos

- JavaScript sin frameworks pesados, salvo que ya usemos uno (adáptate al que haya en el proyecto).
- Para sacar los fotogramas, usa un canvas auxiliar y `canvas.toBlob(cb, "image/jpeg", calidad)`.
- Funciones separadas: `abrirCamara()`, `dibujarMascara(guia, color)`, `fotograma(ladoMax, calidad)`, `enviar(url, blob)`, `capturarRol(captura, posicion, rol, conf)` y el flujo principal que recorre ruedas × roles.
- Si falla la red o la API devuelve un error, enséñalo y reintenta el precheck sin romper el bucle. Que nunca se envíen dos peticiones de precheck a la vez.
- Si se deniega el permiso de cámara, mensaje claro y botón para reintentar. Recuerda que sin HTTPS no funciona.
- Pensado para móvil en vertical, con botones grandes (≥ 48 px) y textos legibles al sol (contraste alto).
- Guardad en nuestra base de datos MySQL lo que necesitéis de cada foto (captura, posición, rol, `ok`, fecha). Los archivos de imagen ya los guarda la API.

## Para terminar, entrégame

1. El HTML, el CSS y el JS de la pantalla de cámara.
2. Instrucciones breves para integrarla en la app.
3. Una lista de pruebas manuales en el móvil: rueda lejos/cerca/descentrada, foto movida, poca luz, texto fuera del rectángulo, permiso de cámara denegado, red caída.
