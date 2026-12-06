#!/bin/sh
set -eu
# Evita abrir simultáneamente el mismo perfil, incluso con servicios distintos.
mkdir -p /data/browser-profile
exec 9>/data/browser-profile/.botmonedas.lock
if ! flock -n 9; then
    echo 'Perfil ocupado: detén el otro servicio de navegador antes de continuar.' >&2
    exit 1
fi
printf "%s perfil bloqueado por pid=%s modo=%s\n" "$(date -u +%Y-%m-%dT%H:%M:%SZ)" "$$" "${1:-unknown}"
if [ "${1:-}" = session ]; then
    exec python -m botmonedas.browser.session_worker
fi
if [ "${1:-}" != login ]; then
    echo 'Modo desconocido' >&2
    exit 2
fi
# Solo localhost del host publica noVNC; no hay contraseña en noVNC/VNC.
Xvfb :99 -screen 0 1280x800x24 -nolisten tcp &
xvfb_pid=$!
x11vnc -display :99 -localhost -forever -shared -nopw -rfbport 5900 -loop &
vnc_pid=$!
websockify --web /usr/share/novnc 6080 localhost:5900 &
web_pid=$!
cleanup() {
    kill "$xvfb_pid" "$vnc_pid" "$web_pid" 2>/dev/null || true
    wait || true
}
trap cleanup EXIT
trap 'kill -TERM "$browser_pid" 2>/dev/null || true' TERM INT
python -m botmonedas.browser.login_session &
browser_pid=$!
wait "$browser_pid" || wait "$browser_pid" || true
