"""Configuración central del bot.

Regla de ingeniería n.º 7: nada de sleeps ni límites mágicos dispersos por
el código. Toda constante operativa vive aquí, con su justificación, y los
valores ajustables por entorno llegan vía :class:`Settings` (``.env``).
"""

from __future__ import annotations

from functools import lru_cache

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

# ---------------------------------------------------------------------------
# Constantes operativas (justificadas una a una)
# ---------------------------------------------------------------------------

# EA retiene un 5 % del precio de venta al listar un jugador en el mercado.
# Todo margen se calcula SIEMPRE tras descontar esta comisión (regla n.º 5).
COMMISSION_RATE: float = 0.05

# Techo de búsquedas por hora. Es un límite autoimpuesto muy inferior a lo
# que la Web App tolera en uso humano: deja margen para picos y evita que
# un bucle defectuoso queme la cuenta en minutos (regla n.º 2).
SEARCHES_PER_HOUR_LIMIT: int = 900

# Techo diario de búsquedas (ventana 24 h). Acota el coste de un fallo de
# configuración durante un fin de semana completo sin supervisión.
SEARCHES_PER_24H_LIMIT: int = 4500

# Objetivos conservadores propuestos, no límites observados ni garantías de EA.
# Son más restrictivos que los máximos absolutos de 900/h y 4500/24h.
# Todavía NO se aplican: el limiter M0 no es atómico ni usa ventanas móviles.
TARGET_SEARCHES_PER_HOUR: int = 699
TARGET_SEARCHES_PER_24H: int = 2499
# Duración máxima propuesta por sesión; aún no existe enforcement persistente.
MAX_SESSION_DURATION_SECONDS: int = 5 * 60 * 60
# Intervalo propuesto para revisión de filtros; no está implementada la rotación.
FILTER_REVIEW_MIN_SEARCHES: int = 100
FILTER_REVIEW_MAX_SEARCHES: int = 150

# Separación mínima entre búsquedas consecutivas. Dos peticiones pegadas
# son indistinguibles de un scraper; 2 s imita el ritmo de un humano que
# mira resultados antes de repetir la búsqueda (regla n.º 2).
MIN_SEARCH_INTERVAL_SECONDS: float = 2.0

# Separación entre compras de la MISMA búsqueda: mínimo 1.5 s y objetivo
# aleatorio hasta 2.5 s (ver ``RateLimiter.next_buy_delay``). El jitter
# evita patrones temporales regulares, típicos de bots.
MIN_BUY_INTERVAL_SECONDS: float = 1.5
MAX_BUY_INTERVAL_SECONDS: float = 2.5

# Circuit breaker: 3 búsquedas fallidas seguidas -> parada total (regla n.º 3).
# Tres fallos bastan para distinguir un problema persistente (sesión caída,
# mercado bloqueado, cambio de formato) de un error transitorio de red.
CIRCUIT_BREAKER_FAILURE_THRESHOLD: int = 3

# Enfriamiento tras abrir el circuit breaker antes de la primera sonda
# (estado half-open). 15 min dan tiempo a que un bloqueo temporal de EA
# expire sin que el bot lo martillee reintentando.
CIRCUIT_BREAKER_COOLDOWN_SECONDS: int = 900

# Backoff para respuestas 429/512/521: entre 4 y 8 minutos, aleatorio.
# Son errores de throttling/lado servidor; reintentar antes suele agravar
# el bloqueo. El valor concreto se añade a la respuesta vía Discord.
RATE_LIMIT_BACKOFF_MIN_SECONDS: int = 240
RATE_LIMIT_BACKOFF_MAX_SECONDS: int = 480

# Intervalo previsto para el ping de sesión; la visita actual NO demuestra
# que la sesión se renueve. Falta verificar la petición real antes de activarlo.
KEEPALIVE_INTERVAL_SECONDS: int = 600

# Tope de operaciones por hora en modo live (M4). Con el presupuesto
# inicial de 20k monedas, 5 ops/h limita la velocidad de gasto ante
# cualquier comportamiento anómalo del motor de decisión.
DEFAULT_MAX_OPS_PER_HOUR: int = 5

# Presupuesto diario por defecto para el hito M4 (20.000 monedas).
# Configurable en .env; el motor lo comprueba contra el ledger ANTES
# de cada compra (reglas n.º 5 y 6).
DEFAULT_MAX_DAILY_SPEND_COINS: int = 20_000

# Tope por operación por defecto. Ninguna compra individual puede superar
# este importe aunque el margen sea excelente (regla n.º 5).
DEFAULT_MAX_PER_OPERATION_COINS: int = 5_000

# Umbral de margen mínimo tras comisión: 10 % sobre el precio de compra.
# Por debajo, el beneficio esperado no compensa el riesgo de que el precio
# de reventa estimado sea optimista (regla n.º 5).
DEFAULT_MIN_MARGIN_PCT: float = 0.10

# Subida mínima de reventa al relistar: se rebaja el precio del competidor
# más barato en 100 monedas (granularidad habitual de precios en UT).
RELIST_UNDERCUT_COINS: int = 100

# Longitud máxima del contenido de un mensaje de Discord (límite de la API
# es 2000; se deja margen para el prefijo de nivel/título).
DISCORD_MAX_CONTENT_CHARS: int = 1900

# Timeouts de red (fetch dentro de la página y webhook de Discord).
HTTP_TIMEOUT_SECONDS: float = 30.0
PAGE_LOAD_TIMEOUT_SECONDS: float = 60.0

# Heartbeat del worker: el healthcheck de Docker exige que este fichero
# tenga < 120 s de antigüedad (lo refresca un job cada minuto).
WORKER_HEARTBEAT_PATH: str = "/tmp/worker_alive"
WORKER_HEARTBEAT_MAX_AGE_SECONDS: int = 120


class ConfigurationError(RuntimeError):
    """Configuración incompleta o insegura: el bot debe parar (fail-closed)."""


class Settings(BaseSettings):
    """Ajustes leídos del entorno / ``.env``. Todo es fail-closed por defecto."""

    model_config = SettingsConfigDict(
        env_file=".env", env_file_encoding="utf-8", extra="ignore", case_sensitive=False
    )

    # --- Modo de operación -------------------------------------------------
    # LIVE=false (defecto): dry-run. Solo se registran intenciones.
    live: bool = False
    # Segundo seguro para M4: sin este ack explícito (tras completar el
    # checklist manual de docs/CHECKLIST_VERIFICACION_MANUAL.md) el
    # ejecutor se niega a comprar aunque LIVE=true.
    live_trading_acknowledged: bool = False
    environment: str = "dev"
    timezone: str = "Europe/Madrid"

    # --- Infraestructura ---------------------------------------------------
    database_url: str = "postgresql+psycopg://bot:bot@db:5432/botmonedas"
    redis_url: str = "redis://redis:6379/0"
    dashboard_token: SecretStr = SecretStr("")
    dashboard_host: str = "0.0.0.0"
    dashboard_port: int = 8000
    start_scheduler_in_api: bool = False

    # --- Navegador / sesión ------------------------------------------------
    browser_profile_dir: str = "/data/browser-profile"
    browser_headless: bool = True
    browser_enabled: bool = True
    webapp_url: str = "https://www.ea.com/es-es/ea-sports-fc/ultimate-team/web-app/"
    keepalive_interval_minutes: int = 10

    # --- Endpoints del mercado (rellenar SOLO desde captura real) ----------
    # NO se conocen de antemano para FC27: deben capturarse con mitmproxy
    # siguiendo docs/CHECKLIST_VERIFICACION_MANUAL.md. Si están vacíos, el
    # cliente se niega a operar (fail-closed) en vez de adivinar rutas.
    ut_search_path: str = ""
    ut_buy_path: str = ""
    ut_bid_path: str = ""
    ut_relist_path: str = ""

    # --- Mercado / estrategia ---------------------------------------------
    scan_interval_minutes: int = 15
    max_daily_spend_coins: int = DEFAULT_MAX_DAILY_SPEND_COINS
    max_per_operation_coins: int = DEFAULT_MAX_PER_OPERATION_COINS
    max_ops_per_hour: int = DEFAULT_MAX_OPS_PER_HOUR
    min_margin_pct: float = DEFAULT_MIN_MARGIN_PCT
    # Precio de reventa esperado usado por el motor en M3 (dry-run). Si es
    # None, el motor rechaza todo: sin estimación no hay margen que verificar.
    expected_resale_price_coins: int | None = None
    # Filtro de búsqueda por defecto del job de escaneo (M2).
    scan_min_price_coins: int = 0
    scan_max_price_coins: int = 5_000
    scan_min_rating: int = 75

    # --- Notificaciones ----------------------------------------------------
    discord_webhook_url: SecretStr = SecretStr("")

    # --- Presupuesto temporal ----------------------------------------------
    circuit_breaker_cooldown_seconds: int = CIRCUIT_BREAKER_COOLDOWN_SECONDS

    @property
    def live_trading_enabled(self) -> bool:
        """True solo si se cumplen TODAS las condiciones para comprar."""
        return self.live and self.live_trading_acknowledged

    def require_search_endpoint(self) -> str:
        """Devuelve la ruta de búsqueda o para: sin captura real no hay endpoint."""
        if not self.ut_search_path.strip():
            raise ConfigurationError(
                "UT_SEARCH_PATH no está definido. Captura el tráfico real con "
                "mitmproxy (docs/CHECKLIST_VERIFICACION_MANUAL.md) y rellena .env."
            )
        return self.ut_search_path


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Settings cacheados para el proceso (invalidar con cache_clear en tests)."""
    return Settings()


def fresh_settings(**overrides: object) -> Settings:
    """Settings nuevos con overrides; usado por tests y por el dashboard."""
    return Settings(**overrides)  # type: ignore[arg-type]


# Alias usado en type hints de firmas públicas de otros módulos.
SettingsField = Field


# Límites iniciales conservadores; no son garantías ni cuotas oficiales de EA.
class SafetySettings(BaseSettings):
    """Límites configurables para futuras operaciones, todavía no conectadas."""

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")
    # Mantiene margen bajo el techo absoluto horario.
    requests_per_hour: int = Field(default=700, gt=0, le=900)
    # Acota actividad en 24 horas; no es una cuota oficial.
    requests_per_day: int = Field(default=2500, gt=0, le=4500)
    # Separación mínima entre peticiones.
    min_request_gap_seconds: float = Field(default=2.0, ge=2.0)
    # Acota el número de pujas y compras por día móvil.
    transactions_per_day: int = Field(default=100, gt=0)
    # Limita sesiones largas sin revisión humana.
    max_session_seconds: int = Field(default=5 * 3600, gt=0)
    # Punto de revisión periódico de criterios de búsqueda.
    filter_rotation_searches: int = Field(default=120, gt=0)
    # Tres fallos consecutivos obligan a detenerse.
    breaker_failure_threshold: int = Field(default=3, gt=0)
    # Margen de recuperación ante errores temporales.
    backoff_min_seconds: int = Field(default=240, ge=240)
    # Tope de la espera aleatoria en errores temporales.
    backoff_max_seconds: int = Field(default=480, le=480, ge=240)
    # Sin evidencia de tráfico no se habilita ningún endpoint.
    ut_session_probe_path: str = ""
