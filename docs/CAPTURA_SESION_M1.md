# M1: captura de sesión y prueba de persistencia (pendientes)

No hay endpoint de sesión verificado. No debemos inventar URL, método, cabeceras ni asumir que una respuesta 200 significa sesión válida. No compartas cookies, tokens, contraseñas, códigos 2FA, identificadores personales, perfil del navegador ni archivos HAR/flows sin sanear. No desactives TLS para otros usos ni publiques el proxy en Internet. Utiliza solo tu propia cuenta y ten en cuenta las condiciones de EA.

## Qué capturar

En tu entorno controlado con mitmproxy ya configurado como proxy HTTPS y su CA instalada de forma temporal y confiada en el navegador de pruebas, abre la Web App manualmente, inicia sesión y observa el tráfico al cargar. En mitmproxy filtra por los hosts reales de EA que observes; no hay un host o ruta predefinidos. Para identificar la petición candidata, compara la carga con sesión válida y la navegación tras cerrar sesión o expirar naturalmente. Si es posible, compara la actividad tras diez minutos sin provocar bloqueos ni captchas. No envíes el archivo de captura original.

Para cada petición candidata, comparte **solo**: origen y ruta sin valores personales, método, nombres de parámetros, nombres (no valores) de cabeceras requeridas, esquema de cuerpo y respuesta JSON con valores sensibles reemplazados por marcadores tipados, códigos HTTP, y una descripción de cuándo ocurre. Indica qué campo o comportamiento distingue realmente una sesión activa de una página HTML o respuesta 200 genérica. Si hay respuesta 401 o 458 que aparezca naturalmente, comparte sus códigos y estructura saneada; no intentes provocar un captcha. Indica si el servidor renueva la sesión y cómo se observa, sin compartir `Set-Cookie` ni su valor. Una captura no prueba por sí sola que una petición conserve o renueve la sesión.

El contenedor actual no tiene proxy ni CA configurados. Antes de intentar la captura debe configurarse un entorno de pruebas aislado con el proxy y la CA apropiados; no se ha validado ese montaje aquí. El certificado CA privado de mitmproxy debe permanecer secreto y retirarse del navegador después de la prueba.

## Persistencia: prueba manual con Docker

1. Sigue los pasos M1 del README, abre noVNC, inicia sesión y verifica visualmente que la Web App muestra tu cuenta.
2. Detén limpiamente `docker compose --profile manual-login stop browser-login` y vuelve a arrancar `docker compose --profile manual-login up -d browser-login`, sin borrar el volumen.
3. Abre noVNC y comprueba si sigues autenticado **sin introducir credenciales**; anota resultado y tiempo transcurrido. Para probar arranque headless, detén login, inicia `browser-session`, deténlo y vuelve a abrir login; comprueba de nuevo. No consideres el healthcheck una prueba de autenticación.
4. Si se pierde la sesión, anota si ocurrió tras cierre limpio o corte forzado, sin enviar el perfil. Las cookies de sesión pueden no sobrevivir a un cierre y el resultado depende de EA y Chromium.

## Lock de Chromium tras caída

El `flock` propio impide que dos servicios de este proyecto compartan el perfil simultáneamente; no protege frente a procesos externos que no lo respeten. **No borres automáticamente** `SingletonLock`, `SingletonSocket` o `SingletonCookie`: podrían pertenecer a un Chromium vivo fuera del contenedor, y borrarlos podría corromper el perfil. Para recuperarlo, detén ambos servicios, verifica que ningún otro contenedor o proceso usa el volumen, y haz una copia segura del perfil antes de inspeccionar y retirar únicamente los locks obsoletos. El volumen contiene secretos; no lo adjuntes ni lo publiques. Hasta automatizar una verificación segura, el fallo de arranque requiere intervención manual.
