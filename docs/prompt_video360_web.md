Necesito que integres en nuestra web de recepción (`rodi-web`: PHP + MySQL + Apache) el **análisis de daños de carrocería con vídeo 360°**. La parte de la API ya está hecha y probada en el repo `LLeida_rodi`; **no la cambies**. Si necesitas algo distinto de la API, dímelo. Antes de escribir código, lee `rodi-web/app/expediente.php`, `rodi-web/docs/INTEGRACION_API.md` y `docs/damage_360.md`, y sigue el estilo que ya tiene la web: PHP sin framework, `estilo.css` con la paleta de Rodi, Font Awesome, mobile-first y el `?v=N` en el CSS para la caché. Si algo no lo puedes deducir del código, pregúntame en vez de inventarlo.

## Qué tiene que ver el recepcionista

En `expediente.php`, una sección nueva **«Estado de la carrocería (vídeo 360°)»**, entre las ruedas y el informe:

1. **Elegir el vídeo.** Es una demo, así que lo principal es un **desplegable con los vídeos de demo que ya están en el servidor** y un botón «Analizar». Además, un botón **«Grabar vídeo 360°»** (`<input type="file" accept="video/*" capture="environment">`) que sube un vídeo nuevo. Este segundo botón no lo vamos a probar en la demo, pero tiene que estar y funcionar.
2. **Mientras analiza**: barra de progreso y la página se actualiza sola al acabar. Con un vídeo de demo ya analizado sale al instante; con uno nuevo tarda 1-2 minutos.
3. **Resultado**:
   - el **modelo 3D del coche** con las piezas dañadas coloreadas por tipo y números encima. Es un `<iframe>` con el visor que sirve la API, no hay que programar nada de 3D;
   - debajo, la **lista de daños**: número, tipo («Golpe», «Rayada», «Grieta»…), pieza («Aleta trasera derecha»…), confianza con el semáforo de las ruedas y **los fotogramas del vídeo donde se ve el daño** (miniaturas con el segundo del vídeo; al tocarlas se amplían);
   - en cada daño, una línea **«Revisado por IA (Gemini)»** con el motivo que da el juez (`judge.reason`): por ejemplo, «Se observa una línea nítida y diagonal en la pintura de la aleta trasera derecha». Es lo que da confianza al técnico, y además cuenta para el premio de Gemini;
   - un desplegable plegado **«Descartados por la IA (n)»** con los candidatos que Gemini ha rechazado (`rejected[]`: foto + motivo, p. ej. «es la junta del portón, no un daño»). Sirve para que el técnico vea que no se ha escondido nada;
   - si se toca un daño de la lista, el 3D lo selecciona, y al revés (ver «Sincronizar lista y 3D»);
   - un botón para repetir con otro vídeo.
4. **Guardar en MySQL** el resultado para el **informe final**.

## Contrato de la API (todo bajo `/api`, mismo dominio, cookie `rodi_api` como el resto)

La sesión de daños es **el código del expediente**: `EXP-0003` (`'EXP-' . sprintf('%04d', $id)`, como `$capturaExp`).

| Método y ruta | Cuerpo | Respuesta |
|---|---|---|
| `GET /api/damage/demo-videos` | — | `[{name:"elisenda", file:"elisenda.mp4", size_mb:14.1, duration_s:60.2, demo_marks:false, analyzed:true}]`. `analyzed:true` = sale al instante |
| `POST /api/damage/analyze` | multipart **`demo=elisenda`** + `session=EXP-0003` (opcional `judge=0` para desactivar el juez y `demo_marks=1`) | `{session_id, status:"done", cached:true}` al momento si ya estaba analizado; si no, `{session_id, status:"processing"}` |
| `POST /api/damage/analyze` | multipart **`video=<archivo>`** + `session=EXP-0003` | `{session_id, status:"processing"}`. El análisis va en segundo plano |
| `GET /api/damage/EXP-0003/status` | — | `{status:"none"\|"processing"\|"done"\|"error", progress:0-1, n_damages?, error?}`. Consúltalo cada 3 s mientras sea `processing` |
| `GET /api/damage/EXP-0003` | — | `damages.json` (abajo). 404 si no hay análisis |
| `GET /api/damage/viewer/?session=EXP-0003&embed=1&lang=es` | — | El visor 3D para el `<iframe>`, con colores de Rodi, en castellano y sin barra lateral |
| `GET /api/damage/results/EXP-0003/crops/<archivo>.jpg` | — | Las fotos de los daños |

Errores: 400 (falta `video` o `demo`, o `session` inválida), 404 (demo desconocida), 409 (ese expediente ya se está analizando), 415 (no es un vídeo).

`damages.json`, la parte que necesitas:

```json
{
  "session": "EXP-0003", "video": "elisenda.mp4",
  "damages": [{
    "id": 1,
    "class": "dent",  "label_es": "Golpe",
    "part": "right_quarter_panel", "part_es": "Aleta trasera derecha",
    "confidence": 0.89, "n_frames": 3, "time_s": [25.5, 26.0],
    "color": "#e4572e",
    "best_frame": "crops/dmg_001.jpg",
    "zoom_frame": "crops/dmg_001_zoom.jpg",
    "judge": {"verdict": "real", "confidence": 0.9, "model": "gemini-flash-latest",
              "reason": "Se observa una línea nítida y diagonal en la pintura…",
              "detector_class": "crack", "detector_part": "right_quarter_panel"},
    "model_confidence": 0.89,
    "shots": [
      {"image": "crops/dmg_001_v1.jpg", "time_s": 25.5, "confidence": 0.81, "best": false},
      {"image": "crops/dmg_001_v2.jpg", "time_s": 26.0, "confidence": 0.89, "best": true}
    ]
  }],
  "views": {"front": "crops/view_front.jpg", "right": "...", "back": "...", "left": "..."},
  "rejected": [{"label_es": "Grieta", "part_es": "Portón / maletero", "time_s": [25.5, 26.0],
                "image": "crops/rej_001.jpg",
                "judge": {"verdict": "rejected", "reason": "Es la junta del portón con la aleta, no un daño"}}],
  "meta": {"judge": {"enabled": true, "candidates": 7, "rejected": 4, "demo_black_marks": false}},
  "warnings": []
}
```

**El juez Gemini.** El detector YOLO propone candidatos y Gemini revisa cada uno: confirma si es un daño real y corrige el tipo y la pieza, o lo descarta. Si `judge` es `null` o `judge.verdict` es `"unjudged"` (Gemini no estaba disponible), enseña el daño con la etiqueta «sin revisar». Si un vídeo de demo lleva `marcas` en el nombre (p. ej. `micoche_marcas.mp4`, con rayadas simuladas con rotulador o cinta negra), la API le dice a Gemini que esas marcas negras cuentan como rayadas.

- Las rutas de las fotos son relativas a `/api/damage/results/EXP-0003/`.
- `best_frame` es la vista general con una elipse roja numerada y `zoom_frame` la ampliación: es el formato de `data/inspection_example/sergi.pdf`, que es el modelo de informe.
- `shots` son hasta 3 fotogramas distintos del mismo daño.
- `views` son 4 fotos generales del coche, para la portada del informe.
- Semáforo: `alta` si `confidence` ≥ 0,75, `media` si ≥ 0,5, y `baja` en el resto.
- `damages` puede venir vacío: entonces muestra «No se han detectado daños con suficiente confianza; revisa el coche a simple vista».

**Sincronizar lista y 3D.** Al tocar una fila: `iframe.contentWindow.postMessage({type:"rodi-damage-select", id}, location.origin)`. El visor manda el mismo mensaje cuando se toca un marcador en el 3D, con `id:null` si se cierra. Escúchalo con `addEventListener("message", ...)`, comprueba `e.origin === location.origin` y resalta la fila.

## Guardar para el informe (MySQL)

Ya existe la tabla `danos_carroceria` (`rodi-web/sql/003_danos_carroceria.sql`: `id_expediente, num, clase, pieza, confianza, foto`). Haz una migración **nueva**, `sql/004_...sql`, con `ALTER TABLE ... ADD COLUMN` y sin tocar la 003, para guardar también:
- `clase_codigo` y `pieza_codigo` (`class` y `part` en inglés, para filtrar);
- `segundo` (`time_s[0]`);
- `foto_zoom`;
- `fotos_json` (las rutas de `shots`).

Recuerda añadirla también a `rodi_motor.sql`. Sincroniza **en el servidor (PHP)** cuando `status` sea `done`: borra y vuelve a insertar por expediente, igual que se describe en la 003. No te fíes de lo que mande el navegador: el PHP lee `GET http://127.0.0.1:8000/damage/EXP-xxxx`, igual que `api_leer()` hace con las ruedas. Guarda las rutas relativas.

Para el PDF, las imágenes están en el disco de la API, en `/opt/lleida_rodi/data/damage/results/EXP-xxxx/crops/`, o se pueden pedir por HTTP a `http://127.0.0.1:8000/damage/results/...`. Si ya está el botón de generar informe, añade una sección «Carrocería» por daño, con la foto general, la ampliación, el tipo, la pieza y la confianza, como en `sergi.pdf`.

## Servidor (Apache, systemd, scripts)

1. **Vídeos más grandes**: el vhost tiene `LimitRequestBody 20971520` (20 MB) y un vídeo de móvil de 1 minuto pesa más. Súbelo **solo para ese endpoint** en los dos vhosts (`apache/rodi-ssl.conf` y `apache/000-default.conf`), antes del `ProxyPass`:
   ```apache
   <Location "/api/damage/analyze">
       LimitRequestBody 524288000
   </Location>
   ```
   El `timeout=120` del proxy no hace falta cambiarlo, porque el análisis va en segundo plano. En el navegador, avisa si el archivo pesa más de 500 MB antes de subirlo.
2. **systemd** (`systemd/rodi-api.service`): añade `Environment=YOLO_CONFIG_DIR=/opt/lleida_rodi/data/.ultralytics`, porque www-data no tiene HOME y ultralytics guarda ahí sus ajustes.
3. **`scripts/setup_vm.sh` y `update_vm.sh`**: instala las dependencias de daños y los pesos de los modelos (unos 85 MB, una vez):
   ```bash
   .venv/bin/pip install -q --index-url https://download.pytorch.org/whl/cpu torch
   .venv/bin/pip install -q -e ".[damage]"
   .venv/bin/python scripts/download_damage_weights.py || echo "AVISO: sin pesos de daños (el resto funciona)"
   ```
   En la comprobación final de `update_vm.sh`, añade `curl ... http://127.0.0.1:8000/damage/demo-videos`.
4. **Vídeos de demo**: no están en git (`data/` está ignorado por privacidad). Cópialos al servidor en `/opt/lleida_rodi/data/video_360/` (`angel.mp4`, `bea.mp4`, `elisenda.mp4`, `jordi.mp4`) y `/opt/lleida_rodi/data/inspection_example/sergi.mp4`, con `chown -R www-data data`. Para que en la demo salgan al instante, analízalos una vez antes de presentar: basta elegirlos una vez en el desplegable. El juez necesita `GEMINI_API_KEY` en el `.env` de la API, la misma que usa la lectura de ruedas. El vídeo de demo del coche con marcas negras va también en `data/video_360/`, con `marcas` en el nombre. **El mejor vídeo para la demo es `elisenda`**: detecta bien el golpe trasero derecho.

## Referencia

En el commit `85f8a32` hay una versión anterior de esta sección ya hecha (subida + progreso + iframe + lista). Sácala con `git show 85f8a32:rodi-web/app/expediente.php`; los estilos `.carroceria*` y `.dano-*` están en `git show 85f8a32:rodi-web/app/assets/css/estilo.css`. Puedes partir de ahí y añadir el desplegable de demo, los `shots` y el guardado en MySQL.

## Criterios de aceptación

- Cada daño enseña el motivo de Gemini, y los descartados se pueden ver en «Descartados por la IA».
- Desde un expediente: elijo `elisenda` en el desplegable, pulso «Analizar», y en pocos segundos veo el 3D con los daños coloreados y numerados y la lista con tipo, pieza, confianza y fotogramas.
- Si toco un daño de la lista, el 3D lo selecciona y enseña sus fotos; si toco un número del 3D, se resalta la fila.
- Al recargar la página sigue ahí (lo lee de la API y de MySQL); en MySQL están los daños del expediente con sus fotos.
- Un vídeo nuevo subido con «Grabar vídeo 360°» enseña el progreso y, al acabar, el mismo resultado.
- Sin la API levantada, la sección dice «Sin conexión con el servicio de análisis» y el resto del expediente funciona.
- No se rompe nada de las ruedas, del estado de la banda ni del informe.
