# Runbook de sesión: M1 pendiente

La sonda real aún no está implementada: se desconocen método, ruta, credenciales y contrato de respuesta. No hay detección real automática de 401/458/494 ni renovación confirmada; la clasificación es para respuestas inyectadas en pruebas. No existe un indicador de autenticación fiable. Sigue `CAPTURA_SESION_M1.md` antes de completar M1.

## Si observas captcha 458 o sesión caducada

1. Detén `docker compose --profile session stop browser-session`. No intentes resolver el captcha automáticamente ni reintentes el mercado.
2. Arranca `docker compose --profile manual-login up -d browser-login`; abre noVNC por túnel SSH, tal como explica el README. Resuelve el desafío o inicia sesión manualmente. Confirma visualmente la sesión.
3. Detén limpiamente `docker compose --profile manual-login stop browser-login`. Investiga el motivo antes de reiniciar. La persistencia aún debe comprobarse con la sesión real.
4. Si el estado persistente se bloqueó durante una prueba, tras resolver la incidencia resetea explícitamente los dos registros en Redis: `docker compose run --rm api python -m botmonedas.core.breaker reset-session` y `docker compose run --rm api python -m botmonedas.core.breaker reset`. Reset no verifica login y no habilita el mercado. Comprueba los logs y el estado manualmente antes de reiniciar `browser-session`.

## Locks obsoletos

No se borra automáticamente `SingletonLock`, `SingletonSocket` ni `SingletonCookie`. El `flock` del proyecto no protege de procesos externos ni demuestra que un Chromium ajeno ha muerto; eliminar primero los locks puede corromper un perfil activo. Para recuperar un perfil, sigue el procedimiento seguro de `CAPTURA_SESION_M1.md`. No borres el volumen del perfil sin copia y sin comprender la pérdida de sesión.

## Redis y seguridad

Redis persiste con AOF y `appendfsync always`, `noeviction`: si no puede escribir o se llena, las reservas fallan cerradas. No borres sus claves para recuperar capacidad en plena operación. Los servicios de sesión y API necesitan Redis para estado/breaker; navegador-login no accede a la red interna. Redis está en una red distinta de Postgres.
