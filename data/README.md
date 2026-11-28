# data/

Las fotos no se suben a git (son de clientes). Sí se suben este README y `wheels/labels/` (el ground truth).

```
data/
├── inspection_example/        # ejemplo del reto: vídeo 360°, ficha y PDF de desperfectos (carrocería)
├── wheels/
│   ├── raw_imatge/            # fotos sueltas tal cual llegan (WhatsApp, etc.); se copian a info/ a mano
│   ├── info/                  # FOTOS DE LA APP para leer el flanco
│   │   └── <captura>/<FL|FR|RL|RR>/
│   │       ├── rueda.jpg      #   rueda completa de frente  -> centroide y radios
│   │       ├── medida.jpg     #   primer plano de marca + medida (205/55R16 94V)
│   │       └── dot.jpg        #   primer plano del código DOT
│   ├── condition/             # fotos para el estado del neumático (dibujo, desgaste): otro módulo
│   ├── processed/             # salidas del pipeline: <captura>/<pos>/check.json, variantes, tira desenrollada
│   └── labels/labels.csv      # GROUND TRUTH a mano (en git)
└── cache/gemini/              # respuestas de Gemini cacheadas por hash (se puede borrar)
```

`<captura>` = id de la sesión de la app (por ejemplo, matrícula + fecha: `8958NBR_20261128`).

## Cómo etiquetar (`wheels/labels/labels.csv`)

Una fila por foto. Se abre con Excel o LibreOffice: guarda como **CSV UTF-8, separado por comas**.
El notebook `00_demo` añade una fila vacía por cada foto nueva de `raw_imatge/`, así que solo hay que rellenarla.

**Regla de oro: anota solo lo que se lee EN ESA FOTO.** Si en la foto no aparece la marca, deja `marca` vacío aunque sepas cuál es. Así se puede medir qué ha leído el modelo de cada foto. Para unir los datos del neumático entero está `neumatico_id`.

| columna | qué poner | ejemplo |
|---|---|---|
| `foto` | nombre exacto del fichero | `WhatsApp Image ... 13.27.55.jpeg` |
| `rol` | `rueda` (rueda completa), `medida` (primer plano de la medida o marca), `dot` (primer plano del DOT); `estado` o `ignorar` para fotos que no son del flanco (la demo las salta) | `medida` |
| `neumatico_id` | mismo id para todas las fotos del MISMO neumático físico | `A` |
| `foto_valida` | `si` si una persona lee el texto sin dudar; `no` si habría que repetirla | `si` |
| `motivo_no_valida` | si `no`: `desenfocada`, `oscura`, `reflejo`, `cortada`, `lejos`, `angulo`, `suciedad`, `otro` | `reflejo` |
| `rotacion` | grados en sentido **horario** para dejar el texto derecho: `0`, `90`, `180` o `270` | `270` |
| `marca` | como aparece en el neumático | `Goodyear` |
| `modelo` | nombre comercial | `EfficientGrip Performance 2` |
| `medida` | sin espacios, formato `ancho/perfilRllanta` | `205/55R16` |
| `indice_carga` | número tras la medida | `94` |
| `velocidad` | letra tras el índice | `W` |
| `dot` | código completo tal cual, con espacios entre bloques | `DOT 1A50F WX1R 2125` |
| `dot_semana`, `dot_anio` | de los 4 últimos dígitos WWYY | `21`, `2025` |
| `verificado` | `si` cuando una segunda persona lo ha revisado | `no` |
| `notas` | dudas, texto extra visible... | |

Trucos para leer bien:
- Gira la foto hasta que el texto quede derecho antes de transcribirlo. En vertical, «94W» parece «94V».
- El DOT **nunca** lleva las letras G, I, O, Q, S ni Z: si ves una O es un 0, si ves una I es un 1.
- Si un carácter es dudoso, ponlo igualmente y anótalo en `notas`.

Cuántas hacen falta: unas 30–50 fotos y **también fotos malas** (movidas, oscuras, con reflejo), que sirven para calibrar los umbrales del check. Usad las fotos originales del móvil siempre que podáis: WhatsApp las recomprime y les quita los metadatos EXIF.
