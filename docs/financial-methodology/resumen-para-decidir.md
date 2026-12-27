# Resumen para decidir

Sección de la ficha de cada emisora (`intelligence/decision.py`, plan 12.3). Junta en una lectura lo que ya calculan otros módulos y
deja que el usuario escriba su conclusión. No califica, no recomienda y no crea órdenes.

| Renglón | Qué muestra | De dónde sale |
|---|---|---|
| Valor estimado | Valor central y rango de la última valuación guardada, y la distancia del precio de hoy: `(valor − precio) / valor` | `valuations` |
| Frente a parecidas | P/E, EV/EBITDA y P/S, con la mediana de su giro si hay al menos tres datos | `fundamentals/multiples.py` |
| Negocio | Margen de operación, ROIC y conversión a efectivo del último ejercicio | `fundamentals/quality.py` |
| Tendencia | Último cierre frente a su media de 200 sesiones y RSI de 14 | `technical/indicators.py` |
| En tu cartera | Peso de la emisora y de su sector sobre el valor total, con efectivo, y los límites de la política que ya pasan | `intelligence/exposure.py` |

* Manda la última valuación guardada; si no dio un valor central, se dice, sin buscar otra anterior.
* Un split posterior a la valuación o a la conclusión se ajusta con `split_ratio`; lo guardado no se modifica.
* Con menos de 200 sesiones no hay media. Si falta un dato, el renglón lo dice.

**Conclusión** (`POST /api/v1/research/decisions`): observar, investigar, simular o descartar, con un porqué y, si se quiere, una
fecha para volver a verla en 1, 3, 6 o 12 meses. Guarda el precio de ese momento, no se edita ni se borra, y no se repite una idéntica
el mismo día. Al llegar la fecha aparece en «Qué revisar hoy» hasta que se guarda otra conclusión de esa emisora.
