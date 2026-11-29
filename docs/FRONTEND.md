# Frontend · Tecnologías

Web móvil de recepción, **sin frameworks**: PHP renderiza HTML, JavaScript vanilla para la interacción y una hoja de estilos propia con la identidad corporativa. Pensada para usarse con una mano, en Safari de iPhone, sobre HTTPS.

---

## Identidad corporativa

| Elemento | Valor |
|---|---|
| Fuente | **Fira Sans Condensed** (Google Fonts, pesos 400/600/700) |
| Colores | Gris `#404140` · Amarillo `#F6D000` · Blanco |
| Iconos | **Font Awesome 6.5.2** (CDN) — nunca emojis |
| Estilo | Plano, sin brillos ni sombras llamativas; botones grandes y alto contraste |

La hoja base es `rodi-web/app/assets/css/estilo.css` (+ `camara.css` para la cámara). Todos los enlaces a CSS/JS llevan **cache-busting** (`?v=N`) para forzar la recarga en el móvil, y las páginas PHP se sirven con `Cache-Control: no-store`.

---

## Páginas (`rodi-web/app/`)

| Página | Qué hace |
|---|---|
| `login.php` | Login con bcrypt + CSRF; crea la cookie `rodi_api` que abre el gate de Apache hacia `/api` |
| `panel.php` | Lista de expedientes con estado y fecha |
| `nuevo_expediente.php` | Alta de cliente + vehículo → crea el expediente `EXP-XXXX` |
| `expediente.php` | Ficha del expediente: fotos de las ruedas, análisis con semáforo, coche entero (vídeo 360 + visor 3D), tarjeta **estado de la banda** (iframe de la API) y los tres botones del informe |
| `camara_ruedas.php` + `camara_ruedas.js` | Cámara guiada (ver abajo) |
| `ficha_rueda.php` + `ficha_rueda.js` | Lectura del flanco campo a campo con semáforo y lápiz de corrección |
| `usuarios.php` / `nuevo_usuario.php` | Gestión de técnicos (roles `admin`/`tecnico`) |
| `informe_accion.php` | Generar / Visualizar / Descargar el informe PDF |

## Cámara guiada (`camara_ruedas.js`)

- `getUserMedia` con cámara trasera y `torch` si el dispositivo lo permite.
- Dibuja sobre el vídeo la **máscara del rol** que pide la API (`GET /guias`): recorte del flanco, franja de la medida, DOT y, para el rol `estado`, **trapecio de la banda + franja del TWI + zonas A/CENTRO/B**.
- Manda fotogramas reducidos a `POST /precheck/{rol}` (~10-50 ms, OpenCV sin Gemini) y pinta el semáforo **rojo / amarillo / verde** con un mensaje corto («acércate», «fondo claro detrás», «centrada»). Con dos verdes seguidos, hace la foto y la sube a `POST .../fotos/{rol}`.
- Botones: flash, cambiar cámara, repetir foto.

## Ficha de la rueda (`ficha_rueda.js`)

- Cada campo (medida, marca, modelo, índice de carga, velocidad, DOT) llega de la API con `valor`, `confianza` y `nivel` → **chip verde/ámbar/rojo**.
- **Lápiz** en cada fila para corregir a mano: al guardar, llama a `guardar_correccion.php` (JSON + `X-CSRF`), que escribe en MySQL `lectura_manual` y recalcula el % de validación de `ruedas_validacion`.
- Corregir **nunca es obligatorio**: los campos pueden dejarse vacíos; solo lo corregido o válido suma verde. Los valores manuales tienen prioridad sobre la IA en la web y en el informe.

## Tarjeta «Estado de la banda»

`expediente.php` incrusta la página que sirve la propia API: `/api/estado/?captura=EXP-XXXX&pos=FL&embed=1` (`estado.js` + `estado.css`, servidos por FastAPI). Muestra:

- Profundidad mínima estimada ± incertidumbre y su fuente (silueta / sombra / profundímetro).
- Conclusión con semáforo: **ILEGAL · CAMBIAR · PLANIFICAR · CORRECTO** y recomendación.
- **Mapa de calor** del desgaste (en mm si hay ranuras medidas; mapa relativo del relieve si no), **recorte ampliado** de la silueta y **gráfica de muescas** con las líneas legales (1,6 mm mínimo / 3,0 recomendado).
- Mapa IA (Depth Anything) opcional y análisis de sombra con linterna.
- Se redimensiona sola vía `postMessage` (`rodi-estado-height`).

## Informe (los tres botones)

- **Generar informe** → `informe_accion.php?accion=generar`: crea el PDF corporativo y vuelve con un banner verde; habilita los otros dos botones.
- **Visualizar** → abre el PDF **dentro del navegador** (`Content-Disposition: inline`).
- **Descargar** → fuerza la descarga (`attachment`) con nombre `Rodi_Informe_EXP-XXXX_fecha.pdf`.

El contenido del informe y su stack (tFPDF + Fira incrustada) están en [`BACKEND.md`](BACKEND.md#generación-del-informe-pdf).

## Documento técnico del desgaste

El método completo (visión clásica por silueta, sombra/TWI y mapa IA) con gráficas y métricas está disponible también desde la propia web (enlace «Cómo medimos el desgaste» en el expediente) y en el repo: [`desgaste/informe_desgaste_banda.pdf`](desgaste/informe_desgaste_banda.pdf).

---

## Accesibilidad móvil (resumen)

- `viewport` bloqueado a escala 1, botones ≥44 px, `font-size` grande en campos.
- Formularios con `inputmode` adecuado (numérico para índices/DOT).
- Todo el flujo funciona **solo con el móvil**: cámara → fotos → correcciones → informe.
