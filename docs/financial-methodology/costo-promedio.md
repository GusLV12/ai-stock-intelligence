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

## Antes de cerrar el año

`portfolio/year_end.py`, en «Ventas por ejercicio» (`GET /api/v1/tax/year-end`, siempre el año en curso). Suma lo ganado en las ventas del año y lo que resultaría de vender hoy cada posición, con la misma mecánica:

- Vender hoy es un supuesto: último precio y último tipo de cambio guardados, sin la comisión de la venta. Para una venta real vale el tipo de cambio de la tabla.
- El INPC del mes en curso no existe todavía: lo comprado este mes no se actualiza.
- Las acciones y los ADR se suman juntos. Los fondos van aparte y sus pérdidas no se restan de las ganancias de acciones.
- Si a una acción le falta un dato, no hay total de pérdidas. Lo comprado con datos estimados se marca.
- No calcula el impuesto ni dice qué vender. Volver a comprar baja el costo, así que parte del ahorro solo se aplaza.

Por confirmar con el contador:

- El tipo de cambio del costo. El art. 20 del CFF pide el tipo al que se compró la moneda extranjera y, si no hubo compra, el publicado el día anterior. La app usa el segundo; quien cambió pesos para comprar podría tener que usar el suyo.
- Los fondos. El art. 129 cubre títulos que representen índices accionarios (fracción II) y no menciona metales; el criterio 37/ISR/N solo habla de acciones de sociedades extranjeras. VOO es dudoso y GLDM y PSLV no aparecen.
- Los ADR. El criterio habla de acciones emitidas por la sociedad extranjera, no de los certificados que las representan.
- Si cada emisora vendida está en el listado del SIC de la BMV o de BIVA, que es el requisito del criterio. BIVA publica el suyo en biva.mx, «Emisoras inscritas» → «SIC»; dice lo vigente hoy, no lo que había el día de cada venta.
- Si la venta cuenta por la fecha de la orden o por la de liquidación: el art. 129 habla de la fecha en que se efectúe la venta. No fija ningún plazo para volver a comprar.
- Los saldos de apertura no tienen fecha real de compra: se usa la de la apertura y la venta queda marcada como estimada.

## Lo que dice la ley

Consultado el 26 de diciembre de 2026 en el texto oficial de la LISR (Cámara de Diputados, última reforma del 13 de noviembre de 2026) y en el Anexo 7 de la RMF 2026 (DOF del 9 de enero de 2026). El art. 20 del CFF se leyó en una reproducción no oficial.

- **Tasa**: 10 % definitivo sobre la ganancia del año (art. 129). La reforma para 2027 no toca los artículos 129 ni 142.
- **Con intermediario extranjero**: calcula la persona, no el broker, y conserva los estados de cuenta de cada mes.
- **Pérdidas**: solo se restan de ganancias del art. 129, del mismo año o de los diez siguientes, actualizadas. Si en un año se podían restar y no se restaron, se pierde el derecho por esa cantidad.
- **Cuándo**: junto con la declaración anual.
- **Dividendos extranjeros** (art. 142, fracción V): se acumulan en la anual y además pagan 10 % definitivo a más tardar el día 17 del mes siguiente al cobro, sobre lo distribuido sin incluir la retención. El impuesto retenido fuera puede acreditarse con el límite del art. 5. «El 10 % de tus dividendos», en «Ventas por ejercicio», y la hoja del mismo nombre del Excel lo calculan por mes de cobro (`portfolio/dividend_tax.py`), con el tipo de cambio publicado el día anterior y solo para lo cobrado en otra moneda. No sabe si ya se pagó ni calcula recargos.
