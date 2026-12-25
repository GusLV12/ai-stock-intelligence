# Cuánto has ganado con cada acción

Suma, por emisora y desde el primer movimiento del libro, lo ganado en ventas, lo que sigue en cartera y los dividendos. Código:
`portfolio/results.py`. Se ve en Portafolio y en la ficha de cada acción, también en las que ya vendiste.

* **En ventas**: ingreso neto de comisión menos el costo de los lotes vendidos (FIFO).
* **Sin vender**: títulos de hoy por el último precio guardado, menos el costo que les queda.
* **Dividendos netos**: dividendos menos retenciones.
* **Todo lo que compraste**: suma de todas las compras con su comisión. El porcentaje es la ganancia total entre esa cifra.

Comprobación: ganancia total = ventas netas + valor de hoy + dividendos netos − todo lo comprado. Una prueba lo verifica con operaciones
al azar, con splits incluidos.

## Límites

* No es la ganancia fiscal: esa usa costo promedio, INPC y pesos (`costo-promedio.md`).
* El porcentaje no es un rendimiento anual ni tiene en cuenta el tiempo. Si vendes y vuelves a comprar, lo comprado crece aunque el dinero
  sea el mismo. Para el rendimiento de tu dinero están el XIRR y el TWR de «Evolución de tus acciones», que además terminan en el último día
  documentado: por eso su ganancia puede ser distinta.
* Sin el precio de una posición no hay total. Lo que dependa de movimientos estimados se marca.
* Sale del libro, no del reporte de GBM: si difieren en títulos, la ganancia sin vender también.
