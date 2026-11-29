#!/usr/bin/env bash
# ============================================================
#  RODI Motor Services · Actualizar un servidor YA instalado (no reinstala nada)
#  Ejecutar:  sudo /opt/lleida_rodi/rodi-web/scripts/update_vm.sh
#
#  1. Comprueba que no hay cambios locales sin subir (si los hay, PARA: súbelos antes)
#  2. git pull de la API (/opt/lleida_rodi) y re-aplica el parche de Gemini
#  3. Dependencias nuevas (.[estado]) y carpetas de datos
#  4. Web: enseña qué ficheros cambiarían en /var/www/html, hace copia de seguridad y pregunta
#  5. Migraciones SQL nuevas (solo las que pidas; CREATE TABLE IF NOT EXISTS)
#  6. Reinicia rodi-api y comprueba
# ============================================================
set -euo pipefail

API_DIR="${API_DIR:-/opt/lleida_rodi}"
WEB_DIR="${WEB_DIR:-/var/www/html}"
REPO_WEB="$API_DIR/rodi-web"
PATCH="$REPO_WEB/patches/api/gemini.py"
banner() { echo; echo "======== $1 ========"; }
preguntar() { read -r -p "$1 [s/N] " r; [[ "$r" =~ ^[sSyY]$ ]]; }

[[ $EUID -ne 0 ]] && { echo "Ejecuta con sudo"; exit 1; }
cd "$API_DIR"
GIT="git -c safe.directory=$API_DIR"

banner "1/6 Cambios locales en $API_DIR"
# el gemini.py parcheado es esperado (se vuelve a copiar después); cualquier otro cambio, no
$GIT checkout -- src/read_flanc/gemini.py 2>/dev/null || true
CAMBIOS=$($GIT status --porcelain --untracked-files=no)
if [ -n "$CAMBIOS" ]; then
  echo "Hay cambios locales sin subir:"; echo "$CAMBIOS"
  echo "Haz commit + push de esos cambios (o guárdalos) y vuelve a ejecutar. No se ha tocado nada."
  cp "$PATCH" src/read_flanc/gemini.py
  exit 3
fi

banner "2/6 git pull"
ANTES=$($GIT rev-parse HEAD)
$GIT pull --ff-only
DESPUES=$($GIT rev-parse HEAD)
cp "$PATCH" src/read_flanc/gemini.py
$GIT log --oneline "$ANTES..$DESPUES" || true

banner "3/6 Dependencias y datos"
.venv/bin/pip install -q -e . -e ".[estado]"
# mapa de calor con IA (Depth Anything V2): torch CPU (si no está) + transformers; si falla, el resto sigue
.venv/bin/python -c "import torch" 2>/dev/null || .venv/bin/pip install -q --index-url https://download.pytorch.org/whl/cpu torch   || echo "AVISO: no se pudo instalar torch (el mapa con IA no estará disponible)"
.venv/bin/pip install -q -e ".[mapa]" || echo "AVISO: no se pudo instalar transformers (el mapa con IA no estará disponible)"
mkdir -p data/.hf
mkdir -p data/wheels/info data/wheels/processed data/wheels/labels data/stade
chown -R www-data:www-data data && chmod -R 775 data

banner "4/6 Web ($WEB_DIR)"
echo "Ficheros que cambiarían (rsync --dry-run, sin borrar nada):"
rsync -rcni "$REPO_WEB/app/" "$WEB_DIR/" | grep -v '^\.' || echo "(ninguno)"
if preguntar "¿Copiar la web nueva? (antes se guarda una copia de seguridad)"; then
  BK="/var/backups/rodi-web-$(date +%Y%m%d-%H%M%S).tar.gz"
  mkdir -p /var/backups && tar -czf "$BK" -C "$WEB_DIR" .
  echo "Copia de seguridad: $BK"
  rsync -a "$REPO_WEB/app/" "$WEB_DIR/"     # sin --delete: no borra ficheros que solo estén en el servidor
  find "$WEB_DIR" -type d -exec chmod 755 {} \; ; find "$WEB_DIR" -type f -exec chmod 644 {} \;
else
  echo "Web sin tocar."
fi

banner "5/6 Migraciones SQL"
NUEVAS=$($GIT diff --name-only "$ANTES" "$DESPUES" -- 'rodi-web/sql/0*.sql' || true)
if [ -n "$NUEVAS" ]; then
  echo "Migraciones nuevas en este pull:"; echo "$NUEVAS"
  if preguntar "¿Aplicarlas a rodi_motor? (usan CREATE TABLE IF NOT EXISTS)"; then
    for f in $NUEVAS; do echo "-> $f"; mysql < "$f"; done
  fi
else
  echo "Ninguna migración nueva (este pull no toca MySQL)."
fi

banner "6/6 Reiniciar y comprobar"
systemctl restart rodi-api
sleep 5
systemctl is-active rodi-api
curl -s -o /dev/null -w "GET /guias          -> HTTP %{http_code}\n" http://127.0.0.1:8000/guias
curl -s -o /dev/null -w "GET /estado/         -> HTTP %{http_code}\n" http://127.0.0.1:8000/estado/
echo "Si algo falla: journalctl -u rodi-api -n 80 --no-pager"
