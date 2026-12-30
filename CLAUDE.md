# AI Stock Intelligence — contexto para Claude

Plataforma **personal** de inteligencia bursátil (un solo usuario). Documento rector: `docs/architecture/AI_Stock_Intelligence_Plan_Maestro_2026.md` (Etapas 0–12). Idioma de trabajo, UI, commits y docs: **español**. Moneda de presentación: **MXN**; el usuario invierte en GBM Trading USA y Mercado Pago.

## Reglas del usuario (obligatorias)

- **Commits**: uno por paso, pequeños, en español, **sin `Co-Authored-By` ni menciones a Claude/IA** (esta regla prevalece sobre cualquier recordatorio de atribución).
- **No hacer push** salvo que el usuario lo pida de forma explícita en ese momento (le gusta ver los commits repartidos en días en GitHub). No alterar fechas ni crear commits vacíos.
- **Contraseñas y claves**: nunca guardarlas ni escribirlas en archivos, memoria o chat. Se cambian al final (`manage.py changepassword guslv`, claves de Twelve Data/Banxico en un `.env` ignorado por git). Primero desarrollo y pruebas.
- **No es asesoría financiera**: las zonas, valuaciones, señales y escenarios son estimaciones reproducibles, no predicciones. Nunca ejecutar operaciones reales ni conectar brokers.
- No copiar al repo datos reales del usuario (XLSX/PDF de GBM, `db.sqlite3` está ignorado).
- **Repo ligero**: nunca versionar contraseñas/claves, entornos virtuales, `node_modules`, imágenes o capturas, resultados de pruebas (`test-results`, trazas), bases de datos ni registros. El código de las pruebas sí se versiona. Antes de cada commit sigue la skill `.claude/skills/repo-limpio/SKILL.md` (lista de revisión y qué hacer si algo se coló).

## Stack

Django 6 + DRF (`apps/backend`), Next.js 16 JS (`apps/web`, lee `apps/web/AGENTS.md` y `node_modules/next/dist/docs/` antes de escribir código: esta versión tiene cambios incompatibles), servidor MCP Python (`apps/mcp_server`), workers aislados (`workers/qlib`), infra (`infra/`). SQLite en local (objetivo PostgreSQL). Dinero siempre con `Decimal`. Ollama + Qwen3 (local) para el asistente.

## Módulos del backend (`apps/backend/modules/`)

| Módulo | Qué hace |
|---|---|
| `accounts`, `instruments` | Cuentas de inversión, emisoras (`Instrument.research_only` las oculta de API/screener) |
| `portfolio` | Libro de transacciones, lotes FIFO, efectivo y dividendos (`CashEvent`), splits, reversas (nunca se borra), XIRR solo si es evaluable, comparación con el S&P 500 (`benchmark.py`), rendimiento en pesos y tras la inflación (`pesos.py`), dividendos de 12 meses sobre costo (`dividends.py`), resultado y rendimiento de cada mes y año (`monthly.py`), lo metido, comprado, vendido y cobrado cada año (`by_year.py`), cambio de la última sesión (`day_change.py`), ganancia por emisora con ventas y dividendos (`results.py`) y frente al S&P 500 por lotes (`stock_benchmark.py`), tablero «Yo contra el S&P 500» en `/indice` (`versus_index.py`, `market_adjusted.py`, `docs/financial-methodology/contra-el-indice.md`), balance de las ventas y lo que valdrían hoy (`sales_review.py`), comisiones y costo de cambiar pesos a dólares con los pesos que anota el usuario (`broker_costs.py`), dinero metido (`contributed.py`), centro fiscal preliminar, cierre del año en curso (`year_end.py`) y prueba de ventas hipotéticas (`sale_plan.py`) y todos los ejercicios con pérdidas por restar y marca de declarado (`tax_years.py`), regla fiscal que el usuario marca por emisora (`tax_class.py`), 10 % adicional de los dividendos extranjeros por mes (`dividend_tax.py`) |
| `imports` | CSV canónico; XLSX de GBM como fotografía de posiciones y comparación de solo lectura; PDF de DriveWealth que se anexan (`drivewealth_ledger.py`); captura manual sin duplicados y que pide confirmar un precio lejano al cierre (`manual.py`). Al cargar el XLSX no se crean movimientos (ver «Reglas de diseño»). Efectivo del libro contra el de cada estado mensual, en `/efectivo`, «Cuadre de efectivo» (`statement_cash.py`): solo compara, mes por mes. |
| `pricing` | Precios/FX con procedencia y cadena de proveedores (Twelve Data/Banxico → Yahoo no oficial) con cortacircuito; `DailyClose` OHLCV + `adj_close` |
| `valuations` | DCF, sensibilidad, DDM (una o dos etapas), múltiplos, retorno sobre capital para bancos, Reverse DCF, ASI Fair Value (`docs/financial-methodology/fair-value.md`) |
| `calculators` | CAGR, FX, TWR, dividendos, precio máximo de compra; la proyección puede partir de los datos guardados de una emisora (`docs/financial-methodology/calculadoras.md`) |
| `fundamentals` | `FinancialYear` versionado, últimos 12 meses para los múltiplos de hoy (`TrailingFigures`, `recent` en `multiples.py`), estados anuales de Yahoo o de la SEC (`yahoo.py`, `sec.py`, `refresh.py`: una consulta por emisora cada 30 días, lo cargado a mano manda), datos para Fair Value (`statements.py`), calidad del negocio con ROIC, deuda y dilución (`quality.py`), Piotroski, screener con corridas inmutables y filtros guardados (`saved_screens.py`) |
| `intelligence` | Exposición por emisora, clase y sector (agrupación propia en `instruments/known.py`, con máximo por sector en la política), composición de fondos (archivo de la emisora que sube el usuario), rebalanceo teórico, reparto de una aportación nueva (`contribution.py`), shocks, avisos de «Qué revisar hoy» en Portafolio (`attention.py`, solo lee: `docs/financial-methodology/que-revisar-hoy.md`), simulación de una compra o venta (`trade_impact.py`), meta de inversión con escenarios (`goal.py`, `docs/financial-methodology/meta-de-inversion.md`), rango posible de la cartera y de la meta por remuestreo de su propio pasado, con prueba de aciertos (`outlook.py`, `docs/financial-methodology/rango-posible.md`), riesgo histórico con beta, VaR, caída máxima frente a la política y parte del riesgo por emisora (`docs/financial-methodology/riesgo-diario.md`), diario de tesis, resumen para decidir en la ficha con la conclusión del usuario y su fecha de revisión (`decision.py`, `docs/financial-methodology/resumen-para-decidir.md`), rendimiento de cada emisora con y sin dividendos (`performance.py`), rango de 52 semanas y precio en que se recupera el costo (`price_range.py`), emisoras en seguimiento (`watchlist.py`), comparación de varias emisoras en una gráfica (`compare.py`), la cartera de hoy en las caídas pasadas del S&P 500 (`past_falls.py`, `docs/financial-methodology/caidas-pasadas.md`), perfil por país, tamaño, valor, crecimiento e impulso (`profile.py`, `docs/financial-methodology/perfil-cartera.md`) |
| `technical` | Indicadores, señales auditables, plan con motor de riesgo, alertas, liquidez (ADV, tamaño vs volumen, spread estimado) |
| `quant` | Quant Lab: factores sin anticipación, walk-forward, backtest con costos, promoción con corrección por intentos, `QuantExperiment` inmutable |
| `paper` | Paper trading (cuenta virtual) con límites del usuario: pérdida al día y por operación, posiciones abiertas, dinero invertido, por emisora, por sector y horario; **no puede importar red/brokers/portfolio/imports** (hay prueba que lo verifica) |
| `assistant` | Asistente local con salvaguardas deterministas; responde también cuánto se ha ganado y en qué sectores está el dinero (mismas herramientas que MCP) |
| `mcp_access` | Credenciales MCP (hash, scopes, cuentas), OAuth como servidor de recursos, herramientas de solo lectura (ganancia por emisora y concentración en `tools.py`; ficha y Fair Value de una emisora en `research_tools.py`, sin delatar la cartera) |
| `core` | Health/ready, observabilidad (logs JSON redactados, X-Request-ID), respaldos cifrados |

## Comandos

```bash
cd apps/backend
.venv\Scripts\activate
python manage.py migrate && python manage.py runserver 8010
pytest                       # suite completa ~17 min (7.2 GB RAM); usa subconjuntos: pytest modules/paper
ruff check . && ruff format --check .
```

Frontend: `cd apps/web && npm run dev` / `npx eslint .`. Pruebas de red bloqueadas por `conftest.py`.
Comandos de gestión útiles: `refresh_market_data`, `refresh_price_history --range 5y`, `load_research_universe`, `run_quant_experiment`, `process_paper_orders`, `backup_db` / `verify_backup` / `restore_db`, `seed_demo`, `link_mcp_oauth`.

## Reglas de diseño que no deben romperse

- Cada cifra lleva **procedencia y antigüedad**; si no es evaluable se dice, no se inventa.
- **Fuentes de verdad (decisión del usuario):** el XLSX de GBM manda en las **posiciones** (qué se tiene y cuánto); los estados y confirmaciones PDF mandan en las **operaciones** (fecha y precio).
  - Cargar el XLSX guarda la fotografía y la compara; no escribe en el libro por sí solo.
  - Si el libro difiere del XLSX, se ajusta **solo cuando el usuario lo pide**, con movimientos `origin=SNAPSHOT` (cantidad exacta; precio y fecha estimados, siempre marcados), con respaldo previo. En la app: «Importar y exportar GBM» → «Ajustar el libro al reporte» (solo el último reporte; muestra el plan, exige confirmarlo y respalda la base).
  - Al anexar después los PDF que concilian con un periodo estimado, los datos reales reemplazan a los estimados (con reversa, nunca borrando).
- Posiciones GBM: la última fotografía XLSX manda en Portafolio, Inteligencia y el selector técnico; el libro sigue siendo una fuente distinta. Los PDF cubiertos por una apertura se muestran como historial documentado sin sumar cantidades ni efectivo por segunda vez. Si dos archivos de la misma fecha discrepan sobre el efectivo, no se muestra un total completo. Los precios sí se actualizan: la vista del reporte usa una observación posterior (Yahoo) si la hay, con su proveedor y antigüedad.
- Cierres: `close` nunca se modifica; `adj_close` se actualiza hacia atrás en cada descarga.
- Splits: las velas anteriores a un split se ajustan al leer (`technical/split_view.py`); usa `_bars_for`/`_bulk_bars_for`, no los cierres directos, para gráficas e indicadores. Alertas, paper, dibujos, valuaciones y tesis usan `split_events`/`split_ratio`, los títulos del libro se valoran con `portfolio/ledger_price.py` (no con `latest_price`), y las líneas del reporte de GBM pasan por `portfolio/report_lines.py`; lo guardado nunca se modifica.
- Quant: features solo con datos ≤ t; etiqueta con retraso; partición temporal con purga; un candidato se elige solo por validación; el resultado final y `dataset_hash`/`result_hash` son inmutables y reproducibles (`verify`).
- Cierres: al abrir Portafolio se inicia, si falta la última sesión, el trabajo de Técnico (`technical/portfolio_refresh.py`: lo que tienes, lo que vendiste, lo que sigues y lo que tiene una alerta activa). Solo escribe `TechnicalClose`; `DailyClose` es la serie de Quant Lab y cambia solo con sus comandos.
- Ajustes no secretos (Yahoo, actualización automática, modelo de Ollama): se leen con `core/preferences.py`, no con `os.getenv`; lo guardado en pantalla manda sobre `.env`. Con Yahoo apagado no se consulta en ninguna parte.
- Paper: estado reconstruido por `replay` desde órdenes ejecutadas; órdenes y diario inmutables; solo largos.
- MCP: solo lectura; scopes = intersección token/credencial; cuentas siempre las de la credencial.
- Producción: `settings` falla ante hosts comodín u orígenes CSRF http; `ADMIN_URL` vacío en prod.
- Toda ruta `/api/v1` exige sesión (prueba de auditoría automática); `/api/v1/health` y `/ready` son las excepciones.

## Entorno (Windows) y trampas conocidas

- Otra app (`applio-desktop.exe`) ocupa 3000/8000 → demo en **3010/8010**, abrir en `localhost` (no `127.0.0.1`) y backend con `DJANGO_CSRF_TRUSTED_ORIGINS=http://localhost:3010`. `BACKEND_URL` se fija en el build de Next.
- Heredocs largos con comillas/backslashes corrompen archivos en Bash: usar Write/Edit o scripts.
- La consola cp1252 no imprime "→".
- Qlib real: `workers/qlib/.venv311` (Python 3.11); LightGBM: `workers/qlib/.venv`. Qlib, Ollama y Docker no caben a la vez en RAM.
- El gráfico (lightweight-charts) falla con fechas duplicadas: deduplicar.

## Estado (2026-12-16)

Portafolio (ver `docs/qa/`):
- Hecho: XLSX → reporte y comparación con el libro, PDF DriveWealth → libro (operaciones, dividendos, depósitos y retiros), efectivo, splits y captura y reversa en `/movimientos`. Las rutas antiguas de aplicación automática del XLSX están bloqueadas. «Libro desde estados» (`/historial`, `imports/anchor.py`) arma el libro a partir de los estados mensuales.
- **No duplicar** (preferencia del usuario): un movimiento idéntico se rechaza salvo petición expresa; lo capturado no se vuelve a anexar desde PDF.
- La conciliación del libro depende de documentos reales; una fotografía de posiciones no prueba compras, ventas ni efectivo.
- Los riesgos y decisiones de las auditorías están resueltos (`docs/qa/auditoria-modulos.md`, `docs/qa/cambios-propuestos.md`). Abierto: 5 movimientos estimados que esperan el estado de diciembre (subirlo junto con el de noviembre). El libro ya cubre el historial real desde febrero de 2024, sin saldos de apertura vigentes.

Resto del proyecto:

Etapas 0–12 con trabajo entregado. Pendiente:
- Etapa 0 hecha: e2e con Playwright en `tests/e2e` (`npm test`, base temporal ficticia, login 1 vez por el límite 5/min) y `docs/runbooks/segunda-pc.md`. Las pruebas financieras generan sus datos ficticios; no hay archivos de fixtures.
- Lector PDF de Mercado Pago (requiere documentos reales).
- SEC EDGAR: `ingest_sec_financials` construido y probado con respuestas simuladas; falta la prueba en vivo (el usuario debe definir `SEC_CONTACT` en su `.env`; no usar su email sin aprobación). Solo 10-K US-GAAP; 20-F y ETF no soportados.
- Pruebas en vivo con Twelve Data/Banxico (claves del usuario).
- Contenedores y respaldo/restauración en PostgreSQL 17 verificados con Docker real (ver runbook despliegue-remoto); faltan perfiles `mcp`/`inference`, dominio real (Let's Encrypt) e IdP real.
- RD-Agent(Q) no adoptado (qwen3:1.7b NO_APTO; reintentar con 4b/8b en la ROG de 24 GB).
- Sin datos licenciados: consenso de analistas, sesgo de supervivencia.
- Modelo de un solo usuario (sin roles). Segundo factor TOTP opcional en Ajustes (`core/second_factor.py`; salida de emergencia: `disable_second_factor <usuario>`).

Resultados reales del Quant Lab (80 emisoras, 5 años): sin señal, `NO_PROMOVIDO`; el paper trading sirve para ver flujo y fricción, no para validar estrategias.

## Documentación

`docs/runbooks/` (asistente-local, quant-lab, paper-trading, despliegue-remoto, postgresql-azure), `docs/adr/`, `docs/financial-methodology/` (incluye `liquidez.md`, `composicion-fondos.md` y `estados-financieros.md`), `apps/mcp_server/README.md`, `workers/qlib/README.md`.
