# Costo promedio actualizado (referencia fiscal)

Cálculo aparte del libro y de su costo FIFO. Vive en `modules/portfolio/average_cost.py` y se ve en «Ventas por ejercicio». No determina el impuesto ni si una venta entra en el art. 129 de la LISR: eso lo confirma un contador.

| Paso | Regla | Base |
|---|---|---|
| Promedio | Por emisora, con las compras de todas las cuentas y sus comisiones. Cada venta retira la misma proporción de cada compra | Art. 129 LISR |
| Actualización | INPC del mes anterior a la venta entre INPC del mes de la compra; cuatro decimales sin redondear hacia arriba; nunca menor que 1 | Art. 129 LISR y 17-A CFF |
| Tipo de cambio | El publicado en el DOF el día anterior: el FIX determinado el día hábil previo a esa publicación | Art. 20 CFF |
| Resultado | Venta menos su comisión, menos el costo promedio actualizado | Art. 129 LISR |

Datos: FIX (`SF43718`) e INPC general mensual (`SP1`) de Banxico, guardados al pulsar «Traer INPC y tipos de cambio». Solo se envían fechas. Si falta un dato no hay cifra.

«Descargar resumen», en «Ventas por ejercicio», reúne en un Excel todos los ejercicios y cuentas: esta referencia (B), la de primeras entradas con el FIX de cada fecha (A), las compras de cada venta, los dividendos y las preguntas pendientes. Lo genera `modules/portfolio/accountant_export.py` con las mismas cifras de la pantalla, como números y sin nombres de cuentas.

Por confirmar con el contador:

- Si el tipo de cambio del art. 20 del CFF es el que corresponde al costo de compra y no solo al ingreso.
- Si los fondos y fideicomisos (VOO, GLDM, PSLV) entran en el art. 129.
- Los saldos de apertura no tienen fecha real de compra: se usa la de la apertura y la venta queda marcada como estimada.

El texto del art. 129 se consultó el 21 de diciembre de 2026 en una reproducción no oficial; la referencia vigente es la de la Cámara de Diputados.
