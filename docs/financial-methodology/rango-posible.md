# Rango posible de la cartera

Responde a «¿entre cuánto y cuánto podría valer lo que tengo?». Dónde: Inteligencia → Rango posible, y «¿Y si no crece parejo?» en
Meta de inversión. Código: `modules/intelligence/outlook.py` (cálculo) y `outlook_api.py` (`GET /api/v1/portfolio/outlook`).
Es el escenario probabilístico del plan 8.5; va separado de los cambios supuestos de «Escenarios», que son deterministas.

## Método

- **Serie:** a la cartera de hoy (pesos actuales, efectivo sin cambio) se le aplican los cambios de precio del mismo día de todas sus
  emisoras. Así se conserva cómo se mueven juntas, sin suponer una distribución ni correlaciones. Exige 252 cambios comunes.
- **Caminos:** 5,000, armados con bloques de 21 sesiones seguidas elegidos al azar, uno por mes (remuestreo circular por
  bloques). El bloque conserva las rachas de días agitados. La semilla es fija: los mismos datos dan el mismo resultado.
- **Rendimiento:** el promedio del pasado **no se usa**. Las emisoras de hoy se eligieron sabiendo cómo les fue, y repetir esa
  ganancia inflaría el rango. Se resta el promedio logarítmico y se suma el del rendimiento anual que pone el usuario (0 % al empezar).
- **Rango:** percentiles 10 y 90 (8 de cada 10 caminos), 25 y 75 (la mitad) y 50 (central).
- **Caída:** parte de los caminos que en algún momento baja, desde su máximo, lo que marca la política (20 % si no hay).
  Se mide con cierres diarios, dentro de cada bloque y entre bloques.
- **Sin historial:** si una emisora tiene menos de un año de cierres, se supone que se mueve como las demás y se nombra. Si
  suman más del 20 % de lo invertido, no se calcula.

## Prueba

Para 1 y 3 meses, en cada fecha del pasado se arma el rango **solo con los días anteriores** (252 como mínimo) y se cuenta si lo que
ocurrió después quedó dentro. Los periodos no se enciman. Con 10 pruebas o más se compara con el 80 % esperado mediante una prueba
binomial de dos colas al 5 %. No rechazarlo no demuestra que el rango sea correcto, solo que no lo contradice.

## Meta con altibajos

Usa los mismos bloques con cada rendimiento de la meta y suma la aportación al cierre de cada mes. Da el rango y la parte de los
caminos que tiene la meta **al llegar la fecha**: 2,000 caminos hasta 10 años y 1,000 después.

## Límites

- No es la probabilidad real: depende del rendimiento supuesto y de que el futuro se parezca a la ventana. Una crisis que no esté en
  ella no aparece; los meses se sortean por separado, así que una caída larga solo sale por azar.
- La prueba usa las acciones que se tienen hoy, elegidas después: es más favorable que haberla hecho entonces. A más de tres meses
  no hay periodos suficientes para probar.
- Supone los pesos de hoy todos los días. No incluye aportaciones (salvo en la meta), comisiones, impuestos, dividendos ni dólar.
