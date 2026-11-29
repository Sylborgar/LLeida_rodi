# Trabajo futuro: qué haríamos con datos reales

Hoy el sistema estima la profundidad de la banda **sin datos etiquetados**. Usa geometría, la rectificación de la banda, la detección de surcos y la localización de los TWI (los testigos de desgaste de 1,6 mm). Funciona, pero sin una verdad de referencia no podemos dar un error en mm validado.

**Con datos medidos, el sistema pasaría de «estimación plausible» a «medida validada».** Esto es lo que haríamos.

---

## 1. El problema: no hay datos públicos

Hemos buscado y **no existe ningún dataset público con fotos de neumáticos etiquetadas con la profundidad en mm o con el estado del TWI**.

| Fuente | Qué contiene | ¿Sirve? |
|---|---|---|
| [Roboflow tire-tread](https://universe.roboflow.com/mark-aft7n/tire-tread/dataset/4) | Unas 5.351 imágenes con cajas de "tread" | Solo detecta la banda, sin profundidad |
| [Roboflow tire-detect](https://universe.roboflow.com/tiredamage/tire-detect-99ugk) | NORMAL / BAD / BALD por imagen | Etiqueta débil, sin mm |
| [tyre-tread-detection](https://universe.roboflow.com/multichart/tyre-tread-detection-ulhub) | "tread" / "tread-shallow" | La versión publicada tiene 0 imágenes |
| [TireWear_v2](https://universe.roboflow.com/laundrystain/tirewear_v2) | Grietas, bultos, suciedad | No trata la profundidad |
| [Estudio serbio (ScienceDirect)](https://www.sciencedirect.com/science/article/abs/pii/S2950425225000325) | 309 fotos con profundidad medida a mano | El mejor candidato, pero no está claro que sea público |
| [Kang et al.](https://ersearch2.cvtisr.sk/vufind/EdsRecord/edsair,edsair.doi.dedup.....a12e140a9b714113a2e37752cfcddcb1) | Vídeos con profundidad medida | Dataset privado. Los autores dicen que no hay ninguno público |
| [Kaggle Synthetic Tyre RUL](https://www.kaggle.com/datasets/krishnamj/synthetic-automobile-tyre-rul-data) | Datos tabulares sintéticos | Sin imágenes |

**Conclusión: los datos hay que crearlos.** Si la organización o un taller colaborador nos los hubiera facilitado, habríamos podido entrenar y validar.

---

## 2. Datos que nos gustaría tener

> Detalle completo de fuentes, captura y etiquetado en [datos_deseados.md](datos_deseados.md).

| Qué | Cantidad | Para qué |
|---|---|---|
| Neumáticos con desgaste variado (taller o desguace) | 20–30, al menos 5 con menos de 2 mm | Cubrir todo el rango, incluido el caso ilegal |
| Fotos por neumático: 6 posiciones de TWI × 3 fotos (ambiente, LED izquierdo, LED derecho) | Unas 18 por neumático | Medida por sombra y desgaste irregular |
| Medidas con profundímetro digital (0,01 mm) junto a cada TWI | 4–8 por posición | Verdad de referencia |
| Metadatos: marca, modelo, dimensiones, marcas OUTSIDE/ROTATION | 1 por neumático | Diagnóstico y contexto |

Con 25 neumáticos salen **unos 600 recortes de TWI** y **unos 1.000 puntos medidos**. Una patente de clasificación de TWI ([US 2022/0339969](https://patents.justia.com/patent/20220339969)) recomienda más de 200 imágenes por clase, así que esta cantidad bastaría.

El coste es bajo: un profundímetro de unos 10 €, un soporte impreso en 3D o de cartón con dos LED y un marcador ArUco, y una tarde en un taller. La herramienta de etiquetado ya la tenemos: [label_gauge.html](../src/analisis_stade/web/label_gauge.html).

---

## 3. Qué construiríamos con esos datos

### B · Medida por sombra con luz a ángulo fijo → **mm**

Una luz con elevación θ, perpendicular al surco, hace que la pared del surco proyecte una sombra de longitud `s` sobre el fondo:

```
d = s · tan θ
```

- Un soporte fija la cámara a unos 15 cm y dos LED a unos 45°.
- El marcador ArUco da la escala en mm y la homografía.
- **El propio TWI calibra cada foto:** como mide 1,6 mm, la diferencia entre la sombra sobre el fondo y la sombra sobre el TWI da el ángulo real, `tan θ = 1,6 / (s_fondo − s_twi)`.
- Al comparar el LED izquierdo con el derecho se ve si la medida es fiable. Una asimetría sistemática indica *feathering* (desgaste en dientes de sierra).

### E · Clasificador del estado del TWI → **clase robusta**

- **Entrada:** un recorte rectificado alrededor de cada TWI, que se obtiene automáticamente.
- **Clases**, sacadas del profundímetro sin etiquetar a mano:
  - `a_ras`: menos de 1,6 mm (ilegal)
  - `casi`: 1,6–3 mm
  - `visible`: 3–4 mm
  - `hundido`: más de 4 mm
- **Modelo:** un backbone congelado (DINOv2-small o MobileNetV3) con un clasificador ordinal ligero encima. Funciona con pocos datos y solo con CPU.

### B + E juntos

- Si los mm de B caen dentro de la clase de E, la confianza es **alta**.
- Si no coinciden, el resultado sale con `needs_review` y el motivo.
- Si no se puede medir B (sombra perdida, TWI tapado), se publica la clase de E.

---

## 4. Cómo lo validaríamos

- **Validación dejando fuera un neumático cada vez**, para que el modelo nunca vea el neumático con el que se evalúa.
- **B:** error medio absoluto en mm por zona (interior, centro, exterior) y gráfico de Bland-Altman contra el profundímetro.
- **E:** matriz de confusión y, sobre todo, la tasa de errores de dos clases o más. Confundir «ilegal» con «correcto» es el error que no podemos permitirnos.
- **Desgaste irregular:** una diferencia de más de 1 mm entre las 6 posiciones de la rueda, o asimetría entre los dos LED.

---

## 5. Hoja de ruta

1. `shadow/rig.py`: detección del ArUco, escala y homografía, más el diseño del soporte.
2. `shadow/measure.py`: sombra subpíxel, calibración con el TWI y mm por surco.
3. `twi_state/`: dataset automático de recortes, entrenamiento y evaluación.
4. `pipeline.py`: nuevos métodos `shadow` y `twi_class`, combinación de los dos y desgaste irregular.
5. Notebook `04_sombra_twi.ipynb` con la validación completa.

> **En resumen:** el pipeline está preparado. Con una tarde en un taller y unos 25 neumáticos medidos, podríamos dar una profundidad en mm con su error validado.
