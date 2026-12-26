#!/bin/sh
set -eu

: "${SIGNAL_API_BASE:?SIGNAL_API_BASE must be set to the API host or origin}"

api_base=$(printf '%s' "$SIGNAL_API_BASE" | sed 's:/*$::')
case "$api_base" in
  http://*|https://*) ;;
  *) api_base="https://$api_base" ;;
esac

# Restrict the value to URL-origin characters so it cannot inject JavaScript.
case "$api_base" in
  *[!A-Za-z0-9._:/-]*)
    echo "SIGNAL_API_BASE contains unsupported characters." >&2
    exit 1
    ;;
esac
case "$api_base" in
  http://*|https://*) ;;
  *)
    echo "SIGNAL_API_BASE must contain a valid HTTP(S) host." >&2
    exit 1
    ;;
esac

if [ -f "index.html" ]; then
  config_path="config.js"
elif [ -f "frontend/index.html" ]; then
  config_path="frontend/config.js"
else
  echo "Run this script from the frontend directory or repository root." >&2
  exit 1
fi

cat > "$config_path" <<EOF
/* Generated at build time by frontend/build.sh. */
window.SIGNAL_CONFIG = {
  apiBaseUrl: "$api_base"
};
EOF

echo "Configured SIGNAL frontend API base: $api_base"
