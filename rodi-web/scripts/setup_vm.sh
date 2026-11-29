#!/usr/bin/env bash
# ============================================================
#  RODI Motor Services · Instalador para VM Ubuntu limpia
#  Ejecutar desde la raíz del repo:  sudo -E ./scripts/setup_vm.sh
#  Variables opcionales: GIT_TOKEN (API privada), GEMINI_API_KEY
# ============================================================
set -euo pipefail

REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
API_DIR="${API_DIR:-/opt/lleida_rodi}"
API_REPO="https://github.com/Sylborgar/LLeida_rodi.git"
GIT_TOKEN="${GIT_TOKEN:-}"
GEMINI_API_KEY="${GEMINI_API_KEY:-}"
WEB_DIR="/var/www/html"

banner() { echo; echo "======== $1 ========"; }

[[ $EUID -ne 0 ]] && { echo "Ejecuta con sudo: sudo -E ./scripts/setup_vm.sh"; exit 1; }

banner "1/8 Paquetes del sistema"
apt-get update -qq
DEBIAN_FRONTEND=noninteractive apt-get install -y -qq \
  apache2 libapache2-mod-php php php-mysql php-mbstring \
  mysql-server libgl1 libglib2.0-0 \
  git python3-venv python3-pip rsync curl openssl >/dev/null
systemctl enable --now apache2 mysql

banner "2/8 Base de datos (rodi_motor)"
mysql < "$REPO_DIR/sql/rodi_motor.sql"
echo "Tablas + técnico demo + usuario de app creados"

banner "3/8 Web app -> $WEB_DIR"
rsync -a --delete "$REPO_DIR/app/" "$WEB_DIR/"
find "$WEB_DIR" -type d -exec chmod 755 {} \;
find "$WEB_DIR" -type f -exec chmod 644 {} \;

banner "4/8 API LLeida_rodi -> $API_DIR"
if [ ! -d "$API_DIR" ]; then
  if [ -n "$GIT_TOKEN" ]; then
    git clone "https://oauth2:${GIT_TOKEN}@github.com/Sylborgar/LLeida_rodi.git" "$API_DIR"
    git -C "$API_DIR" remote set-url origin "$API_REPO"
  else
    echo "AVISO: clona manualmente la API privada en $API_DIR y vuelve a ejecutar el script."
    echo "  git clone $API_REPO $API_DIR"
    exit 2
  fi
fi
cd "$API_DIR"
python3 -m venv .venv
.venv/bin/pip install -q --upgrade pip
.venv/bin/pip install -q -e . httpx
# Daños de carrocería (vídeo 360°): YOLO en CPU + pesos (~85 MB en models/damage/, una vez)
.venv/bin/pip install -q --index-url https://download.pytorch.org/whl/cpu torch
.venv/bin/pip install -q -e ".[damage]"
# Estado de la banda (profundidad del dibujo: silueta + sombra/TWI): solo scipy
.venv/bin/pip install -q -e ".[estado]"
.venv/bin/python scripts/download_damage_weights.py || echo "AVISO: no se pudieron bajar los pesos de daños (el resto funciona)"

# Parche del cliente Gemini (cliente nuevo por llamada + v1beta)
cp "$REPO_DIR/patches/api/gemini.py" src/read_flanc/gemini.py

# .env con los modelos disponibles en v1beta para claves de Cloud
cp "$REPO_DIR/patches/api/env.example" .env
if [ -n "$GEMINI_API_KEY" ]; then
  sed -i "s|^GEMINI_API_KEY=.*|GEMINI_API_KEY=${GEMINI_API_KEY}|" .env
else
  echo "AVISO: edita $API_DIR/.env y pon GEMINI_API_KEY=... (la lectura IA no funciona sin ella)"
fi
chown www-data:www-data .env && chmod 640 .env
mkdir -p data models && chown -R www-data:www-data data models && chmod -R 775 data

banner "5/8 Servicio systemd (rodi-api)"
cp "$REPO_DIR/systemd/rodi-api.service" /etc/systemd/system/rodi-api.service
systemctl daemon-reload
systemctl enable --now rodi-api
sleep 6
systemctl is-active rodi-api
curl -s -o /dev/null -w "GET /guias -> HTTP %{http_code}\n" http://127.0.0.1:8000/guias || true

banner "6/8 Apache: modulos + vhosts + certificado"
a2enmod rewrite headers proxy proxy_http ssl >/dev/null
install -m 644 "$REPO_DIR/apache/rodi-ssl.conf" /etc/apache2/sites-available/rodi-ssl.conf
install -m 644 "$REPO_DIR/apache/000-default.conf" /etc/apache2/sites-enabled/000-default.conf

# Certificado autofirmado con SAN (todas las IPs del equipo)
IPS=$(hostname -I | tr ' ' '\n' | grep -E '^[0-9]+\.' | sed 's/^/IP:/' | paste -sd, -)
SAN="${IPS:+${IPS},}DNS:localhost"
openssl req -x509 -nodes -days 825 -newkey rsa:2048 \
  -keyout /etc/ssl/private/rodi.key -out /etc/ssl/certs/rodi.crt \
  -subj "/CN=rodi-motor" -addext "subjectAltName=${SAN}" 2>/dev/null
chmod 600 /etc/ssl/private/rodi.key

a2ensite rodi-ssl >/dev/null
apachectl configtest >/dev/null
systemctl reload apache2
systemctl is-active apache2

banner "7/8 Comprobaciones"
curl -sk -o /dev/null -w "login.php        -> HTTP %{http_code}\n" "https://127.0.0.1/login.php"
curl -sk -b "rodi_api=1" -o /dev/null -w "/api/guias       -> HTTP %{http_code} (403 sin cookie)\n" \
  -b "rodi_api=1" "https://127.0.0.1/api/guias"
curl -sk -o /dev/null -w "/api sin cookie  -> HTTP %{http_code} (403 esperado)\n" "https://127.0.0.1/api/guias"
php -l "$WEB_DIR/expediente.php" >/dev/null && echo "PHP OK"

banner "8/8 LISTO"
cat <<RESUMEN
Web:       https://$(hostname -I | awk '{print $1}')/login.php   (acepta el certificado autofirmado)
Login:     admin / rodi2026
MySQL app: user / asdf1234   (BD rodi_motor)
API:       systemctl status rodi-api   ·  claves en $API_DIR/.env
Healthcheck: /healthcheck.php

Recuerda: la cámara del móvil necesita HTTPS y permiso de cámara.
RESUMEN
