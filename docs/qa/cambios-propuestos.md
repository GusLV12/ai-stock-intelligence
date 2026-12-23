# Cambios que se deben hacer (portafolio y anexión)

> **Actualización del 22 de diciembre de 2026.** Se revisó en el código lo que esta lista daba por pendiente y ya no queda nada
> abierto de A, B, C ni D. Lo de abajo se conserva como registro.
>
> - **D1 y B5**: de una emisora que ya no está en el libro solo se anexa lo anterior a la apertura si el historial cierra en cero.
> - **D3**: las compras entre reportes ya salen junto a las ventas (`imports/pending.py`).
> - **C6**: el dashboard resume dividendos y depósitos del libro, y el MCP y el asistente los exponen (`ledger_cash_flows`). El efectivo
>   total sigue saliendo solo del reporte de GBM.
> - **XIRR**: incluye dividendos y retenciones. Depósitos y retiros se excluyen a propósito: la compra ya cuenta como aportación.
> - **Hecho el 23 de diciembre**: vincular a mano una diferencia entre reportes con una operación del libro
>   (`imports/pending.py`, `link_difference`). No crea ni modifica operaciones y se puede quitar.

Las tablas de abajo describen cada fallo tal como se encontró el 2026-12-05. Estado actual:

| Punto | Estado | Detalle |
|---|---|---|
| A1–A5, A8 | Corregido | Regresiones en `modules/imports/test_regresiones_auditoria.py` |
| A3, A6, A7 | Corregido | `test_regresiones_sync.py`. A6 y A7 se muestran como «No se aplicará»; no hay captura manual de splits |
| B1–B4 | Corregido | `modules/portfolio/test_regresiones_cifras.py`. En B2 la marca va en «pendientes»; no se agregó columna de origen |
| B5 | Pendiente | Depende de D1 |
| C1–C3 | Corregido | El efectivo se exporta solo en JSON; el CSV sigue siendo de operaciones |
| C4 | Corregido | La reversa conserva `LotDisposal`; solo cuentan las de ventas confirmadas (`test_efectivo_reversa.py`). Sin migración |
| Ventas pendientes | Corregido | El estado depende de las ventas del libro (`test_pendientes_resueltas.py`) |
| E (parcial) | Hecho | Captura y reversa en `/movimientos`, splits, formato `es-MX`; criterio «sin duplicados» (`test_movimientos_manuales.py`) |
| C5 | Se mantiene | Un PDF no vuelve a anexar lo revertido; se puede capturar a mano |
| C6, D1, D3, resto de E | Pendiente | Esperan decisión. Auditoría de módulos en `auditoria-modulos.md` |

Verificado tras las correcciones: caja negra sintética 46/46, e2e 32/32, `eslint` y `ruff check` sin errores, y ensayo sobre una copia
de la base real con el mismo resultado que antes (6 movimientos del XLSX, 21 operaciones y 80 eventos de efectivo de los PDF). La caja
negra todavía no tiene casos propios para A1–A8.

## Cómo leer

- **Reproducido**: ejecutado en una copia del código con datos ficticios y base temporal; se observó el fallo.
- **Por lectura**: visto en el código, sin reproducir.
- Suite completa `pytest`: 1084 pasan. Los fallos de abajo son casos que ninguna prueba cubre.
- Cubierto: lo nuevo (anexión, sincronización, efectivo, reversa) y sus consumidores. **Falta auditar** a fondo los demás módulos
  (pricing, calculators, valuations, fundamentals, intelligence, technical, quant, paper, assistant, mcp_access, core), el recorrido
  de las pantallas en navegador y las pruebas de mutación (en curso al escribir esto).

## A. Antes de tocar la base real (integridad del libro)

| # | Fallo | Evidencia | Cambio | Prueba que lo debe cubrir |
|---|---|---|---|---|
| A1 | Si el saldo de apertura se crea **después** de la vista previa de un PDF, confirmar suma la compra otra vez | Reproducido: posición 6 (5 de apertura + 1 ya incluida) | Reclasificar al confirmar y al reabrir una vista previa; si el estado cambió, pedir revisión (`drivewealth_ledger.py`) | Vista previa, apertura, confirmar: no duplica |
| A2 | Un PDF que explica solo **un periodo** de lo estimado queda «cubierto»; el lote se confirma y ya **no se puede volver a cargar** | Reproducido: 1 de 4 estimados → `COVERED`; la recarga responde «ya fue anexado» | Comparar por periodo entre reportes sincronizados; lo no conciliado queda pendiente (no «cubierto»); permitir recargar si no creó nada | PDF parcial y luego el resto |
| A3 | Se puede sincronizar un reporte **anterior** a otro ya sincronizado, si ese no generó movimientos | Reproducido: propone una compra con datos viejos | Bloquear si existe un reporte sincronizado con `as_of` posterior (`sync.py`, `_validate`) | Reporte nuevo sin cambios y luego uno viejo |
| A4 | Dos operaciones reales de igual fecha, emisora y cantidad pero **distinto precio**, en PDF distintos, se funden en una | Reproducido: quedó solo la de precio 10, se perdió la de 12 | Incluir el precio en la clave; cruzar confirmación y estado por precio con tolerancia | Mismo día, mismos títulos, dos precios |
| A5 | En estados de cuenta todo va a mediodía: una venta puede ordenarse antes de su compra del mismo día y **falla todo el lote** | Reproducido: 1 de 8 casos | A igual hora, compras antes que ventas | Compra y venta el mismo día |
| A6 | Un **split** se interpreta como compra | Reproducido: 10 → 20 títulos genera compra de 10 a 50 | Detectar cantidad multiplicada con costo total casi igual; no aplicar y pedir confirmación | Split 2:1 y 1:10 |
| A7 | Costo implícito negativo: se usa el precio de mercado y el costo del libro queda muy distinto, pero **se aplica igual** | Reproducido: libro 95.91 contra 50.00 reportado | Marcar la emisora como no conciliable y no aplicarla sin confirmación; mostrarlo en el plan | Reporte con promedio menor |
| A8 | Subir un mes anterior después de haber una venta falla sin salida | Reproducido: «Hay ventas posteriores» | Detectarlo en la vista previa y ofrecer reconstrucción ordenada (reversa y re-registro) o decirlo claramente | Estados en orden inverso |

## B. Cifras que pueden engañar

| # | Fallo | Evidencia | Cambio |
|---|---|---|---|
| B1 | El XIRR se calcula con movimientos **estimados** | Reproducido: 841.34 % sin aviso | Declararlo «no evaluable» como con la apertura (`performance.py`) |
| B2 | Las ventas estimadas entran al centro fiscal sin marca | Reproducido: «pendientes» no lo menciona | Agregar el pendiente «precio y fecha estimados», columna de origen en pantalla y CSV |
| B3 | Las posiciones cerradas siguen contando como posiciones sin precio y anulan el XIRR | Reproducido: cantidad 0 aparece en el dashboard | Excluir cantidad 0 en `_positions_for`; igual en el selector técnico (`technical/api.py:26`, por lectura) |
| B4 | El efectivo se declara completo con historial parcial | Reproducido: solo un dividendo → `ledger_complete: true`, «diferencia» | Completo solo si hay depósitos desde el origen y sin huecos; si no, «no comparable» |
| B5 | Se anexan operaciones anteriores a la apertura de emisoras cerradas, aunque la pantalla dice que lo anterior no se suma | Reproducido: aparecen en el ejercicio fiscal | Decidir (ver D1) y ajustar el texto |

## C. Datos que se pierden o no llegan

| # | Fallo | Evidencia | Cambio |
|---|---|---|---|
| C1 | El CSV exportado con movimientos estimados no se puede reimportar | Reproducido: `origin` inválido | Aceptar `SNAPSHOT` al importar (`services.py`) |
| C2 | La exportación no incluye dividendos, retenciones ni depósitos | Reproducido en CSV y JSON | Agregar efectivo a la exportación |
| C3 | El CSV de movimientos no neutraliza fórmulas | Reproducido: sale `=1+1` | Reutilizar `_csv_text` de `portfolio/api.py` |
| C4 | Revertir una venta borra su asignación de lotes (se pierde la evidencia) | Reproducido: 0 `LotDisposal` | Marcarlas como revertidas en vez de borrarlas |
| C5 | Una operación revertida no se puede reimportar | Reproducido: «ya anexada» | Ignorar revertidas al deduplicar (confirmar intención, D2) |
| C6 | Dashboard, exposición, MCP y asistente ignoran el efectivo del libro | Reproducido en dashboard; MCP solo expone transacciones | Exponer `CashEvent` o declarar que solo se usa el efectivo del reporte |

## D. Decisiones tuyas

- **D1.** ¿El historial cerrado anterior a la apertura se anexa (da ganancia realizada y fiscal, pero con historial incompleto) o solo se muestra?
- **D2.** ¿Una operación revertida a mano debe poder volver al reimportar su PDF?
- **D3.** Las compras entre reportes no aparecen en «pendientes» (reproducido): ¿las agrego o quito esa tabla, ya que el plan de sincronización lo cubre?

## E. Prometido en el plan y no hecho

- Detección de compras pendientes y acumulación de varias ventas contra una pendiente.
- Vincular o resolver pendientes desde la pantalla.
- Reversa sin endpoint ni pantalla.
- XIRR sin depósitos ni retiros como flujos.
- Formato de moneda `es-MX`.
- Pruebas e2e con PDF sintéticos (hoy usan respuestas simuladas).
- La pantalla perdió los avisos de «posible duplicado», «moneda por verificar» y los candidatos de venta; `preview` y `preview-many` quedaron sin uso.
- Reglas de la caja negra sin caso: RF-26, RF-34 y RF-35.
- Sección «Estado» de `CLAUDE.md` desactualizada.

## Orden propuesto

1. A1 a A5 (cada uno con su prueba y su commit).
2. A6 a A8 y B1 a B4.
3. C1 a C5.
4. Decisiones D1 a D3, y después B5, C6 y E.
5. Repetir caja negra, suite completa y ensayo sobre copia; solo entonces aplicar a la base real.
