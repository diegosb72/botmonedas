# Verificación manual antes de M4 — pendiente

No hay rutas, métodos, cabeceras ni payloads de FC 27 verificados. No introduzcas credenciales en el repo. Captura únicamente el tráfico de tu propia sesión autorizada; la interceptación TLS requiere configurar mitmproxy y su certificado en un entorno de pruebas que controles. Elimina cookies, tokens, identificadores personales y cabeceras de autorización antes de compartir cualquier captura; no compartas el perfil del navegador. No captures compras reales solo para esta tarea sin comprender el gasto y los términos de EA.

Para cada acción manual en la Web App, identifica la petición asociada, guarda método, origen/ruta, parámetros y esquema del cuerpo (sin secretos), código de respuesta, esquema JSON y un ejemplo anonimizado, y anota en pantalla qué acción/resultado corresponde:

- [ ] Cargar sesión y consultar su estado: datos que permiten distinguir sesión válida, caducada y captcha sin suposiciones.
- [ ] Buscar transferencias: una búsqueda sin resultados y otra con resultados; repetir con cada filtro cambiado por separado. Identificar lista, ID de subasta y de jugador, precio BIN, puja actual, caducidad, posición y valoración, sus tipos/unidades y campos opcionales.
- [ ] Ver detalles de un anuncio y comprobar que IDs, precio y tiempo corresponden a la pantalla.
- [ ] Antes de habilitar M4, verificar manualmente compra inmediata y puja con presupuesto controlado: método, ruta, ID, importe, confirmación, estados de error y cómo reconciliar un timeout sin duplicar la operación. No ejecutar ninguna compra si no se desea gastar monedas.
- [ ] Inventario, lista de transferencias, venta y relistado: identificar ID de objeto frente a ID de subasta, precio, duración, estados y confirmaciones. Verificar comisión y granularidad de precio contra pantalla.
- [ ] Si se producen naturalmente 401, 458, 494, 429, 512 o 521, capturar esquema de respuesta y tiempo de espera indicado; no provocar bloqueos o captchas.
- [ ] Revisar con tests de fixtures reales anonimizadas, límites atómicos y persistentes, parada, reconciliación y cada regla de seguridad; obtener aprobación explícita antes de M4.
