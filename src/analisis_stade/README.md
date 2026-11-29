# analisis_stade · profundidad del dibujo y mapa de desgaste (Rodi Vision)

A partir de **fotos de la banda** (rueda de pie, foto frontal), el módulo calcula:
- la profundidad en mm de 3 zonas (A / CENTRO / B);
- un mapa de calor del desgaste proyectado sobre la foto;
- un diagnóstico (alineación, presión, rotación, plano de frenada, cupping, feathering).

Todo funciona solo con CPU. Hay dos métodos:

| | **Sombra + TWI (B + E)** ⭐ recomendado | Monocular (Depth Anything) |
|---|---|---|
| Fotos | Linterna lateral a unos 45°. Se recomienda también la foto ambiente y, opcionalmente, otra linterna desde el otro lado | Una foto normal |
| Escala | El TWI (1,6 mm) en cada foto. No hace falta conocer el ángulo ni la distancia | El TWI sobre el relieve monocular |
| Fiabilidad | Con sintéticos: error medio de unos 0,2 mm y estado correcto en un 90 % de los casos. **Falta validar con profundímetro** | Poco fiable: el relieve no es métrico, ±1-2 mm |
| Código | `pipeline_shadow.py`, `shadow/`, `twi_state/`, `session.py` | `pipeline.py`, `depth/`, `geometry/twi.py` |

### Método de sombras: cómo funciona

```
linterna a un lado ─► sombra de la pared del surco sobre el fondo:  s = D / tanθ (+ canto)
                      sombra sobre el TWI (1,6 mm):                  s_TWI = (D − 1,6) / tanθ (+ canto)
   k = 1,6 / (s_fondo − s_TWI)   [mm/px]     D = k·(s_fondo − c)     c = f · anchura del surco
```
- **B (mm)**: la sombra se mide por área de déficit de luz, que se mantiene lineal aunque haya desenfoque. Además:
  - se resta la foto ambiente para aislar la luz de la linterna;
  - las fotos tomadas a pulso se alinean (ECC);
  - el TWI se busca con consenso entre surcos, lo que descarta láminas y suciedad.
- **f** (la sombra del canto redondeado) es el **único parámetro a calibrar**: bastan 3-5 medidas de profundímetro, con `shadow/calibrate.py`.
- **E (estado del TWI)**:
  - reglas sin entrenar, que clasifican la relación de sombras en *a_ras / casi / visible / hundido* (ilegal / cambiar / planificar / correcto) con probabilidades;
  - encima, un clasificador para pocos datos (`twi_state/classifier.py`), entrenado con sintéticos más etiquetas reales (`twi_state/dataset.py`, hojas de contacto para anotar).
- **Desgaste irregular**: una foto en cada TWI de la rueda (`session.py`). Detecta plano de frenada, cupping, desgaste irregular y feathering (diferencia entre la linterna izquierda y la derecha).
- **Sin datos reales**: `shadow/synth.py` genera fotos sintéticas con profundidad conocida, que sirven para la demo, los tests y el preentrenamiento.
- **Notebook**: [notebooks/04_sombra_twi.ipynb](../../notebooks/04_sombra_twi.ipynb) (evaluación, sensibilidad, calibración, E y sesión).

### Método monocular (el primero; se conserva para comparar)

```
foto ─► Roboflow tire-tread/5 (global + por zona, caché sha256) ─► control de coherencia
    └─► Depth Anything V2 Small (CPU, 770) ─► segmentación de la rueda (si no hay mask_json)
         └─► rectificación: 12 homografías por franja (H y H⁻¹) ─► 600×1200
              ├─► surcos: perfil por columna (intensidad + relieve) + find_peaks ─► zonas A/CENTRO/B
              ├─► TWI: máximo local en el fondo de cada surco + consenso entre surcos
              ├─► escala: a = 1,6 / (d_TWI − d_fondo); mm = a·(d_nervio − d_fondo)
              ├─► rejilla 24×60 (mm) ─► heatmap_rectified.png · overlay.png (H⁻¹) · heatmap3d.json · grid.json
              └─► wear_map: reglas + restricciones de rotación (OUTSIDE/INSIDE, ROTATION)
```

## Uso

```bash
pip install -r src/analisis_stade/requirements.txt
# Sombras: una posición (linterna a la izquierda + ambiente [+ linterna a la derecha])
python -m src.analisis_stade.cli --lit p1_left.jpg --ambient p1_amb.jpg --lit2 p1_right.jpg --out out.json
# Sombras: rueda completa (carpeta con p1_amb.jpg, p1_left.jpg, p1_right.jpg, p2_..., una posición por TWI)
python -m src.analisis_stade.cli --session fotos/rueda1 --out out.json [--markers OUTSIDE,ROTATION]
# Monocular (una foto normal)
python -m src.analisis_stade.cli --images a.jpg b.jpg --out out.json [--depth-size 770]
# Calibración (único parámetro) y clasificador del TWI
python -m src.analisis_stade.shadow.calibrate --gauge gauge.csv          # photo_id, groove_idx, gauge_mm
python -m src.analisis_stade.twi_state.dataset --session fotos/rueda1 --tire rueda1   # recortes + hojas para anotar
python -m src.analisis_stade.twi_state.classifier --synth 80 [--labels data/stade/twi_crops/labels.csv]
# API
uvicorn src.analisis_stade.api:app --host 127.0.0.1 --port 8000
# tests
python -m pytest src/analisis_stade/tests -q
```

Notebooks:
- [03_desgaste_banda.ipynb](../../notebooks/03_desgaste_banda.ipynb): método monocular paso a paso y su fiabilidad.
- [04_sombra_twi.ipynb](../../notebooks/04_sombra_twi.ipynb): método de sombras.

### API

| Método | Ruta | Qué hace |
|---|---|---|
| POST | `/api/tread/shadow` | **Sombras**, síncrono (1-3 s). Multipart: `lit` (obligatorio), `ambient` y `lit2` opcionales; campos `light`, `tire_id`, `position`, `markers`, `mask_json`. |
| GET | `/api/tire/{tire_id}` | Agrega las posiciones de una rueda: medias, mínimos, plano, cupping, feathering y `circumferential.png`. |
| POST | `/api/tread/{photo_id}/analyze` | Lanza el análisis en segundo plano y devuelve `{status:"queued"}`. Parámetros opcionales: `markers`, `depth_size`. |
| GET | `/api/tread/{photo_id}` | Devuelve el resultado JSON con las URLs de los artefactos. |
| GET | `/api/tread/{photo_id}/grid` · `/image` | Rejilla y surcos en píxeles; foto original (los usa la herramienta de etiquetado). |
| POST | `/api/tread/upload` | Subida directa, sin módulo de captura ni MySQL. Devuelve un `photo_id`. |
| POST | `/api/gauge` | Guarda una medida del profundímetro. Si MySQL no está disponible, la guarda en `DATA_DIR/gauge_local.csv`. |
| GET | `/api/gauge/export.csv` | Exporta las medidas a `reports/gauge_export.csv`. |

Formato del `mask_json` (lo genera el módulo de captura):
- `tread_quad_px`: 4 puntos `[x, y]` (TL, TR, BR, BL).
- `twi_band_px`: `[y0, y1]` o 4 puntos.
- `zone_dividers`: `[f0, f1]`, fracciones del ancho. Es opcional.

### JSON de salida

Lleva los campos del enunciado (`depth_mm`, `status`, `uncertainty_mm`, `confidence`, `method`, `twi_detected`, `scale_cv`, `rf_state`, `wear_pattern`, `recommendations`, `needs_review`, `artifacts` y `model_version`) y, además:
- `reason`: por qué hay que revisarlo;
- `warnings`: avisos de fiabilidad;
- `details`: surcos, TWI, escala por surco, tiempos y la versión sin normalizar.

`method` puede valer:
- `twi_scale`: medida con la escala del TWI;
- `rf_fallback`: estimación grosera a partir de Roboflow;
- `none`: no hay medida;
- `error`: el análisis ha fallado. Nunca peta: el JSON lleva `needs_review: true` y `reason`.

## Despliegue (Ubuntu Server + Apache + MySQL)

```bash
sudo mkdir -p /etc/rodi /srv/rodi/data && sudo cp src/analisis_stade/.env.example /etc/rodi/.env   # rellenar
python3 -m venv /opt/rodi/venv && /opt/rodi/venv/bin/pip install -r src/analisis_stade/requirements.txt
mysql rodi < sql/002_tread.sql
sudo cp src/analisis_stade/deploy/rodi-analysis.service /etc/systemd/system/
sudo systemctl daemon-reload && sudo systemctl enable --now rodi-analysis
# Apache: incluir deploy/apache-rodi.conf en el vhost HTTPS (ProxyPass /api/, Alias /data/results/ y /stade/)
sudo a2enmod proxy proxy_http headers && sudo systemctl reload apache2
```

Servicios externos:
- **Roboflow** (`tire-tread/5`, Public Domain, `ROBOFLOW_API_KEY`). Sin clave o sin red: `rf_state: null`.
- **Hugging Face** (`depth-anything/Depth-Anything-V2-Small-hf`). Se descarga la primera vez, unos 100 MB, en `HF_HOME`.

## Protocolo

**Foto:**
- la rueda de pie y la cámara frontal a la banda, a 20-30 cm;
- la banda debe ocupar al menos el 50 % del ancho;
- usa la máscara de captura (quad + banda del TWI) y deja un TWI en la mitad inferior de la foto;
- luz rasante (linterna) para marcar los surcos, y limpia las piedras o la suciedad de los surcos.

**Etiquetado** (`/stade/label_gauge.html`):
1. Por cada rueda, gira hasta cada uno de los 6 TWI.
2. Haz la foto con la máscara.
3. Mide con el profundímetro cada surco en 2-3 filas marcadas con tiza. Toca el punto en la foto y escribe los mm.

Con 2 ruedas × 6 fotos × 4 surcos × 2-3 filas salen unos 100-150 puntos. Después:
`python -m src.analisis_stade.calib.train --csv reports/gauge_export.csv` → `reports/mae.png`, `mae_by_zone.csv`. El modelo solo se activa si mejora el MAE del baseline.

## Limitaciones conocidas

### Método de sombras (sin validar todavía con profundímetro)
1. **Sintéticos ≠ realidad.** El error medio de unos 0,2 mm se mide con un render que usa el mismo modelo físico. Las paredes inclinadas, los dibujos en zig-zag, la goma brillante y la suciedad real no están simulados.
2. **f sin calibrar.** El valor por defecto (0,048) sale de sintéticos. El canto de un neumático real es distinto y hay que calibrarlo con 3-5 medidas.
3. **Frontera 1,6-2,2 mm.** Un escalón de 0,2-0,5 mm sobre el TWI da solo 1-2 px de sombra. Se combina con la escala de los otros surcos y se avisa.
4. **Ángulo de la linterna.**
   - Por encima de unos 55°, la sombra del TWI es corta: se avisa y se marca para revisar.
   - Por debajo de unos 40°, la sombra llena el surco en neumáticos nuevos: se da una cota inferior («≥»).
5. **Sin TWI visible no hay escala.** Hay que encuadrar un TWI en la mitad inferior de la foto.

### Método monocular (medidas con la foto de ejemplo, sin validar con profundímetro)
1. **Depth Anything no es métrico a la escala de un surco.** Su relieve nervio-fondo crece ×5 entre filas cercanas por la resolución y el ángulo, no por el desgaste. Una escala única del TWI daría un mapa rojo arriba y verde abajo (artefacto).
   - Por defecto (`Params.row_normalize`), cada fila se normaliza al relieve de las filas del TWI. Se mantiene el patrón A/CENTRO/B, pero el **desgaste a lo largo de la banda no se puede evaluar** con una sola foto.
2. **Depende de la resolución de entrada.**
   - A 518, DA no ve los surcos: la puerta de validez lo detecta y no se publican mm.
   - Entre 630, 770 y 910, la profundidad cambia más de 1 mm.
   - Con variantes razonables, el rango en la foto de ejemplo es de 1,3 a 4,6 mm. El criterio del reto (±0,5 mm) **no está garantizado** hasta calibrar con medidas reales.
3. **Dependencia del TWI.**
   - Sin TWI visible no hay escala: se usa el fallback de Roboflow o no se da medida.
   - La suciedad dentro del surco puede parecer un TWI. El consenso entre surcos la descarta, pero si solo se ve un surco no hay con qué comparar.
4. **Homografía sobre un cilindro.** Es una aproximación, por eso se mide solo en la mitad cercana. Las franjas corrigen la curvatura del contorno, pero no el escorzo a lo largo de la banda.
