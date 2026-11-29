# LLeida_rodi · Rodi Motor Services (HackEPS)

Plataforma completa para el taller: **web móvil de recepción + análisis IA de los neumáticos + detección de daños de carrocería en vídeo 360° + informe PDF corporativo**.

El recepcionista hace las fotos con la cámara del móvil guiada en pantalla; el sistema lee el flanco del neumático (marca, medida, índices, DOT), mide el desgaste de la banda (visión clásica por silueta, sombra con linterna y mapa IA), detecta daños de carrocería en una vuelta 360° al coche y genera un informe listo para el cliente.

## Qué incluye

| Módulo | Qué hace | Dónde |
|---|---|---|
| Web de taller | Login, expedientes, clientes, cámara guiada, fichas con semáforo, informes | `rodi-web/` (PHP + MySQL + Apache) |
| API de IA | Lectura del flanco con Gemini, precheck de calidad, análisis de la banda, mapa IA | `src/` (FastAPI) |
| Daños 360° | Detección de daños en vídeo, asignación a piezas, visor 3D | `src/damage_360/` |
| Notebooks | Desarrollo y calibración de cada método | `notebooks/` |
| Documentación | Integración web, cámara, daño 360, desgaste | `docs/` |

## Arquitectura

```
📱 Móvil (Safari/Chrome, HTTPS)
   │
   ▼
Apache :443 ──► Web PHP (/var/www/html) ──► MySQL (rodi_motor)
   │                  │
   │ /api/* (proxy)   │ correcciones y confirmaciones (verificación server-side)
   ▼                  ▼
API FastAPI (:8000, systemd rodi-api) ──► Gemini + modelos locales (YOLO26, Depth Anything)
   └── data/wheels/   fotos, lecturas y análisis en disco
```

- La **web nunca llama a Gemini**: todo pasa por la API (`/api`), en el mismo dominio.
- La **API no toca MySQL**: guarda fotos/lecturas en su disco y devuelve JSON.
- El **backend PHP** verifica server-side antes de guardar en MySQL.

## Cómo usar la web (flujo completo)

1. **Entrar** en `https://IP-del-servidor/` y hacer login con las credenciales demo creadas en el despliegue (cámbialas tras la demo).
2. **Nuevo expediente**: datos del cliente (nombre, correo) y del vehículo (modelo, matrícula). Se crea con número `EXP-XXXX`.
3. **Abrir la cámara** desde el expediente y hacer las fotos de cada rueda con la guía en pantalla:
   - `rueda` — rueda completa de frente.
   - `medida` — primer plano de la medida (205/55R16).
   - `dot` — primer plano del DOT.
   - `estado` — la banda desde el suelo, **arco superior contra el fondo** (trapecio + zonas en pantalla). Es la foto que alimenta el análisis del desgaste.
   - `linterna` (opcional) — foto con linterna a 45° para el análisis de sombra/TWI.
   La máscara y el precheck en vivo (rojo/amarillo/verde, ~10-50 ms) indican cuándo la foto es válida.
4. **Revisar la lectura**: cada campo (medida, marca, modelo, índice, velocidad, DOT) llega con semáforo verde/ámbar/rojo. Los campos no leídos o erróneos se corrigen **a mano con el lápiz** (nunca es obligatorio validar; solo lo corregido/cumplido cuenta en el % de validación).
5. **Estado de la banda**: tarjeta embebida con profundidad mínima, conclusión (ILEGAL / CAMBIAR / PLANIFICAR / CORRECTO), mapa de calor, recorte ampliado y gráfica de muescas con los límites legales (1,6 mm mínimo / 3,0 recomendado).
6. **Daños 360°** (opcional): grabar una vuelta al coche → daños agrupados por pieza y visor 3D.
7. **Informe**: botones **Generar informe** (PDF corporativo con cliente, vehículo, fotos, análisis y conclusión), **Visualizar** (en el navegador) y **Descargar**.

El detalle del método de desgaste (silueta clásica, sombra/TWI, mapa IA y sus métricas) está en [`docs/desgaste/informe_desgaste_banda.pdf`](docs/desgaste/informe_desgaste_banda.pdf) · la misma copia que sirve la web en "Cómo medimos el desgaste".

## Documentación

| Documento | Contenido |
|---|---|
| [`docs/BACKEND.md`](docs/BACKEND.md) | **Tecnologías del backend**: API FastAPI + IA y backend PHP/MySQL/Apache |
| [`docs/FRONTEND.md`](docs/FRONTEND.md) | **Tecnologías del frontend**: páginas, JS, cámara, UI corporativa |
| [`rodi-web/README.md`](rodi-web/README.md) | Web de taller: arquitectura, despliegue, endpoints PHP |
| [`docs/desgaste/informe_desgaste_banda.pdf`](docs/desgaste/informe_desgaste_banda.pdf) | Informe técnico del desgaste de la banda (visión clásica, sombra, mapa IA) |
| [`docs/integracion_web.md`](docs/integracion_web.md) | Contrato web ↔ API (diagramas, endpoints, MySQL, Apache) |
| [`docs/camara_precheck.md`](docs/camara_precheck.md) | Máscara de cámara + precheck en vivo |
| [`docs/damage_360.md`](docs/damage_360.md) | Pipeline de daños 360° completo |
| [`data/README.md`](data/README.md) | Estructura de carpetas de datos |

## Puesta en marcha

```bash
# API (una vez)
pip install -e ".[notebook]"
cp .env.example .env          # y pon tu GEMINI_API_KEY

# API (servicio)
uvicorn api.main:app --app-dir src --port 8000      # en producción: systemd rodi-api

# Web (despliegue en el servidor)
# scripts y detalles en rodi-web/README.md
```

Sin `GEMINI_API_KEY`, el check funciona igualmente con la parte local y lo indica como aviso.

---

# Detalle técnico de la API

## Lectura del flanco (`src/read_flanc`)

```
App (cámara) ──POST /capturas/{c}/ruedas/{pos}/fotos/{rol}──► FastAPI (src/api)
                                                                  │
                         read_flanc (src/read_flanc)              ▼
   1. Calidad local (nitidez, exposición, contraste, reflejos)   calidad.py
   2. Geometría: centroide y radios de la rueda (Hough)          geometria.py
      + check OCR rápido con Gemini Flash-Lite                   check.py / gemini.py
      → ok / repetir + mensajes para el recepcionista
   Preprocesado (CLAHE, top/black-hat, gradiente, desenrollado)  preproceso.py
   3. Extracción con Gemini Flash (structured output, 2 lecturas) extraccion.py
   4. Normalización + reglas + tablas                            reglas.py
   5. Fusión + confianza y nivel por campo + needs_review         fusion.py
```

Cámara en vivo: la app dibuja una máscara (`GET /guias`) y manda fotogramas a `POST /precheck/{rol}` (OpenCV, ~10-50 ms, sin Gemini), que responde rojo / amarillo / verde con un mensaje para el recepcionista. Con dos verdes seguidos, la app hace la foto y la sube. Contrato, ejemplo JS y configuración de Apache en [docs/camara_precheck.md](docs/camara_precheck.md). Umbrales: `python scripts/calibrar_precheck.py`.

Fotos requeridas por rueda: `rueda` (rueda completa de frente), `medida` (primer plano de la medida) y `dot` (primer plano del DOT). La estructura de carpetas está en [data/README.md](data/README.md).

## Confianza por campo (colores de la UI)

`POST /capturas/{c}/ruedas/{pos}/lectura` devuelve, para cada campo (marca, modelo, medida, indice_carga, velocidad y dot), un `valor`, una `confianza` de 0 a 1 y un `nivel`. El resultado se guarda en `data/wheels/processed/<c>/<pos>/lectura.json`.

- La confianza se calcula con `0.4·confianza de Gemini + 0.4·acuerdo entre 2 lecturas (original y clahe_limpio) + 0.2·reglas`. Si las reglas dan el valor por inválido, queda limitada a 0.4.
- `nivel`: `alta` si es ≥ `CONF_ALTA` (0.85, verde), `media` si es ≥ `CONF_MEDIA` (0.60, ámbar) y `baja` en el resto (rojo). Los umbrales y colores se piden a `GET /confianza/umbrales`.
- `needs_review` es true si algún campo clave (medida, índice, velocidad o DOT) no tiene nivel `alta`. El técnico confirma o corrige con `PUT .../lectura`.
- Calibración contra `labels.csv`: notebook `02_extraccion.ipynb`.

**Conectarlo con la web** (diagramas, endpoints, MySQL, Apache): [docs/integracion_web.md](docs/integracion_web.md).

## Desgaste de la banda (`src/analisis_stade`)

Tres métodos complementarios sobre la foto `estado` (y la de linterna):

- **Visión clásica** (`silhouette.py`): recorte superior → borde subpíxel → línea base de la corona → muescas (`find_peaks`) → profundidad en mm con la escala del ancho de sección → clasificación legal (1,6 / 2,2 / 4 mm; recomendado 3 mm) sobre las ranuras principales en los 3/4 centrales. Si no aísla muescas, estima por el perfil de la corona.
- **Sombra + TWI** (`pipeline_shadow.py`): foto con linterna a 45° contra la de ambiente; el ángulo de la sombra en el TWI da otra estimación de profundidad.
- **Mapa IA** (`depth/`): Depth Anything V2 Small + segmentación de la banda → mapa orientativo del desgaste por zonas (A/CENTRO/B).
- **Fusión** (`fusion.py`): una sola conclusión por rueda (ILEGAL / CAMBIAR / PLANIFICAR / CORRECTO) con fuente, incertidumbre y `needs_review`; el profundímetro manual siempre manda.

Los detalles, métricas y comparativas están en [`docs/desgaste/informe_desgaste_banda.pdf`](docs/desgaste/informe_desgaste_banda.pdf).

## Daños de carrocería en vídeo 360° (`src/damage_360`)

El recepcionista graba una vuelta al coche. El sistema detecta los daños, decide en qué pieza está cada uno, agrupa el mismo daño visto en varios fotogramas y lo muestra en un coche 3D. Además genera la *fitxa d'entrada* en catalán y las fotos para el informe PDF.

```
vídeo → fotogramas nítidos (2 fps) → [máscara coche] [piezas] [daños] → daño→pieza → agregación temporal → damages.json → visor three.js
```

- **Daños**: `mitbersh/car-damage-segmentation` (YOLO26-m seg, 6 clases CarDD). Se puede cambiar por `Danishali273/Car-Damage-Type-Segmentation` (`best.pt`) con `DAMAGE_WEIGHTS=models/damage/damage_alt.pt` en el `.env`.
- **Piezas**: `mitbersh/car-parts-segmentation` (YOLO26-s, 33 clases con lado `left_`/`right_` del coche). Si falta, se usa una heurística por posición y se avisa en `warnings`.
- **Coche**: `yolo26n-seg.pt` (COCO, clases car/truck). Sirve para descartar los daños que caen fuera del coche.
- **Azimut de cada fotograma**: se calcula a partir de las piezas visibles (media circular). Así funciona aunque el recepcionista no camine a velocidad constante ni empiece por delante, y también detecta el sentido de giro. Sin modelo de piezas se usa `360·t/duración`.
- **Filtros contra el ruido**: daños dentro del coche (≥70 %), área máxima, confianza mínima por clase, coherencia clase↔pieza (un «far trencat» fuera de un faro se reetiqueta como «cop»), ≥2 vistas (≥3 para vidrio roto) y una puntuación mínima. Todos los umbrales están en `src/damage_360/config.py`.

```bash
pip install -e ".[damage]"
python scripts/download_damage_weights.py              # una vez (~85 MB en models/damage/); después funciona sin red
python -m src.damage_360.cli data/video_360/elisenda.mp4 --out data/damage/results/elisenda --debug
#   --raw imprime las detecciones crudas · --scales 896,1280 da más recall (≈3× más lento)
uvicorn api.main:app --app-dir src --port 8010
#   visor:  http://localhost:8010/damage/viewer/?session=elisenda
#   sin API: abre src/damage_360/web/viewer3d/ con un servidor estático (usa sample_damages.json)
```

Salida en `data/damage/results/<sesion>/`:
- `damages.json`: un daño por entrada (`class`, `label_ca`, `part`, `part_ca`, `confidence`, `n_frames`, `azimuth_deg`, `bbox_uv`, `best_frame`…).
- `fitxa.txt`: la ficha numerada en catalán («1 Ratllada al para-xocs davanter»).
- `crops/dmg_XXX.jpg` y `crops/dmg_XXX_zoom.jpg`: vista general y ampliación con la elipse numerada, en el formato de `data/inspection_example/sergi.pdf`.
- `crops/view_{front,right,back,left}.jpg`: vistas generales del coche para la portada del informe.
- `frames_debug/`: overlays de cada fotograma (con `--debug`).

API: `POST /damage/analyze` (multipart `video` **o** `demo=<nombre>` + `session` opcional; asíncrono, con caché para las demos), `GET /damage/demo-videos`, `GET /damage/{id}/status`, `GET /damage/sessions`, `GET /damage/{id}`, estáticos en `/damage/results/…` y el visor en `/damage/viewer/` (`?embed=1&lang=es` para incrustarlo). En la web de recepción está integrado en `rodi-web/app/expediente.php`. Informe completo: [docs/damage_360.md](docs/damage_360.md).

Visor 3D (`src/damage_360/web/viewer3d/`): three.js en local (no usa CDN, así que funciona sin red). Colorea las piezas dañadas según la clase y pone marcadores numerados. Al tocar un marcador, la lista o una pieza, enseña la foto, el tipo, la confianza y el tramo del vídeo. Usa `assets/car.glb` (el `web_utils/coche.glb` del equipo, troceado en piezas al cargarlo con `glb_parts.js`); si no existe, usa un coche procedural con las mismas piezas (ver `assets/README.md`). Se adapta al móvil y tiene un botón «Pujar vídeo».

## Modelos

- `gemini-flash-lite-latest` para el check y `gemini-flash-latest` para la extracción. Son alias que siempre apuntan a la versión actual; se pueden fijar en `.env` (así lo hace la instalación: `GEMINI_MODEL_CHECK` / `GEMINI_MODEL_EXTRACT`).
- Los pesos de daño/piezas/coche se descargan con `scripts/download_damage_weights.py` y viven en `models/` (no se borran ni se suben al repo).
