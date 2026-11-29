#!/usr/bin/env bash
# Verificaciones rápidas del repo antes de subir a GitHub
set -e
cd "$(dirname "$0")/.."

echo "=== Ficheros del repo ==="
find . -type f -not -path './.git/*' | sort

echo ""
echo "=== Comprobaciones ==="
fail=0
for f in README.md .gitignore scripts/setup_vm.sh sql/rodi_motor.sql apache/rodi-ssl.conf \
         apache/000-default.conf systemd/rodi-api.service patches/api/gemini.py \
         app/login.php app/panel.php app/expediente.php app/ficha_rueda.php \
         app/camara_ruedas.php app/conexion.php app/registrar_foto.php \
         app/guardar_correccion.php app/estado_lecturas.php app/assets/img/logo_rodi.png; do
  [ -f "$f" ] && echo "OK  $f" || { echo "FALTA $f"; fail=1; }
done

# Sin secretos en el repo
if grep -rIn "GEMINI_API_KEY=[A-Za-z0-9]" --exclude-dir=.git . | grep -v 'GEMINI_API_KEY=$' | grep -vE 'env\.example|README|INTEGRACION|setup_vm'; then
  echo "ALERTA: posible clave en el repo"; fail=1
fi
if grep -rIn "github_pat\|ghp_" --exclude-dir=.git . ; then
  echo "ALERTA: token de GitHub en el repo"; fail=1
fi

[ $fail -eq 0 ] && echo "=== REPO LISTO PARA SUBIR ===" || { echo "=== CORRIGE LO ANTERIOR ==="; exit 1; }
