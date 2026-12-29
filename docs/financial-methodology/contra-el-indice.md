# Yo contra el S&P 500

Pantalla `/indice`. Responde a «¿mis decisiones le ganan al índice y cuáles lo explican?». Código: `portfolio/versus_index.py` y
`portfolio/market_adjusted.py` (`GET /api/v1/portfolio/versus-index`). Solo usa el libro y los cierres guardados; no descarga ni escribe.

* **Total y por emisora**: es la comparación de «Cuánto has ganado con cada acción» (`ganancia-por-accion.md`).
* **Por año**: cada parte de un lote cuenta desde el cierre del año anterior, o desde su compra, hasta que se vendió, hasta el cierre del
  año o hasta hoy. El mismo importe entra y sale del fondo en esas fechas, y se suman los dividendos netos cobrados ese año. Tu ganancia de
  los años suma la total. Si el último cierre de una emisora en el año es anterior al 31, el fondo se mira ese mismo día. La del fondo no exactamente, porque cada año vuelve a empezar con lo que valían tus acciones.
* **Cada compra**: valor de la acción con sus dividendos después de 1, 3 y 6 meses entre lo pagado (con comisión), menos lo que cambió el
  fondo. Mide la decisión de comprar, así que no importa si ya se vendió. Se agrupan las compras del mismo día y emisora. Cuentan las
  de los PDF que esperan a otro estado; no cuentan las estimadas, los saldos de apertura ni los fondos del S&P 500.
* **Tipo de compra**: primera (no la tenías), o añadida por debajo o por encima de tu costo promedio de ese momento.
* **Mismo movimiento de mercado**: con los cambios diarios de «Evolución de tus acciones», beta = covarianza entre varianza del índice. «El
  índice con ese movimiento» encadena beta × índice, y lo que añadiste es la diferencia. El intervalo es la media diaria de lo que no
  explica el índice ± 1.96 errores estándar, por 252. Si incluye el cero, no se distingue de la suerte.
* **Parte en el índice**: en dinero, cada compra se reparte entre la acción y el fondo; en rendimiento y caída, la proporción se ajusta cada
  día, sin costos.

## Límites

* Describe el pasado: no recomienda ni asegura que se repita.
* Muchas compras coinciden en fechas y emisoras, así que no son pruebas independientes. Con pocas, el porcentaje dice poco.
* Lo comprado con fecha estimada entra al fondo en esa fecha, así que la ventaja de esas emisoras es aproximada y se marca.
* El rendimiento diario da el mismo peso a los días con poco dinero que a los de mucho. No descuenta la tasa libre de riesgo.
* Tus acciones y el fondo se miden al cierre del último día del fondo: lo que se hayan movido después no cuenta. Cada compra
  empieza el día en que se pagó y termina el mismo día para la acción y el fondo.
* No incluye impuestos. Los dividendos del fondo van antes de retención y los tuyos después: favorece un poco al fondo.
* **No evaluable** por año si hay un saldo de apertura, si faltan cierres del fondo o el cierre de una emisora al terminar un año. También
  si hay un split registrado posterior a sus últimos cierres guardados.
