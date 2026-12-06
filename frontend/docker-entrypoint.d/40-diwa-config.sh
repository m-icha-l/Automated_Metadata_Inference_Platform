#!/bin/sh
set -eu

escape_js() {
  printf '%s' "$1" | sed 's/\\/\\\\/g; s/"/\\"/g'
}

API_URL="$(escape_js "${VITE_API_BASE_URL:-}")"
RETURN_URL="$(escape_js "${VITE_PORTAL_RETURN_URL:-}")"

cat <<EOF >/usr/share/nginx/html/config.js
window.__DIWA_CONFIG__ = {
  apiBaseUrl: "${API_URL}",
  portalReturnUrl: "${RETURN_URL}"
};
EOF
