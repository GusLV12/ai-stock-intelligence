# Comparar emisoras

Pestaña «Comparar» de Técnico: hasta cuatro emisoras y el S&P 500 en una misma gráfica. Código: `intelligence/compare.py`.

* **Mismo inicio**: todas parten de 0 % en el primer día del periodo en que todas tienen cierre, y solo se usan los días que comparten.
  Si una empieza más tarde o termina antes, recorta a las demás y la pantalla dice cuál.
* **Con dividendos**: cada dividendo, deducido del cierre ajustado, se reinvierte ese día, antes de impuestos y comisiones. Sin la casilla se
  compara solo el precio, con los splits ya ajustados. Es el mismo cálculo que «Rendimiento» en la ficha de cada emisora.
* **S&P 500**: un fondo que lo sigue (VOO, SPY o IVV), el que tenga más historial guardado.
* **Por año**: solo si el periodo pasa de un año. **Mayor caída**: del punto más alto al más bajo que le siguió dentro del periodo.
* **Moneda**: cada emisora en la suya, sin convertir.

Lee cierres guardados y no descarga nada: a la que le falten hay que abrirla antes en Técnico. No es el resultado de tus compras (eso está en
[`ganancia-por-accion.md`](ganancia-por-accion.md)) ni una predicción.
