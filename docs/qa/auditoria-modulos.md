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
describen lo encontrado antes de corregir. El estado actual de los riesgos está en la actualización que sigue.

## Actualización del 22 de diciembre de 2026: riesgos por lectura

| Riesgo | Resultado |
|---|---|
| pricing: `market/prices` y emisoras de investigación (lectura y precio manual) | Ya corregido antes; se confirmó en el código |
| technical: velas elegidas por número de filas | Ya corregido antes (`_pick_provider` mira primero la frescura) |
| fundamentals: la ingesta SEC incluía operaciones revertidas | Corregido: solo cuentan las confirmadas |
| instruments: alta sin control de duplicados | Reproducido y corregido: se rechaza el mismo símbolo en el mismo mercado; antes un identificador repetido daba 500 |
| assistant, mcp_access: sin dividendos ni depósitos | Ya corregido antes (`ledger_cash_flows`) |
| calculators: sin comparador ni exportación | Ya existen los dos (`calculadoras/Comparar.js` y `format=csv`) |
| accounts, instruments: sin pruebas propias | Añadidas (`test_accounts.py`, `test_instruments.py`) |
| accounts, instruments: moneda y símbolo sin normalizar | Reproducido y corregido: la API aceptaba `usd`, `US` o `$$$` y símbolos con espacios. Ninguna pantalla lo permitía |

Encontrados en esta revisión:

- **Split y cierres guardados.** Los cierres anteriores a un split quedan en la base vieja, así que gráfico, indicadores, señales y
  riesgo verían una caída falsa. `technical/split_view.py` los ajusta al leer, sin modificar lo guardado, y la pantalla lo avisa.
  Ninguna de las series guardadas tenía hoy ese caso.
- **Beneficio de diversificar.** Comparaba ventanas distintas y podía salir negativo (se reprodujo -17 %).
- **ROE** con capital anterior negativo: salía desmesurado (200 % en vez de 10 %).
- **DCF y DDM** recortaban los años con decimales sin avisar (5.7 se calculaba como 5).

- **Alertas de precio tras un split**: el umbral se convierte a la base nueva al evaluar; el guardado no cambia. Si el precio salta y el
  historial aún no lo explica, la alerta se dispara y avisa de que puede ser un split.
- **Paper trading tras un split**: los títulos y su costo se convierten al reconstruir la cuenta; las órdenes guardadas no cambian. Una
  limitada pendiente se convierte al ejecutarse y lo deja escrito. Con un salto sin explicar no se ejecuta nada.

Límites: un split solo se reconoce si hay cierres guardados de antes y de después, descargados después del split.
En el libro, un split se sigue registrando en Movimientos: hasta entonces la vista del libro conserva los títulos anteriores.

- **Lo guardado antes de un split**: los dibujos de Técnico, el Fair Value del gráfico, el margen del Screener y el cambio desde una
  tesis se comparan en la base actual. Lo guardado no cambia.
- **Reporte de GBM anterior a un split**: portafolio, Inteligencia, la ficha y Técnico multiplican los títulos y dividen costo y precio
  por título, así que el valor y el costo total no cambian. Antes, un 2:1 podía mostrar la mitad del valor. Si el precio salta sin
  que los cierres lo expliquen, se conserva el precio del reporte.
- **Split inverso al ajustar el libro**: se habría registrado como una venta; ahora se bloquea, igual que ya se hacía con el directo.
- **Fórmulas restantes**, comparadas con un cálculo aparte y datos aleatorios: Piotroski (3000 casos), niveles clave (300 series),
  exposición y escenarios (500 carteras) coinciden. El rebalanceo (1550 carteras) cumple sus reglas: conserva el valor, no gasta más
  efectivo del que hay, no vende sin permiso y no se pasa del objetivo.

Exactitud: 29 series y cifras se compararon con un cálculo aparte en numpy y pandas sobre datos ficticios, sin diferencias mayores de
1e-8 (medias, RSI, MACD, ATR, Bollinger, estocástico, ADX, OBV, volumen relativo, DCF directo e inverso, DDM, EV/EBITDA, CAGR, TIR,
TWR, tipo de cambio, dividendos, precio máximo, volatilidad, caída máxima y correlación). Del screener solo se
comparó el margen.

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

- Exactitud financiera de Piotroski, screener, niveles clave, rebalanceo y escenarios (solo sus pruebas); lo demás se comparó el 22 de
  diciembre.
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
