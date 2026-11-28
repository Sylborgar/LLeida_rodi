# LLeida_rodi · HackEPS

Lectura automática del flanco del neumático (marca, medida, índices, DOT) a partir de las fotos que hace la app de recepción.

## Arquitectura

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

## Puesta en marcha

```bash
pip install -e ".[notebook]"
cp .env.example .env          # y pon tu GEMINI_API_KEY
jupyter lab notebooks/01_preproceso_y_check.ipynb
uvicorn api.main:app --reload --app-dir src     # API
```

Sin `GEMINI_API_KEY`, el check funciona igualmente con la parte local y lo indica como aviso.

Modelos: `gemini-flash-lite-latest` para el check y `gemini-flash-latest` para la extracción. Son alias que siempre apuntan a la versión actual; se pueden fijar en `.env`.
