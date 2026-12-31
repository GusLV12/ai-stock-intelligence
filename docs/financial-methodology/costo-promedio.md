# Costo promedio actualizado (referencia fiscal)

Cálculo aparte del libro y de su costo FIFO. Vive en `modules/portfolio/average_cost.py` y se ve en «Ventas por ejercicio». No determina el impuesto ni si una venta entra en el art. 129 de la LISR: eso lo confirma un contador.

| Paso | Regla | Base |
|---|---|---|
| Promedio | Por emisora, con las compras de todas las cuentas y sus comisiones. Cada venta retira la misma proporción de cada compra | Art. 129 LISR |
| Actualización | INPC del mes anterior a la venta entre INPC del mes de la compra; cuatro decimales sin redondear hacia arriba; nunca menor que 1 | Art. 129 LISR y 17-A CFF |
| Tipo de cambio | El publicado en el DOF el día anterior: el FIX determinado el día hábil previo a esa publicación | Art. 20 CFF |
| Resultado | Venta menos su comisión, menos el costo promedio actualizado | Art. 129 LISR |

Datos: FIX (`SF43718`) e INPC general mensual (`SP1`) de Banxico, guardados al pulsar «Traer INPC y tipos de cambio». Solo se envían fechas. Si falta un dato no hay cifra.

«Excel de todos los años», en «Ventas por ejercicio», reúne en un Excel todos los ejercicios y cuentas: esta referencia (B), la de primeras entradas con el FIX de cada fecha (A), las compras de cada venta, los dividendos y las preguntas pendientes. Lo genera `modules/portfolio/accountant_export.py` con las mismas cifras de la pantalla, como números y sin nombres de cuentas.

## Antes de cerrar el año

`portfolio/year_end.py`, en «Ventas por ejercicio» (`GET /api/v1/tax/year-end`, siempre el año en curso). Suma lo ganado en las ventas del año y lo que resultaría de vender hoy cada posición, con la misma mecánica:

- Vender hoy es un supuesto: último precio y último tipo de cambio guardados, sin la comisión de la venta. Para una venta real vale el tipo de cambio de la tabla.
- El INPC del mes en curso no existe todavía: lo comprado este mes no se actualiza.
- Solo suman y restan entre sí las emisoras que siguen la regla de las acciones (ver «Qué regla sigue cada emisora»).
- Si a una acción le falta un dato, no hay total de pérdidas. Lo comprado con datos estimados se marca.
- No calcula el impuesto ni dice qué vender. Volver a comprar baja el costo, así que parte del ahorro solo se aplaza.

### Probar una venta

`portfolio/sale_plan.py` (`POST /api/v1/tax/sale-plan`): el usuario escribe cuántos títulos vendería de cada emisora y ve el resultado del año antes y después. También aparece al simular una venta o un rebalanceo con ventas en Inteligencia.

- Vender una parte lleva la misma parte del costo promedio actualizado. A la venta se le resta la comisión con el porcentaje del año más reciente del libro.
- «Impuesto de referencia» es el 10 % de lo que cambie la ganancia del año. Una pérdida mayor que la ganancia no lo baja más: queda para los diez años siguientes.
- No descuenta pérdidas de años anteriores, no incluye volver a comprar y no guarda nada.
- Los títulos son los del libro. Si el reporte de GBM tiene más, se usan los del libro y se avisa.

## Todos los ejercicios

`portfolio/tax_years.py`, «Tus ejercicios» en «Ventas por ejercicio» (`GET /api/v1/tax/years`). Junta el resultado de cada año con la misma mecánica:

- **Pérdidas de acciones**: se restan de las ganancias de acciones de los diez ejercicios siguientes, primero la más vieja y en cuanto se pueda, porque la ley quita el derecho sobre lo que se pudo restar y no se restó.
- Van **sin actualizar por INPC**, aunque la ley lo permite: la cifra real puede ser algo mayor.
- Lo que va aparte no suma ni resta con las acciones (ver «Qué regla sigue cada emisora»).
- Si a un año le falta un dato no tiene cifra, y las pérdidas de los años siguientes dejan de ser evaluables.
- **Declarado** (`POST /api/v1/tax/years/<año>/declared`): guarda las cifras de ese día. Si después cambian, la pantalla y «Qué revisar hoy» lo dicen. La marca se puede quitar y cada cambio queda registrado. La pone el usuario: la app no sabe qué se presentó.
- Si algún año cerró con pérdida, el Excel del contador incluye cuánto se restaría cada año y cuánto quedaría.

## Qué regla sigue cada emisora

`portfolio/tax_class.py`, sección del mismo nombre en «Ventas por ejercicio» (`/api/v1/tax/classes`). El usuario marca cada emisora con lo que le diga su contador:

- **Como acción**: suma con las ventas de acciones del art. 129 y sus pérdidas se restan de esas ganancias.
- **Aparte**: queda fuera de esa suma.
- **Por confirmar** (sin marcar): las acciones y los ADR se cuentan como acciones; los fondos y lo demás, aparte. Es un supuesto de la app.

Cambia «Antes de cerrar el año», «Tus ejercicios», el aviso de fin de año y el Excel del contador, para todos los años. No toca el libro ni los dividendos. Cada cambio queda registrado. Si un ejercicio ya estaba marcado como declarado y sus cifras cambian, la app lo avisa.

Lectura del 29 de diciembre de 2026 en los textos oficiales de la LISR (reforma del 13 de noviembre de 2026), el CFF (reforma del 9 de abril de 2026) y el Anexo 7 de la RMF 2026. Es una lectura, no una resolución del SAT; antes de declarar conviene que la confirme un contador titulado.

| Duda | Qué dice el texto | Lectura que usa la app |
|---|---|---|
| Fondos de índices (VOO, VWO) | El art. 129, fracción II, cubre títulos de índices enajenados en las bolsas concesionadas en México o en mercados de derivados reconocidos; el criterio 37/ISR/N habla de acciones de sociedades, no de fondos | Si se vendieron en una bolsa extranjera, aparte. El criterio contrario existe, pero no tiene apoyo claro en el texto |
| Fondos de metales (GLDM, PSLV) | El art. 129 no menciona metales. La BMV clasifica las mercancías con tarifa general | Aparte |
| ADR (TSM, SAP, SONY) | La fracción I solo menciona «títulos que representen» acciones para sociedades mexicanas; para las extranjeras habla de las acciones | Sin respuesta expresa: se cuentan como acciones y quedan por confirmar |
| Fecha de la venta | El costo se actualiza hasta el mes anterior «a la fecha en que se efectúe la venta» en la bolsa; no menciona la liquidación | La de la operación |
| Tipo de cambio | El art. 20 del CFF pide aquel al que se compró la moneda y solo si no hubo compra, el publicado el día anterior | El publicado, porque los pesos de cada cambio no vienen en los estados. Con un cambio más caro que ese, el costo real es mayor y la ganancia, menor |

Lo que queda fuera del art. 129 sigue las demás reglas de enajenación: la ganancia se suma a los otros ingresos del año con la tarifa general (arts. 119 a 126), no con el 10 %.

El listado del SIC, requisito del criterio 37/ISR/N, se consulta en la BMV o en biva.mx («Emisoras inscritas» → «SIC»); dice lo vigente hoy, no lo que había el día de cada venta. La ley no fija ningún plazo para volver a comprar. Los saldos de apertura no tienen fecha real de compra: se usa la de la apertura y la venta queda marcada como estimada.

## Lo que dice la ley

Consultado el 26 de diciembre de 2026 en el texto oficial de la LISR (Cámara de Diputados, última reforma del 13 de noviembre de 2026) y en el Anexo 7 de la RMF 2026 (DOF del 9 de enero de 2026). El art. 20 del CFF se leyó en el texto oficial el 29 de diciembre.

- **Tasa**: 10 % definitivo sobre la ganancia del año (art. 129). La reforma para 2027 no toca los artículos 129 ni 142.
- **Con intermediario extranjero**: calcula la persona, no el broker, y conserva los estados de cuenta de cada mes.
- **Pérdidas**: solo se restan de ganancias del art. 129, del mismo año o de los diez siguientes, actualizadas. Si en un año se podían restar y no se restaron, se pierde el derecho por esa cantidad.
- **Cuándo**: junto con la declaración anual.
- **Dividendos extranjeros** (art. 142, fracción V): se acumulan en la anual y además pagan 10 % definitivo a más tardar el día 17 del mes siguiente al cobro, sobre lo distribuido sin incluir la retención. El impuesto retenido fuera puede acreditarse con el límite del art. 5. «El 10 % de tus dividendos», en «Ventas por ejercicio», y la hoja del mismo nombre del Excel lo calculan por mes de cobro (`portfolio/dividend_tax.py`), con el tipo de cambio publicado el día anterior y solo para lo cobrado en otra moneda. No sabe si ya se pagó ni calcula recargos.
