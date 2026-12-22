# Auditoría de módulos (2026-12-05)

## Alcance y límites

Método: (1) suite `pytest` completa; (2) sonda de entradas inválidas en las 88 rutas de `/api/v1` con base temporal y datos
ficticios; (3) para portafolio e importaciones, sondas de flujo, mutaciones y caja negra (ver `cambios-propuestos.md`);
(4) lectura dirigida de algunos puntos. **No es una auditoría exhaustiva de las reglas financieras de cada módulo**: lo que no
se ejecutó se marca como tal. No se probaron proveedores en línea, Ollama, Qlib ni Docker.

Estados: **Falla** (reproducido) · **Riesgo por lectura** (visto en código, sin reproducir) · **Sin hallazgos en lo probado** ·
**No verificado**.

## Actualización: errores 500 corregidos

F1 a F4 están corregidos (`modules/core/requests.py`, `technical/liquidity_api.py`, `intelligence/shocks_api.py`; regresiones en
`modules/core/test_entradas_invalidas.py`). La misma sonda sobre las 88 rutas pasó de 23 problemas a **0**. Las tablas de abajo
describen lo encontrado antes de corregir. Los riesgos por lectura y lo no verificado siguen abiertos.

## Resumen

| Módulo | Estado | Lo principal |
|---|---|---|
| portfolio, imports | Corregido y ampliado | Ver `cambios-propuestos.md`; faltan 500 por `?account=abc` |
| accounts, instruments | Sin hallazgos en lo probado | No tienen pruebas propias |
| core | Falla | Inicio de sesión responde 500 con un cuerpo que no es un objeto |
| pricing | Falla | 500 con entradas inválidas; riesgo de exponer emisoras de investigación |
| valuations | Falla | 500 con `instrument` no numérico |
| intelligence | Falla | 500 en escenarios y tesis |
| technical | Falla | Liquidez de la cartera da 500 con una consulta normal |
| quant | Falla | 500 en `quant/universe` |
| calculators, fundamentals, paper, assistant | Sin hallazgos en la sonda | Reglas financieras no verificadas a mano |
| mcp_access | Sin hallazgos por lectura | Las cuentas se limitan a las de la credencial; la sonda no cubre MCP |

## Fallos reproducidos

### F1. Liquidez de la cartera: error 500 sin entradas raras (prioridad alta)
`GET /api/v1/technical/liquidity/portfolio` → `KeyError: 'caveats'`. Ocurre cuando una posición no es evaluable por volumen y
además le faltan máximos o mínimos: `lq.analyze` devuelve `{"evaluable": False}` sin `caveats` y
`technical/liquidity_api.py` intenta agregar uno (líneas 40-43). Afecta también a la consulta por emisora.
**Cambio:** `res.setdefault("caveats", [])` o agregar el aviso solo si es evaluable.

### F2. Cuerpo que no es un objeto → 500 (prioridad alta en el inicio de sesión, que no exige sesión)
Enviar `[]` produce `AttributeError: 'list' object has no attribute 'get'` en: `auth/login`, `market/prices`, `market/fx`,
`market/fx/historical-fix`, `quant/universe`, `technical/market-history`, `technical/watchlist`.
**Cambio:** validar con un serializador o rechazar cuerpos que no sean objeto en un solo lugar.

### F3. Identificadores no numéricos → 500 (prioridad media)
`ValueError`/`TypeError` en: `portfolio/transactions`, `portfolio/positions`, `portfolio/summary`, `exports`,
`imports/pending-sales` (`?account=abc`); `market/prices` (`instrument`); `portfolio/theses`; `valuations/fair-value` y
`fair-value/preview` (`instrument`).
**Cambio:** reutilizar la validación de `portfolio/api.py::_tax_account`.

### F4. Escenarios con un tipo inesperado → 500 (prioridad baja)
`POST portfolio/scenarios` → `TypeError: 'bool' object is not iterable`.

## Riesgos por lectura (sin reproducir)

| Módulo | Riesgo |
|---|---|
| pricing | `GET market/prices?instrument=N` no excluye `research_only`, la lista sí |
| pricing | `POST market/prices` permite precio manual para cualquier emisora |
| technical | El proveedor de velas se elige por número de filas, no por frescura (`technical/api.py::_bars_from_rows`) |
| fundamentals | La ingesta SEC selecciona emisoras con cualquier transacción, incluidas las revertidas |
| accounts, instruments | Sin pruebas propias; alta de emisora con identificadores sin control de duplicados |
| assistant, mcp_access | No exponen dividendos, retenciones ni depósitos; el asistente recorta respuestas largas |
| calculators | Sin comparador ni exportación que menciona el Plan Maestro |

## No verificado

- Exactitud financiera de valuations, calculators, fundamentals, intelligence y technical contra el Plan Maestro (solo sus pruebas).
- Quant: ausencia de anticipación, purga, selección por validación e inmutabilidad de hashes (solo sus pruebas).
  Comparado el 21 de diciembre de 2026 con datos ficticios: LightGBM contra un cálculo escrito desde cero (mismos árboles y
  puntajes, diferencia menor de 1e-9; queda en `quant/test_worker_exactitud.py`) y Qlib contra pandas (12 de sus 158 factores,
  etiqueta, normalización y puntajes, diferencia menor de 1e-6). Los otros 146 factores de Qlib no se recalcularon.
- Paper: `replay` e inmutabilidad más allá de sus pruebas.
- Respaldo y restauración con los modelos nuevos (efectivo, splits, reversas).
- Recorrido manual de las pantallas con datos reales.

## Propuesta de orden
1. F1 y F2 (inicio de sesión primero).
2. F3 y F4.
3. Los riesgos de pricing y technical.
4. Revisión financiera módulo por módulo de lo no verificado.
