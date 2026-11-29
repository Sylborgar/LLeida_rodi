# Guion · Desgaste de la banda (unos 3 minutos)

> Para quien lo presenta. Cada bloque dice **qué enseñar** (imagen de `docs/desgaste/img/` o página del PDF) y **qué decir**. Los tiempos son orientativos.

---

## 0 · Gancho (15 s)
**Enseñar:** la ficha de una rueda en la web, con el semáforo en naranja.

> «Esta rueda tiene 2,08 milímetros de dibujo, más o menos 0,3. Es legal, pero hay que cambiarla pronto. Os vamos a enseñar de dónde sale ese número, porque detrás no hay ningún valor inventado: hay tres métodos de medida que se contrastan entre sí.»

## 1 · El problema real (20 s)
**Enseñar:** PDF, página 1 (semáforo).

> «El mínimo legal es 1,6 mm. Lo marca un testigo que lleva todo neumático, el TWI. El problema es que no existe ningún dataset público de fotos de neumáticos con la profundidad en milímetros, y nosotros no teníamos profundímetro. Así que no podíamos entrenar una red y ya está: había que medir.»

## 2 · Primer intento: la IA genérica (35 s)
**Enseñar:** `real_overlay.jpg` y, después, `da_artefacto.jpg`.

> «Lo primero que probamos fue lo obvio: Depth Anything, un modelo abierto de profundidad, más Roboflow. Sale este mapa de calor, que queda muy bonito. Pero lo pusimos a prueba: cambiando solo la resolución, la medida variaba más de un milímetro, y el relieve crecía ×5 entre filas sin que cambiara el desgaste. Roboflow decía "normal" en una rueda de 2 mm. **Lo medimos, documentamos por qué falla y lo dejamos como apoyo.** Esa decisión es la que nos llevó a la física.»

## 3 · Método de sombras: el TWI como regla (50 s)
**Enseñar:** `sombra_principio.jpg`, después `sombra_eval.jpg`.

> «Con una linterna a un lado, la pared del surco proyecta una sombra. Sobre el TWI, que mide 1,6 mm, la sombra es más corta. Comparando las dos sombras se cancelan el ángulo de la luz y la distancia de la cámara: **el propio neumático trae su regla**. Solo hay un parámetro por calibrar, y con 5 medidas de profundímetro el error baja de 0,43 a 0,09 mm.
> Como no teníamos fotos así, escribimos un generador físico de fotos sintéticas con profundidad conocida. En 24 ruedas aleatorias: error medio de 0,28 mm y **ninguna rueda ilegal sin detectar**. Además detecta los patrones: hombro gastado, presión, *feathering* y plano de frenada.»

## 4 · Visión clásica: la silueta (40 s)
**Enseñar:** `sil_debug.jpg` (la imagen más impactante) y `sil_perfil.jpg`.

> «El tercer método no usa ninguna red. Con la rueda de pie, el borde superior se ve de perfil y cada surco es una muesca. Su altura es la profundidad real. La escala sale del ancho de sección, que **Gemini lee en el flanco**: 205 mm en un 205/55 R16. El borde se calcula con precisión subpíxel, con un ruido de 0,05 mm. En esta rueda real: 2,16, 2,19 y 2,08 mm. Con sintéticos, el error es de 0,03 mm.»

## 5 · Fusión y honestidad (25 s)
**Enseñar:** PDF, tabla “La misma rueda real, vista por cada método”.

> «Una fusión con reglas explícitas decide: el profundímetro manda, un TWI a ras significa ilegal, si los métodos coinciden se promedian y, si no, gana el más prudente. Y si el 1,6 cae dentro del margen de error, la ficha dice DUDOSO y pide confirmarlo. **Cuando el sistema no sabe, lo dice.** Por ejemplo, el método de sombras se niega a dar estado si no puede comprobar que la luz es lateral.»

## 6 · Cierre: límites y siguiente paso (15 s)
**Enseñar:** PDF, “Limitaciones”.

> «Somos honestos: con una sola rueda real, gran parte de la validación es con datos simulados. Pero el sistema está preparado: con un profundímetro de 10 € y una tarde en un taller tendríamos un error real validado. Las herramientas de captura y etiquetado ya están hechas. Todo está en el documento desplegable de la web.»

---

## Preguntas probables del jurado

| Pregunta | Respuesta corta |
|---|---|
| «¿No está todo hardcodeado?» | Cada cifra sale de un notebook que se puede volver a ejecutar (03, 04 y 05), y hay 45 tests. Podemos cambiar la foto o un parámetro en directo y ver cómo cambia el resultado. Los fallos también están documentados. |
| «¿Por qué no entrenáis una red?» | No hay ningún dataset público con mm. Entrenar con etiquetas débiles (normal/bald) no da milímetros. Hemos preferido la física, que necesita un solo parámetro calibrable. |
| «¿Los sintéticos no hacen trampa?» | Sí, son optimistas: el render usa la misma física que la medida. Por eso solo los presentamos como prueba del pipeline, y por eso en la frontera legal el sistema pide revisión. |
| «¿Dónde está Gemini?» | Lee el flanco: la medida, que da el ancho de sección y con él la escala de la silueta, y el DOT, que da la antigüedad. Si un neumático tiene 10 años o más, se recomienda sustituirlo aunque tenga dibujo. |
| «¿Y si la foto es mala?» | Devuelve `SIN_MEDIDA` con el motivo, o los mm sin estado. Nunca rompe el flujo del taller. |
| «¿Cuánto tarda?» | Silueta, menos de 1 s; sombras, 1-3 s. Todo en CPU, sin GPU. |

## Imágenes por impacto (de más a menos)
1. `sil_debug.jpg`: rueda real, silueta y muescas con los mm. Se entiende sin explicación.
2. `sombra_principio.jpg`: el dibujo del corte del surco. Es la idea clave en una imagen.
3. `sombra_eval.jpg`: valor real frente a estimado. Demuestra que se ha evaluado.
4. `real_overlay.jpg` + `da_artefacto.jpg`: “bonito pero falso”. Demuestra criterio.
5. `sombra_escenarios.jpg` / `sombra_plano.jpg`: el diagnóstico útil para el taller.
