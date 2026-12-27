# Calculadoras

Pantalla «Calculadoras» (`modules/calculators`, `/api/v1/calculators/`). Son cuentas sobre los datos que escribe el usuario: escenarios, no pronósticos.

| Calculadora | Fórmula |
|---|---|
| CAGR histórico | (final / inicial)^(1 / años) − 1, sin depósitos ni retiros intermedios |
| CAGR proyectado | dato por acción × (1 + crecimiento)^años × múltiplo de salida, frente al precio de compra |
| Precio máximo de compra | valor futuro / (1 + rentabilidad)^años; con margen de seguridad, el menor de los dos |
| Rendimiento en pesos | (1 + rendimiento en dólares) × (dólar final / dólar inicial) − 1 |
| Tras la inflación | (1 + rendimiento) / (1 + inflación) − 1, las dos del mismo periodo y moneda |

## Datos de una emisora

En «CAGR proyectado», o desde Múltiplos en la ficha (`/calculadoras?ticker=AAA`), se pueden traer los datos guardados de una emisora (`/api/v1/fundamentals/<id>/fair-value-inputs`):

- **Se llenan** el precio y el dato por acción elegido: utilidad, flujo libre, ventas o valor en libros del último ejercicio anual. Solo aparecen los que son positivos.
- **No se llenan** el crecimiento, los años ni el múltiplo de salida: son supuestos del usuario.
- **Como referencia** se muestran su múltiplo actual, la mediana de las parecidas (si hay al menos tres), cuánto cambió ese dato por año y los dividendos por acción de 12 meses.

El crecimiento pasado es de toda la empresa, no por acción. La diferencia con lo que crece por acción depende de las recompras y de la dilución, que tiene su propia casilla.

Cambiar de emisora o de dato borra el resultado y los múltiplos de salida, porque eran de otra base (un P/E no sirve para ventas), y conserva el crecimiento y los años ya escritos.
