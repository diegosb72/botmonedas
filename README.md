# botmonedas

## Estado: M1 en implementación; NO es un bot de mercado operativo

Esta entrega prepara Compose, una API de salud, persistencia inicial, migración y controles locales. **No hay conexión funcional al mercado, escaneo, compras ni reventas.** El comando del worker y el transporte de mercado están deshabilitados intencionadamente; `LIVE=true` no los habilita. Los módulos de hitos posteriores son borradores y no deben desplegarse como automatización. La automatización puede infringir los términos de EA o poner en riesgo la cuenta; compruébalos antes de continuar.

El limitador actual es un borrador de ventanas fijas, **no** cumple todavía el requisito de token bucket global atómico con límites móviles de 1 h/24 h. El breaker y el backoff aún no implementan la parada persistente exigida; el parser usa datos sintéticos y supuestos no verificados. No confiar en estos componentes para operar. El dashboard completo, su autenticación de navegador y controles fiables se desarrollarán en M6; solo `/health` y el esqueleto API se entregan en M0. Las métricas y alertas son borradores de M7. Se mantiene `LIVE=false`.

## Requisitos de despliegue

Ubuntu 24.04 con Docker Engine y Compose plugin instalados (Docker es el único requisito del host). Python 3.12, Postgres 16 y Redis van en contenedores. La imagen de navegador instala Playwright/Chromium, Xvfb y noVNC; requiere validación en tu host Docker.

1. Clona el repositorio y entra en el directorio.
2. `cp .env.example .env` y edita `POSTGRES_PASSWORD` y `DASHBOARD_TOKEN` con valores aleatorios únicos. Usa contraseña alfanumérica para Postgres, ya que se interpola en una URL. No subas `.env` ni los volúmenes privados a Git.
3. `make up` para construir y arrancar Postgres, Redis y API.
4. `make migrate` para aplicar la migración Alembic inicial.
5. Comprueba `docker compose ps` y `curl http://127.0.0.1:8000/health`. El puerto está ligado solo a localhost; para acceso remoto usa VPN o túnel SSH, no lo publiques en Internet.
6. `make test` ejecuta pytest, ruff y mypy dentro de Docker. `make logs` muestra logs; `make down` para sin borrar los volúmenes.

Backup: `make backup` crea un dump `pg_dump` en `backups/` con permisos restrictivos. Almacénalo cifrado fuera del host y verifica su restauración periódicamente; contiene datos sensibles. Para restaurar, con servicios en marcha y tras comprobar el destino: `docker compose exec -T db pg_restore -U bot -d botmonedas --clean --if-exists < backups/FICHERO.dump`. La restauración modifica la BD; ensáyala primero en una instancia aislada. El perfil de navegador también será sensible y requiere una estrategia de backup separada cuando exista M1.

## M1: sesión manual y navegación periódica (ping real pendiente)

**Recomendación:** usar túnel SSH/VPN y mantener noVNC en localhost, en lugar de publicarlo en Internet. noVNC y VNC no tienen contraseña: cualquier usuario con acceso al puerto local puede controlar el navegador y ver credenciales. No dejes el servicio abierto tras usarlo.

1. `docker compose --profile session stop browser-session` (si estuviera activo).
2. `docker compose --profile manual-login up -d --build browser-login`. El servicio reserva el volumen del perfil mediante un bloqueo exclusivo: no ejecutes simultáneamente ambos navegadores. Comprueba logs si el perfil está ocupado.
3. Desde el propio servidor abre `http://127.0.0.1:6080/vnc.html`. Desde otro equipo, primero ejecuta `ssh -L 6080:127.0.0.1:6080 usuario@servidor` y abre esa misma dirección en ese equipo. Pulsa Connect. Introduce credenciales y 2FA **solo en la Web App**, y verifica visualmente que la sesión está iniciada.
4. Cierra limpiamente con `docker compose --profile manual-login stop browser-login`; espera a que termine antes de iniciar el otro servicio. Esto preserva el volumen `browser_profile`. No se detecta ni certifica automáticamente el login.
5. `docker compose --profile session up -d --build browser-session` abre el mismo perfil en Chromium headless. Cada 10 minutos intenta una sonda, actualmente deshabilitada por falta de evidencia; no se realizan peticiones de keepalive ni se afirma autenticación. `docker compose logs -f browser-session` muestra el estado desconocido. Si se necesita volver a autenticarse, detén `browser-session` antes de repetir el paso 2.
6. Para comprobar la persistencia visualmente, detén el proceso headless y abre de nuevo el login manual. No todas las cookies de sesión necesariamente sobreviven al cierre/reinicio; confirma su comportamiento en la Web App real.

El healthcheck del proceso de sesión solo comprueba que el proceso sigue vivo, no que la sesión sea válida ni que la página funcione. El perfil contiene secretos de acceso: protege el host y los backups. Esta versión no implementa scanner ni compras; los módulos de mercado siguen bloqueados. El acceso automatizado podría contravenir las condiciones de EA.

## Mapa de hitos

- **M0**: esqueleto de infraestructura y CI local (actual).
- **M1**: login manual noVNC, perfil persistente y keepalive; pendiente de validación en Docker y con la Web App real.
- **M2**: scanner de solo lectura y almacenamiento, pendiente de captura real.
- **M3**: decisiones y reporte dry-run.
- **M4**: compra real limitada, solo tras verificación manual y aprobación explícita.
- **M5**: reventa; **M6**: dashboard; **M7**: métricas, alertas y runbook.

Las rutas y estructuras reales de FC 27 son desconocidas. No rellenes los `UT_*` con conjeturas. Consulta `docs/CHECKLIST_VERIFICACION_MANUAL.md`. Las pruebas de parser actuales usan un ejemplo artificial, **no** tráfico real; se sustituirá o complementará con capturas anonimizadas y autorizadas.

## Diagnóstico

- API sin respuesta: `docker compose ps`, `make logs`; verifica puerto 8000 y salud de Postgres/Redis.
- `/ready` responde 503: ejecuta `make migrate` y revisa credenciales y BD; no expongas detalles a Internet.
- 401 del mercado: sesión inválida; parar y volver a iniciar sesión manualmente (M1 pendiente).
- 458: captcha; parar y resolver manualmente, nunca automatizar su resolución.
- 494: mercado bloqueado; parar y revisar manualmente, no insistir.
- 429/512/521: parar y aplicar backoff de 4–8 minutos cuando esté implementado; no reintentar desde este esqueleto.
- Cambio de formato/campo ausente: parar; preservar captura anonimizada y revisar parser. No inventar valores.

Para capturar la petición de estado sin divulgar secretos y probar la persistencia, consulta [CAPTURA_SESION_M1.md](docs/CAPTURA_SESION_M1.md). La limpieza automática de locks de Chromium no está habilitada porque `flock` no demuestra que no haya procesos externos vivos.

### Endurecimiento M1 en curso

Se ha añadido un limitador Redis experimental de ventana deslizante y un breaker persistente; **no están conectados al cliente de mercado**. El proceso de sesión utiliza una sonda inyectable, actualmente sin implementación real: no visita periódicamente la página ni afirma autenticación. El estado de sesión y el breaker requieren Redis; ver [runbook de sesión](docs/RUNBOOK_SESION.md). Los objetivos configurables son 700/h, 2500/24h, gap 2 s y 100 transacciones/24h, con límite de sesión de 5 h y revisión de filtros cada 120 búsquedas; no implican garantías de EA ni están todavía aplicados a un scanner. La captura y la validación de cookies siguen pendientes. En el equipo de desarrollo no se ha podido ejecutar Docker Compose; verificar el despliegue antes de usarlo.
