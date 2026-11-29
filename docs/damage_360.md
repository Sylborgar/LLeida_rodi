# Daños de carrocería en vídeo 360° (nivel 5)

*Informe de trabajo, 29/11/2026*

## Qué hace

El recepcionista abre el expediente en la web, pulsa **«Grabar / subir vídeo 360°»** y da una vuelta al coche con el móvil. Uno o tres minutos después, el expediente muestra:

- el **modelo 3D del coche** (`web_utils/coche.glb`) con las piezas dañadas coloreadas según el tipo de daño y marcadores numerados;
- la **lista de daños** en castellano («3 Grieta · Portón / maletero · 89 %»), con una miniatura y el momento del vídeo en que se ve;
- al tocar un daño (en la lista o en el 3D), la **foto general con la elipse numerada y la ampliación**, en el mismo formato que `data/inspection_example/sergi.pdf`. Son las fotos que irán al informe PDF.

También genera la *fitxa d'entrada* en catalán (`fitxa.txt`: «1 Ratllada al para-xocs davanter»).

## Cómo funciona

```
vídeo → fotogramas nítidos (2/s) → YOLO: coche + piezas + daños → daño→pieza → agrupar en el tiempo → damages.json + fotos
```

| Paso | Detalle |
|---|---|
| Fotogramas | 2 por segundo y lado largo ≤ 1280 px. Se descartan los borrosos con la nitidez de `read_flanc/calidad.py`, con un umbral relativo a la mediana del vídeo. |
| Modelos (CPU) | **Daños**: `mitbersh/car-damage-segmentation` (YOLO26-m, 6 clases CarDD). **Piezas**: `mitbersh/car-parts-segmentation` (33 piezas con lado izquierdo/derecho). **Coche**: `yolo26n-seg` (COCO). Están en `models/damage/`; sin red una vez descargados. |
| Daño → pieza | Se usa la pieza con más solape con la máscara del daño. Si no se dispone de modelo de piezas, se recurre a una heurística por posición y se avisa. |
| Ángulo de cada fotograma | Se calcula a partir de **las piezas visibles** (por ejemplo, si se ven el para-xocs y la calandra, es el frontal). Así no hace falta que el recepcionista empiece por delante ni que camine a velocidad constante. Sirve para colocar los marcadores en el 3D. |
| Filtros contra falsos positivos | El daño tiene que estar dentro del coche (≥70 %) y no ser enorme. Se aplica una confianza mínima por clase y la coherencia clase↔pieza («faro roto» fuera de un faro → «golpe»; «golpe» en un cristal → se descarta). Se ignora el entorno de la matrícula. El daño se tiene que ver en ≥2 fotogramas (≥8 para «cristal roto», por los reflejos del parabrisas) y superar una puntuación mínima. Todo se configura en `src/damage_360/config.py`. |
| Agrupar | El mismo daño visto en varios fotogramas se cuenta una vez y se escoge su mejor foto: centrada, grande y con mucha confianza. |

## Integración en la web (`rodi-web`)

| Archivo | Cambio |
|---|---|
| `app/expediente.php` | La sección «Fotos del coche entero», que tenía el botón «Disponible próximamente», pasa a ser **«Estado de la carrocería (vídeo 360°)»**. Tiene cuatro estados: sin vídeo (guía de grabación + botón), analizando (barra de progreso y recarga automática), hecho (3D + lista) y error. La galería de fotos registradas se mantiene debajo. |
| `app/assets/css/estilo.css` | Estilos de la sección con la paleta de Rodi (`?v=8` para que el móvil no use la caché). |
| `apache/*.conf` | Subida de hasta 500 MB **solo** en `/api/damage/analyze`. |
| `systemd/rodi-api.service` | `YOLO_CONFIG_DIR` (www-data no tiene HOME). |
| `scripts/setup_vm.sh` | Instala torch CPU + `.[damage]` y descarga los pesos. |
| `docs/INTEGRACION_API.md` | Contrato de los endpoints nuevos. |

En la API (`src/api/damage.py`, montada en `api/main.py`), el análisis va **en segundo plano** y escribe `status.json`. El proxy de Apache corta a los 120 s, y con `--workers 2` el estado no puede vivir en memoria. La sesión es el código del expediente (`EXP-0003`).

**El modelo 3D**: `coche.glb` es una sola malla con una textura, sin piezas. `glb_parts.js` la **trocea al cargarla**: clasifica cada triángulo por su posición y su normal, y crea capó, puertas, aletas, estribos, ruedas, techo, lunas, maletero y para-xocs, con los nombres de `PART_TO_MESH`. Para pintar, reutiliza el shader de `web_utils/modelo_coche.html`: sustituye solo los píxeles rojos de la pintura. Así el coche sale gris y la pieza dañada se pinta del color del daño, sin perder cristales, faros ni llantas. Si el GLB no está, el visor dibuja un coche procedural con las mismas piezas.

## Resultados con los vídeos del reto

Comparados con las fichas de referencia (`data/video_360/*.txt`), en CPU:

| Vídeo | Detectado | Referencia | Valoración |
|---|---|---|---|
| elisenda | 6: grieta en el portón y en la aleta trasera derecha (89 %), para-xocs trasero, 2 llantas, aleta trasera izquierda | Golpe en la esquina trasera derecha + llanta delantera derecha | ✅ Encuentra el golpe principal y la llanta. La aleta izquierda probablemente es un falso positivo. **Es el vídeo para la demo.** |
| jordi | 2: rayada en el para-xocs delantero, grieta en la puerta delantera izquierda | Techo quemado por el sol, falta el tapacubos, aleta delantera izquierda | ⚠ Sus daños no son clases del modelo |
| angel | 3: para-xocs delantero, para-xocs trasero, faro derecho | Esquina delantera izquierda, trasera derecha (dudosos) | ≈ Acierta la zona, pero no el lado |
| bea | 0 | 3 daños leves | ❌ |
| sergi | 0 | 8 picotazos y rayas finas (coche blanco) | ❌ |

Tiempo: 1-2 minutos por vídeo de 60 s en un portátil (CPU, una escala). **Conclusión**: el sistema localiza bien los **golpes y las deformaciones**, pero **no ve los picotazos ni las rayas finas** en vídeo de móvil de baja resolución (464×832). En esos casos, la ficha avisa y el técnico revisa a simple vista.

## Estado de la integración (29/11, 07:30)

- **API lista** (`src/api/main.py` vuelve a montar `/damage`). Novedades para la demo:
  - `GET /damage/demo-videos` lista los vídeos del servidor;
  - `POST /damage/analyze` con `demo=<nombre>` analiza uno de ellos sin subirlo y, si ya se había analizado (caché en `data/damage/demo_cache/`), lo devuelve al instante;
  - cada daño trae `shots` (hasta 3 fotogramas del vídeo con su segundo), que el visor enseña en el panel de detalle.
- **Web (`rodi-web`)**: la integración se retiró en el commit `484c672` para probar la calidad de rueda por separado. Ahora la monta el equipo web con [prompt_video360_web.md](prompt_video360_web.md): desplegable de demo + grabar, 3D, lista con fotogramas y guardado en MySQL para el informe.

## Gemini: juez y segundo detector (29/11, 08:30)

El detector YOLO da muchos falsos positivos en vídeo (juntas, reflejos, llantas) y casi no ve los daños finos. Gemini entra en dos sitios (`src/damage_360/judge.py`, `gemini_scan.py`), con la misma `GEMINI_API_KEY` que la lectura de ruedas:

1. **Juez**: cada candidato de YOLO (hasta 14 por vídeo) se manda con la vista general marcada, la ampliación sin marcas y otra vista. Gemini dice si es real, corrige tipo y pieza, y explica el motivo (`judge.reason`). El prompt no le dice qué tipo propone YOLO, para que no se deje influir, y le pide que sea escéptico; los golpes piden seguridad ≥ 0,85. Con juez, YOLO trabaja más permisivo para tener más candidatos. Los rechazados se guardan en `rejected[]` con foto y motivo.
2. **Escáner**: unos 12 fotogramas clave (uno cada ~30° de la vuelta). Gemini localiza daños con caja (`box_2d`) y la pieza la decide el modelo de piezas. Encuentra lo que YOLO no ve: el golpe principal de elisenda, el techo quemado de jordi y la rayada de la puerta de sergi.
3. **Demo con marcas negras**: si un vídeo de demo lleva `marcas` en el nombre (o con `--demo-marks` / `demo_marks=1`), Gemini cuenta las líneas negras de rotulador o cinta como rayadas.
4. **Sin cuota o sin red**: el candidato se queda solo si pasa los umbrales estrictos de cuando no hay juez, y se avisa en `warnings`.

**Evaluación contra las fichas** (`python scripts/eval_damage.py`; `--rejudge` repite solo Gemini sin YOLO). Cuenta como acierto si coincide el tiempo (±1,5 s) y la zona.
- El juez **rechaza bien** las juntas del portón y del paragolpes (*«es la junta y el borde de cierre del maletero, no un daño»*), las llantas, las rejillas y los reflejos.
- El fallo típico de Gemini era inventarse **golpes en las puertas por el reflejo de quien graba**. Desde que el prompt lo menciona, los rechaza (*«es el reflejo de la persona que graba con el móvil»*).
- Ojo con las fichas: `sergi.txt` dice puerta delantera *derecha*, pero `sergi.pdf` (con foto) dice *izquierda*, que es lo que detecta Gemini. Varias filas son picotazos que no se ven en 464×832.
- **Pendiente**: repetir la evaluación completa con cuota. Durante las pruebas se agotó la de Flash y Flash-Lite. Comando: `python scripts/eval_damage.py --rejudge`.

## Cómo probarlo

```bash
pip install -e ".[damage]"
python scripts/download_damage_weights.py
python -m src.damage_360.cli data/video_360/elisenda.mp4 --out data/damage/results/elisenda --debug
uvicorn api.main:app --app-dir src --port 8010
#   visor completo:  http://localhost:8010/damage/viewer/?session=elisenda
#   como en la web:  http://localhost:8010/damage/viewer/?session=elisenda&embed=1&lang=es
#   subir un vídeo:  curl -F video=@coche.mp4 -F session=EXP-0001 localhost:8010/damage/analyze
```

El notebook `notebooks/damage_demo.ipynb` hace lo mismo paso a paso y enseña las fotos del informe.

## Pendiente

1. **Sentido de giro**: acierta en elisenda, jordi y angel, pero sale al revés en bea y sergi. Afecta a dónde se colocan los marcadores, no a la pieza asignada.
2. **Daños pequeños**: probar la segunda escala (`--scales 896,1280`, unas 3 veces más lento) o recortes en mosaico sobre las piezas, para recuperar picotazos y rayas.
3. **Informe PDF**: las fotos ya están (`crops/dmg_XXX.jpg`, `_zoom.jpg` y `view_*.jpg` para la portada). Falta que «Generar informe» las incluya y guardar los daños en MySQL.
4. **Troceado del GLB**: los faros y los pilotos todavía quedan dentro del para-xocs. Se ajusta con los umbrales de `assets/car.json`.
5. La web no se ha probado en un servidor con PHP y MySQL: solo una maqueta con el mismo HTML y CSS, y la API real en local.
