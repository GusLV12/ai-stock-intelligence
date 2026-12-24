# Rendimiento de una emisora

Dónde: ficha de cada acción, sección «Rendimiento». Código: `modules/intelligence/performance.py`.

- **Solo precio:** cierre final entre cierre inicial, menos uno, con los splits ya ajustados.
- **Con dividendos:** cada pago se deduce del cierre ajustado y se reinvierte el día ex-dividendo al cierre, antes de
  impuestos y comisiones.
- **Por año (CAGR):** `(1 + rendimiento)^(365.25 / días) − 1`, solo en periodos de más de un año.
- **S&P 500:** el mismo cálculo con VOO, SPY o IVV, entre las mismas fechas. Si su historial no llega, no se muestra.
- **Inicio del periodo:** el último cierre en la fecha o antes, a siete días como máximo. Si no lo hay, el periodo se omite
  y se dice cuál falta.
- **Fuente:** una sola tabla y proveedor por emisora; no se descarga nada.

No es la ganancia del usuario: supone comprar al inicio y no mover nada. Tampoco incluye el tipo de cambio.
