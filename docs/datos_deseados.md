# Datos que nos gustaría tener y cómo los obtendríamos

Para pasar de una estimación a una **medida validada en mm** necesitamos fotos de neumáticos con su **profundidad real medida**. No existe ningún dataset público así (ver [trabajo_futuro.md](trabajo_futuro.md)). Este documento explica qué datos querríamos, de dónde saldrían y cómo los etiquetaríamos.

---

## 1. Qué datos querríamos

Ordenados de más a menos importante.

| # | Dato | Qué aporta | Cantidad ideal |
|---|---|---|---|
| 1 | **Fotos de banda + profundidad medida con profundímetro** | La verdad de referencia en mm. Sin esto no se puede validar nada. | 20–30 neumáticos, unos 1.000 puntos medidos |
| 2 | **Recortes del TWI con su profundidad** | Entrenar el clasificador de estado del TWI (`a_ras`, `casi`, `visible`, `hundido`) | Más de 200 por clase |
| 3 | **Neumáticos muy gastados (< 2 mm)** | El caso ilegal, que es el que importa y el más raro | Al menos 5 neumáticos |
| 4 | **Variedad de marcas, dibujos y medidas** | Que el sistema generalice y no aprenda un solo dibujo | 10 o más dibujos distintos |
| 5 | **Varias posiciones por rueda** (6 TWI) | Detectar desgaste irregular alrededor de la rueda | 6 por neumático |
| 6 | **Escaneo 3D de la banda** (láser o luz estructurada) | Una verdad densa (todo el perfil, no solo puntos), para medir el error en toda la banda | 5–10 neumáticos |
| 7 | **Metadatos del vehículo**: km, presión, alineación, posición de la rueda | Explicar *por qué* se desgasta y predecir cuánto le queda | 1 registro por neumático |
| 8 | **Ficha del fabricante**: profundidad nueva, dibujo, posición de los TWI | Saber cuánto se ha gastado y no solo cuánto queda | 1 por modelo |
| 9 | **Fotos en condiciones reales**: sol, lluvia, suciedad, móviles distintos | Robustez del sistema en el uso real | Unos centenares |

---

## 2. De dónde los sacaríamos

| Fuente | Qué da | Ventajas | Inconvenientes |
|---|---|---|---|
| **Taller de neumáticos** | Neumáticos retirados con desgaste muy variado | Muchos neumáticos en una tarde, incluidos los ilegales | Hace falta un acuerdo con el taller |
| **Desguace** | Neumáticos montados y sueltos | Variedad de marcas y años | Suciedad, estado irregular |
| **Estaciones de ITV** | Medidas oficiales de profundidad | Medida ya hecha por un profesional | Protección de datos; hay que pedir permiso |
| **Flotas** (taxis, reparto, alquiler) | Las mismas ruedas fotografiadas a lo largo del tiempo, con km | Permite **seguir el desgaste** en el tiempo | Colaboración a medio plazo |
| **Fabricantes** | Fichas técnicas y escaneos 3D | Datos de máxima calidad | Difícil de conseguir |
| **Autores de estudios** (p. ej. el [estudio serbio](https://www.sciencedirect.com/science/article/abs/pii/S2950425225000325), 309 fotos medidas) | Datasets ya etiquetados | Ahorra todo el trabajo | Depende de que los quieran compartir |
| **Prueba de concepto propia** | Un neumático con desgaste simulado con plastilina a 5 niveles | Se puede hacer ya, cubre todo el rango de 0 a 7 mm | Un solo dibujo; la plastilina no imita la textura del caucho |

---

## 3. Cómo capturaríamos las fotos

El mismo protocolo para todas las fuentes, para que los datos sean comparables:

- **Soporte fijo:** el móvil perpendicular a la banda, a unos 15 cm.
- **Escala:** un marcador ArUco impreso (o una moneda de 1 €, de 23,25 mm) dentro de la foto.
- **3 fotos por posición** sin mover el móvil: luz ambiente, luz LED izquierda a unos 45° y luz LED derecha a unos 45°.
- **Marca de tiza** donde se mide, para que la foto y la medida correspondan al mismo punto.
- **Una foto del flanco** por neumático (medida, marca, modelo).

Estructura de carpetas:

```
data/wheels/dataset_taller/
  N01/            ← un neumático
    flanco.jpg
    P1/ P2/ … P6/ ← una posición de TWI
      amb.jpg  izq.jpg  der.jpg  gauge_*.jpg
  N02/
  …
```

---

## 4. Cómo lo etiquetaríamos

La idea clave es que **casi nada se etiqueta a mano**. La única medida humana es la del profundímetro, y el resto se deriva automáticamente.

| Etiqueta | Cómo se obtiene | Manual o automático |
|---|---|---|
| **Profundidad en mm por surco** | Profundímetro digital (0,01 mm). Se fotografía la pantalla y se lee la cifra de la foto. | Medida manual, lectura automática |
| **Papel de cada foto** (ambiente, izquierda, derecha, profundímetro) | Orden de captura y hora de la foto (EXIF) | Automático |
| **Posición del TWI y del surco** | El pipeline actual ya detecta surcos y TWI | Automático, con revisión |
| **Clase del TWI** | A partir de los mm: `a_ras` < 1,6 · `casi` 1,6–3 · `visible` 3–4 · `hundido` > 4 | Automático |
| **Desgaste irregular** | Diferencia de más de 1 mm entre las posiciones de la rueda, o asimetría entre las sombras izquierda y derecha | Automático |
| **Marca, modelo, medida** | Lectura del flanco | Semiautomático |
| **Casos dudosos** | Foto borrosa, cifra ilegible, TWI tapado → `needs_review` | Revisión manual |

La herramienta de revisión ya existe: [label_gauge.html](../src/analisis_stade/web/label_gauge.html) muestra la foto con los surcos detectados, permite introducir o corregir la medida y exporta a CSV.

**Formato de salida:**

- `labels.csv`: una fila por foto con `neumatico, posicion, rol, archivo, fecha`.
- `gauge.csv`: una fila por medida con `neumatico, posicion, surco, mm, clase_twi, needs_review`.

---

## 5. Control de calidad

- **Medir dos veces** cada punto y descartar los que difieran más de 0,2 mm.
- **Comprobar con el TWI:** con el profundímetro sobre el TWI, la diferencia con el fondo del surco debe ser 1,6 mm.
- **Separar por neumático** en entrenamiento y evaluación, para que el modelo nunca vea el neumático con el que se evalúa.
- **Equilibrar las clases**, buscando expresamente neumáticos muy gastados.

---

> **En resumen:** con un profundímetro de unos 10 €, un soporte con dos LED y una tarde en un taller, se puede construir el primer dataset público de profundidad de banda etiquetado en mm. Lo etiquetaríamos casi todo de forma automática a partir de la medida.
