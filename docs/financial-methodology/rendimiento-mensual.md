# Rendimiento por mes y por año

Detalle de «Evolución de tus acciones» (`portfolio/monthly.py`); aparece en Portafolio («Mes por mes») y, por año, en el informe.
Usa los mismos días, cierres y movimientos que la evolución, sin efectivo y en la moneda original.

Para cada día con cierre:

```text
base      = valor del cierre anterior + compras del día (con comisión)
después   = valor del cierre + ventas del día (menos comisión) + dividendos netos
resultado = después − base
factor    = después / base        (sin dato si no se tenía ninguna acción)
```

* **Resultado del mes**: suma de los resultados diarios. Los meses suman exactamente el resultado del periodo.
* **Tus acciones (TWR)**: producto de los factores del mes, menos 1. Encadenados dan el TWR del periodo.
* **S&P 500**: cambio del cierre ajustado del fondo (`comparacion-indice.md`) entre los mismos días.
* Un mes se compara con el índice solo si hubo acciones y hay cierres del fondo. Un mes sin acciones sale sin rendimiento.
* Los meses ganados y los que superan al índice se cuentan con las cifras a dos decimales que se muestran: un empate no cuenta.

Límites: el primer y el último mes solo cuentan los días del periodo. El porcentaje pesa igual con poco que con mucho dinero: un mes de
los primeros, con una cartera pequeña, puede ser el mejor en porcentaje y casi no mover el resultado. Describe el pasado y no incluye impuestos.

## Año por año

La sección «Año por año» de Portafolio (`portfolio/by_year.py`, `GET /api/v1/portfolio/by-year`) reúne lo de cada año:

* **Dinero, según el libro:** depósitos menos retiros, compras, ventas, dividendos ya sin retención y comisiones. El año es
  el de la fecha en México. Un saldo de apertura no cuenta como compra.
* **Ganado al vender:** lo recibido menos el costo FIFO, con comisiones. No es la ganancia fiscal.
* **Resultado, TWR y S&P 500:** los mismos de la evolución, que terminan en el último movimiento documentado. La ficha dice
  desde o hasta qué día cuentan cuando no cubren el año completo, y no aparecen si no son evaluables.

Los movimientos estimados sí se incluyen y se avisan. Las operaciones de los PDF que esperan en la bandeja cuentan en el
resultado, pero no en las compras ni en las ventas: la sección dice cuántas faltan.
