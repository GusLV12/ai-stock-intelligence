# Comparación con el S&P 500

Responde a «¿qué habría pasado con el mismo dinero en el índice?» (plan §7.6). Código: `portfolio/benchmark.py`.

* **Fondo**: VOO; si le faltan cierres en el periodo, SPY y después IVV. Usa los cierres guardados y no descarga nada al consultarla.
  «Actualizar acciones de mi cartera», en Técnico, también descarga VOO aunque no lo tengas.
* **Aportaciones**: cada día, compras menos ventas menos dividendos. Si es positivo, se compra ese importe del fondo.
* **Retiros**: se vende la misma **proporción** de la cartera, no el mismo importe (método *modified PME*). Con el mismo importe, quien gana
  más que el índice dejaría al fondo en negativo.
* **Medida**: cierre ajustado, que reinvierte los dividendos del fondo **antes de impuestos**. Los tuyos cuentan netos de retención, así
  que la comparación favorece un poco al fondo.
* **Resultado**: valor final más lo retirado menos lo aportado. XIRR y TWR se calculan igual que los tuyos.
* **Operaciones que esperan otro estado**: si un movimiento estimado posterior junta las compras de dos meses, las que ya se leyeron de
  los PDF cuentan en la evolución sin escribirse en el libro, y la pantalla dice cuántas son. Las que no se pueden contar (sin un
  estimado que las explique, o que venderían de más) se avisan. Código: `imports/pdf_backlog.py`.
* **Límites**: el fondo se compra al cierre y tus operaciones van a su precio real. No incluye comisiones del fondo aparte de su gasto
  anual, ni impuestos, ni efectivo. Describe el pasado: no indica qué conviene.
