# Servidor MCP (solo lectura)

Expone tu portafolio y Quant Lab a clientes MCP (Claude Code, Codex) por `stdio`. **No puede comprar, vender ni mover fondos.**

## Herramientas

| Tool | Scope | Qué devuelve |
|---|---|---|
| `portfolio_summary` | `portfolio:read` | Totales por moneda, MXN de referencia, XIRR si es evaluable, procedencia de precios |
| `list_positions` | `portfolio:read` | Posiciones con precio, proveedor y antigüedad |
| `portfolio_results` | `portfolio:read` | Lo metido y lo ganado, en total y por emisora, frente al mismo dinero en el S&P 500; exige una credencial con todas tus cuentas |
| `portfolio_exposure` | `portfolio:read` | Peso por emisora, sector (agrupación propia), clase y moneda |
| `get_transactions` | `transactions:read` | Movimientos en un periodo (máx. 366 días, 200 filas) |
| `get_cash_movements` | `transactions:read` | Dividendos, retenciones, depósitos y retiros del libro, uno por uno (máx. 366 días, 200 filas) |
| `tax_year_summary` | `tax:read` | Ventas y dividendos de un ejercicio con pendientes y pesos de referencia; no calcula impuestos |
| `calculate_cagr` | `calculators:run` | CAGR histórico/proyectado, retorno real, FX, TWR y dividendos (solo cálculo; no lee tu cartera) |
| `calculate_target_buy_price` | `calculators:run` | Precio máximo de compra por rentabilidad objetivo y margen de seguridad |
| `portfolio_risk` | `portfolio:read` | Volatilidad, caída máxima y correlaciones históricas de las cuentas autorizadas (ventana de 60 a 1830 días) |
| `simulate_portfolio` | `portfolio:read` | Shocks deterministas sobre las cuentas autorizadas (no es una predicción; no modifica nada) |
| `screen_undervalued_stocks` | `research:read` | Screener por reglas sobre fundamentales cargados, con evidencia por dimensión; no guarda la corrida ni lee tu cartera |
| `technical_analysis` | `research:read` | Indicadores y señales auditables de una emisora con historial guardado, con antigüedad del dato |
| `analyze_stock` | `research:read` | Precio, rango de 52 semanas, tendencia, rendimiento, múltiplos frente a parecidas, resultados anuales y tu última valuación de una emisora; no dice si la tienes |
| `calculate_fair_value` | `research:read` | Fair Value con los supuestos que se envíen (DCF, bancos, dividendos o múltiplos); no guarda la valuación |
| `quant_lab_overview` | `quant:read` | Factores, modelos, universo y criterios de Quant Lab; intentos del último año y el t que se exigiría al siguiente |
| `list_quant_experiments` | `quant:read` | Tus experimentos guardados con veredicto, candidato, Rank IC e intentos (máx. 50) |
| `get_quant_experiment` | `quant:read` | Un experimento: configuración, periodos, métricas por modelo, backtest con costos y motivos del veredicto |

Cada credencial tiene scopes y **cuentas** explícitos; el servidor solo ve esas cuentas.

Un precio que viene de un reporte del broker sale como `PRECIO_REGISTRADO` en `analyze_stock` y `calculate_fair_value`: su origen diría que
la emisora está en tu cartera.

Las herramientas de Quant Lab **no entrenan ni verifican nada**: cada experimento cuenta como intento y endurece la corrección
estadística, así que lanzarlo es decisión tuya, en la app. Las cifras van a 6 decimales. No entregan las curvas diarias ni los
puntajes por emisora, que podrían leerse como recomendaciones. Los experimentos son del dueño de la clave, no de una cuenta.
Una clave creada antes no tiene `quant:read`: hay que crear otra.

Para una cuenta GBM autorizada con un reporte, el resumen y las posiciones usan la última fotografía GBM con su fecha. El historial incluye las operaciones documentadas en PDF cubiertas por una apertura, identificadas como históricas y sin sumarlas al libro. Si se autorizan varias cuentas y alguna tiene reporte GBM, el resumen falla explícitamente hasta que se autorice una sola cuenta, para no mezclar fuentes. El efectivo con evidencias discrepantes se muestra como no disponible.

## Crear, ver y revocar una clave

Desde la app: «Ajustes» → «Claves MCP» (pide tu contraseña y muestra la clave una sola vez). Por comandos:

```bash
cd apps/backend
.venv/Scripts/python manage.py create_mcp_key --user guslv --name "Claude Code" --scopes portfolio:read --accounts "GBM Trading USA" --days 90
.venv/Scripts/python manage.py list_mcp_keys
.venv/Scripts/python manage.py revoke_mcp_key <id>
```

La clave (`asi_…`) se muestra **una sola vez**; solo se guarda su hash. La revocación y la expiración
surten efecto en la siguiente llamada. Hay un límite de 60 llamadas por minuto y cada llamada se audita
(`McpAuditLog`: herramienta, estado y parámetros; nunca claves ni resultados).

## Conectarlo a Claude Code

La clave va en una variable de entorno, no en archivos del repositorio:

```bash
claude mcp add asi --env ASI_MCP_KEY=asi_TU_CLAVE -- apps/backend/.venv/Scripts/python apps/mcp_server/server.py
```

El cliente guarda la clave en su propia configuración (fuera del repositorio), así que protege ese archivo.

## Conectarlo a Codex

Con la ruta absoluta del proyecto, porque Codex puede abrirse desde otra carpeta:

```bash
codex mcp add asi --env ASI_MCP_KEY=asi_TU_CLAVE -- C:/ruta/ai-stock-intelligence/apps/backend/.venv/Scripts/python.exe C:/ruta/ai-stock-intelligence/apps/mcp_server/server.py
```

Comprobado el 24 de diciembre de 2026 con Claude Code y con Codex CLI 0.171.0, con una copia de la base: Claude Code conecta y
Codex lista las 14 herramientas. No se probó una conversación con ninguno de los dos modelos.

## Privacidad

Lo que devuelva una herramienta lo procesa el proveedor del cliente (Claude, ChatGPT…). Concede solo los
scopes y cuentas que quieras exponer. Los precios no son tiempo real; las respuestas indican su fuente y antigüedad.

## Pruebas

`pytest apps/backend/modules/mcp_access` incluye una prueba de integración real que lanza este servidor por
stdio con una base temporal y lo usa con el cliente oficial del SDK.
