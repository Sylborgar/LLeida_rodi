# Backend · Tecnologías

Dos capas que trabajan juntas:

1. **API de IA** (FastAPI): análisis de fotos y vídeo, lecturas del neumático, desgaste de la banda y daños de carrocería.
2. **Backend web** (PHP + MySQL + Apache): usuarios, expedientes, correcciones del técnico e informes PDF.

```
Web PHP ──HTTP interno (127.0.0.1:8000)──► API FastAPI ──► Gemini / modelos locales
   │                                            │
   └── MySQL (rodi_motor)                       └── data/wheels/ (fotos y JSON en disco)
```

Reglas de convivencia: la web **nunca** llama a Gemini y la API **nunca** toca MySQL.

---

## 1. API de IA (FastAPI)

### Stack

| Tecnología | Versión/uso | Para qué |
|---|---|---|
| Python | venv en `.venv` (Ubuntu 24.04) | Runtime de todo el análisis |
| FastAPI + Uvicorn | 2 workers, `--app-dir src` | API HTTP; servida por `systemd` (`rodi-api.service`) |
| OpenCV (`cv2`) | — | Nitidez/exposición, geometría (Hough), silueta de la corona, sombra/TWI, mapas de calor |
| NumPy / SciPy | — | Perfiles, `find_peaks` de muescas, ajustes robustos (`polyfit` con pesos) |
| Google Gemini API | check + extracción | OCR del flanco con *structured output* y doble lectura (original + `clahe_limpio`) |
| Ultralytics YOLO26-seg | CPU | Daños (6 clases CarDD), piezas (33 clases), coche (COCO) en el vídeo 360° |
| Transformers + PyTorch (CPU) | Depth Anything V2 **Small** | Mapa IA de profundidad de la banda |
| httpx | — | Cliente HTTP interno (llamadas a Gemini) |
| Tesseract-like OCR local | opcional | Solo en el notebook de comparación (en producción se usa Gemini) |

Los modelos de Gemini se fijan en `.env` (`GEMINI_MODEL_CHECK`, `GEMINI_MODEL_EXTRACT`); la clave vive solo en `/opt/lleida_rodi/.env` con `chmod 640` (propietario root, grupo `www-data`). **Nunca** en el repo ni en MySQL.

### Endpoints principales

| Endpoint | Método | Qué hace |
|---|---|---|
| `/guias` | GET | Máscaras/guías de cámara por rol (`rueda`, `medida`, `dot`, `estado`) |
| `/precheck/{rol}` | POST | Validación en vivo de fotogramas (nitidez, exposición, encuadre); ~10-50 ms, sin Gemini |
| `/capturas/{c}/ruedas/{pos}/fotos/{rol}` | POST | Subida de fotos (`rueda`, `medida`, `dot`, `estado`, `linterna`) |
| `/capturas/{c}/ruedas/{pos}/check` | GET | Estado de las fotos: faltan / listas |
| `/capturas/{c}/ruedas/{pos}/lectura` | GET/POST | Lectura del flanco con `campos`, `confianza`, `nivel`, `needs_review`; PUT para corregir |
| `/capturas/{c}/ruedas/{pos}/check` | GET | Lanzamiento del análisis si ya están todas las fotos |
| `/estado/{c}` | GET | Resumen de las 4 ruedas: `min_mm`, `status`, `legal`, `cambiar`, recomendación |
| `/estado/{c}/{pos}` | GET | Ficha completa de la banda: fusión, conclusión, imágenes disponibles |
| `/estado/{c}/{pos}/silueta` | POST | Re-análisis de la silueta clásica (+ regenera heatmap/recorte) |
| `/estado/{c}/{pos}/sombra` | POST | Análisis de sombra con linterna (TWI) |
| `/estado/{c}/{pos}/mapa_ia` | POST | Mapa IA de profundidad (Depth Anything) |
| `/estado/{c}/{pos}/profundimetro` | POST | Medida manual del profundímetro (calibra los métodos) |
| `/estado/{c}/{pos}/confirmar` | POST | Confirmación final del técnico |
| `/estado/{c}/{pos}/img/{tipo}` | GET | Imágenes procesadas (`silueta`, `heatmap`, `recorte`, `mapa_ia`, `sombra`) |
| `/damage/analyze` + `/damage/*` | POST/GET | Vídeo 360° → daños por pieza + visor 3D (three.js, sin CDN) |
| `/healthz` | GET | Healthcheck |

### Datos

Todo el estado de análisis vive en disco (no en MySQL), bajo `data/wheels/`:

```
data/wheels/info/<EXP-XXXX>/<pos>/        fotos originales (rueda.jpg, medida.jpg, dot.jpg, estado.jpg, estado_linterna.jpg)
data/wheels/processed/<EXP-XXXX>/<pos>/   estado.json (silueta+sombra+fusión), lectura.json,
                                          estado_silueta.png, estado_heatmap.png, estado_recorte.png, mapa_ia/
```

El detalle matemático de los tres métodos de desgaste (silueta clásica, sombra/TWI y mapa IA) con métricas y comparativas: [`desgaste/informe_desgaste_banda.pdf`](desgaste/informe_desgaste_banda.pdf).

---

## 2. Backend web (PHP + MySQL + Apache)

### Stack

| Tecnología | Versión/uso | Para qué |
|---|---|---|
| PHP | 8.5.4 (mod_php) | Toda la lógica de la web; sin frameworks |
| MySQL 8 | BD `rodi_motor` | Usuarios, expedientes, clientes, correcciones, informes |
| Apache 2.4 | HTTPS (cert autofirmado SAN IPs) | TLS, proxy `/api/*` → `:8000`, estáticos, gate por cookie |
| GD | extensión PHP | Reducción/aplanado de imágenes antes de incrustarlas en el PDF |
| tFPDF 1.34 + `ttfonts.php` | en `app/` | Generación del informe PDF corporativo con TTF y UTF-8 |

### Seguridad

- **Sesiones PHP** con `tecnico_id`; contraseña con **bcrypt** (`password_hash`).
- **CSRF**: token de sesión en formularios y cabecera `X-CSRF` en las llamadas JSON.
- **Consultas preparadas** (mysqli) en todas las queries.
- **Cookie gate de Apache** (`rodi_api=1`, HttpOnly, se crea al loguear): sin ella, `/api/*` y `/fotos-api/*` responden 403 aunque se sepa la URL.
- Páginas PHP servidas con `Cache-Control: no-store` (nada de datos viejos en el móvil).
- El directorio `informes/` tiene `Require all denied`: los PDF solo se sirven vía `informe_accion.php` autenticado.

### Tablas de MySQL (`rodi_motor`)

| Tabla | Contenido |
|---|---|
| `tecnico` | Usuarios del taller (rol `admin`/`tecnico`, hash bcrypt) |
| `clientes` | Nombre, apellidos, correo, modelo y matrícula del coche |
| `expediente` | `EXP-XXXX` por vehículo: cliente, matrícula, estado (`abierto`/`en_analisis`/`completado`) |
| `informacion` | Fotos generales del expediente (coche entero, vídeo 360) |
| `foto_rueda` | Fotos por rueda: captura, posición (FL/FR/RL/RR), rol, `ok`, `forzada` |
| `lectura_manual` | Correcciones del técnico campo a campo (prioridad sobre la IA) |
| `ruedas_validacion` | % de campos validados por rueda (verde en la ficha) |
| `danos_carroceria` | Daños del vídeo 360: clase, pieza, confianza, foto |
| `informe` | Historial de informes generados (`jsons`: archivo, fecha, técnico) |
| `estado` | Reservada para confirmaciones de la banda |

### Generación del informe PDF

`informe_pdf.php` + `informe_accion.php`:

1. PHP reúne: expediente y cliente (MySQL), lectura del flanco (API), correcciones manuales (MySQL), estado de la banda (API `/estado/...`) y fotos (disco `data/wheels/`, legible por `www-data`).
2. Las imágenes se reducen y aplanan con **GD** (JPEG temporales) para que el PDF pese ~160 KB.
3. `tFPDF` compone el informe con **Fira Sans Condensed** (TTF en `assets/fonts/`, fallback DejaVu): cabecera corporativa con logo, datos del cliente y vehículo, tabla resumen con semáforo, análisis por rueda con fotos y confianzas, estado de la banda con conclusión, visión clásica, recorte ampliado, mapa de calor y gráfica de muescas, daños de carrocería y firma.
4. El PDF se guarda en `informes/EXP-XXXX-informe.pdf` y se registra en la tabla `informe`.
5. `informe_accion.php` atiende las tres acciones: `generar` (crea y redirige), `ver` (`Content-Disposition: inline`) y `descargar` (`attachment`).

Ver más del despliegue web: [`../../rodi-web/README.md`](../../rodi-web/README.md) · contrato web↔API: [`integracion_web.md`](integracion_web.md).
