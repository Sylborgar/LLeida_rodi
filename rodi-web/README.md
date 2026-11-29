# 🚗 RODI Motor Services · Web de análisis de neumáticos

Web app (PHP + MySQL + Apache) para la recepción de vehículos en el taller:
**cámara con máscara en el móvil → análisis IA de los neumáticos → ficha con semáforo → informe.**

Pensada para usarse desde el **móvil del recepcionista** (HTTPS, botones grandes, alto contraste).

---

## 🧭 Arquitectura

```
📱 Móvil (Safari/Chrome, HTTPS)
   │
   ▼
Apache :443  ──► Web app PHP (/var/www/html)  ──► MySQL (rodi_motor)
   │                    │
   │ /api/*  (proxy)    │ guarda correcciones + rutas tras verificar server-side
   ▼                    ▼
API FastAPI (LLeida_rodi, :8000)  ──► Gemini (lectura del flanco)
   └── data/wheels/  (fotos y lecturas en su disco)
```

- La **web** nunca llama a Gemini: todo pasa por la API (`/api`), en el mismo dominio.
- La **API no toca MySQL**: guarda fotos/lecturas en su disco y devuelve JSON.
- El **backend PHP** verifica server-side (p. ej. `confirmado:true`) antes de guardar en MySQL.

---

## 📁 Estructura del repo

| Carpeta/fichero | Contenido |
|---|---|
| `app/` | La web: PHP + CSS + JS + logo. Se copia a `/var/www/html` |
| `sql/rodi_motor.sql` | Esquema completo de la BD `rodi_motor` + técnico demo |
| `apache/` | VirtualHosts (HTTPS con proxy `/api`, alias `/fotos-api`, no-cache, gate por cookie) |
| `systemd/rodi-api.service` | Servicio de la API FastAPI |
| `patches/api/` | `gemini.py` parcheado (cliente nuevo por llamada + v1beta) y `.env` de ejemplo |
| `scripts/setup_vm.sh` | Instalador automatizado para una VM Ubuntu limpia |
| `docs/` | Contrato de la API y decisiones técnicas |

---

## ⚡ Requisitos

- VM/servidor **Ubuntu** (probado en 26.04) con acceso root
- Apache2 + PHP + MySQL (el script los instala)
- Acceso al **repo privado de la API** (`LLeida_rodi`) y una **GEMINI_API_KEY**
  (https://aistudio.google.com/apikey — o clave de API de Google Cloud)

---

## 🚀 Instalación automática (VM Ubuntu limpia)

```bash
git clone <este-repo> rodi-web
cd rodi-web

# Opcional: token para clonar la API privada + clave de Gemini
export GIT_TOKEN="ghp_xxxx"
export GEMINI_API_KEY="AIza..."

sudo -E ./scripts/setup_vm.sh
```

El script instala paquetes, importa la BD, publica la web, configura Apache
(HTTPS autofirmado con las IPs del equipo, proxy `/api`, no-cache, gate por cookie),
clona la API, aplica el parche y deja el servicio `rodi-api` activo.

## 🔧 Instalación manual (resumen)

1. **Paquetes**: `apache2 libapache2-mod-php php php-mysql php-mbstring mysql-server
   libgl1 libglib2.0-0 git python3-venv rsync`
2. **Base de datos**: `sudo mysql < sql/rodi_motor.sql`
   (crea BD `rodi_motor`, 10 tablas, técnico demo y usuario de app (credenciales en `config_local.php`, fuera del repo))
3. **Web**: copia `app/` a `/var/www/html` (mantén `assets/`)
4. **Apache**: activa `rewrite headers proxy proxy_http ssl`; instala `apache/*.conf`
   en `sites-available`, genera certificado autofirmado (SAN con tus IPs), `a2ensite`,
   reload. Los vhosts ya incluyen: proxy `/api` (timeout 120 s), alias `/fotos-api`,
   `LimitRequestBody 20M`, no-cache en `.php` y gate por cookie `rodi_api`
   (la cookie la crea el login; sin ella, `/api` devuelve 403)
5. **API** (ver `docs/INTEGRACION_API.md`): clona `LLeida_rodi` en `/opt/lleida_rodi`,
   venv + `pip install -e . httpx`, copia `patches/api/gemini.py` sobre
   `src/read_flanc/gemini.py`, crea `.env` con `GEMINI_API_KEY=...`, instala
   `systemd/rodi-api.service`, `chown -R www-data data` y `systemctl enable --now rodi-api`

---

## 🔄 Actualizar un servidor ya instalado

```bash
sudo /opt/lleida_rodi/rodi-web/scripts/update_vm.sh
```

El script hace esto:
1. **Se para** si hay cambios locales sin subir en `/opt/lleida_rodi`, salvo el parche de Gemini, que se vuelve a aplicar después.
2. Hace `git pull` y reinstala las dependencias (`.[estado]`).
3. Antes de copiar la web enseña qué ficheros de `/var/www/html` cambiarían, **hace una copia de seguridad** en `/var/backups/` y pregunta. Copia sin `--delete`.
4. Solo aplica las migraciones SQL nuevas si se lo confirmas.
5. Reinicia `rodi-api` y comprueba `/guias` y `/estado/`.

> Si has tocado PHP directamente en `/var/www/html`, súbelo al repo **antes** de actualizar. Si no, se sobrescribe, aunque queda la copia de seguridad.

## 🔑 Credenciales demo (cámbialas)

| Dónde | Usuario | Contraseña |
|---|---|---|
| Login web | credenciales demo (cámbialas tras la demo) | hash bcrypt en la BD |
| MySQL (app) | en `config_local.php` | no está en el repo |

Técnico demo adicional en `usuarios.php` según lo que se haya creado en las pruebas.

---

## 📱 Uso (flujo del recepcionista)

1. **Login** → panel con % de validación por rueda
2. **Expediente** → datos del cliente y vehículo (o busca uno existente)
3. **Añadir rueda** → eliges posición (FL/FR/RL/RR) y **qué foto hacer primero**
   (rueda, medida, DOT, estado) con máscara roja/ámbar/verde
   - captura automática con **2 verdes seguidos** (o «Capturar igualmente»)
   - cada foto se **revisa y acepta/repite** antes de guardarse
   - linterna automática si la escena está oscura
4. **Ficha de la rueda** → semáforo por campo (verde/ámbar/rojo = nivel de la API),
   ✏️ lápiz para corregir a mano (vacío = rojo, lleno = verde, nada es obligatorio),
   comparación con la foto de origen
5. **Guardar** → correcciones en MySQL (`lectura_manual`) + % de validación
   (`ruedas_validacion`) + rutas de fotos (`Informacion`)
6. **Informe** → al generarlo se confirman las ruedas (PUT a la API) y se monta
   `Informe.jsons` con todo

---

## 🩺 Healthcheck

`https://<host>/healthcheck.php` — comprueba PHP, Apache, MySQL y tabla de estado.
Devuelve HTTP 200 (todo OK) o 500 (fallo), útil para monitoreo.

---

## 🛠️ Solución de problemas

| Síntoma | Causa habitual |
|---|---|
| La cámara no abre en el móvil | Sin HTTPS, o permiso denegado (Ajustes → Safari → Cámara → Permitir) |
| «Sin conexión con el análisis» | La API FastAPI no está levantada (`systemctl status rodi-api`) |
| «Leyendo…» nunca termina | Falta `GEMINI_API_KEY` o Gemini saturado (502 → Reintentar) |
| Popup «datos invalidos» | Versión vieja en caché (los enlaces llevan `?v=N` para forzar recarga) |
| Las fotos no aparecen en la galería | Se rellenan cuando la API guarda las fotos (ok:true) |

---

## 🔒 Notas de seguridad (demo vs producción)

- `/api` está protegido por cookie de sesión web (`rodi_api`), pero **la API no
  autentica por sí misma**: para producción, añade autenticación real en la API
  o un mTLS/red interna.
- Las contraseñas de MySQL y del técnico demo son de laboratorio: cámbialas.
- El certificado es **autofirmado** (SAN con las IPs del equipo): en producción,
  Let's Encrypt.
- `GEMINI_API_KEY` vive solo en `/opt/lleida_rodi/.env` (chmod 640, fuera del web
  root, gitignored). Nunca en este repo ni en MySQL.
