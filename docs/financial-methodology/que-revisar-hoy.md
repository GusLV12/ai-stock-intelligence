# Qué revisar hoy

Sección de Portafolio que reúne avisos que ya calculan otras pantallas (`intelligence/attention.py`). Solo lee lo guardado: no
consulta proveedores, no marca alertas como cumplidas y no dice qué comprar o vender. Sin avisos, la sección no aparece.

| Aviso | Cuándo aparece | De dónde sale |
|---|---|---|
| Alerta | Se cumplió en los últimos 7 días, o se cumple con el último precio o cierre guardado | `technical/alerts.py` |
| Límite de la política | El peso de una emisora, clase o sector pasa del máximo, o el efectivo queda bajo el mínimo | `intelligence/exposure.py` |
| Revisar la política | Ya pasaron los meses que el usuario puso para revisarla, desde que guardó su última versión | `intelligence/attention.py` |
| Volver a ver una emisora | Ya llegó la fecha que el usuario puso en su última conclusión de esa emisora | `intelligence/decision.py` |
| Movimiento fuerte | La emisora cambió 5 % o más en su última sesión, y esa sesión es de hace 4 días o menos | `portfolio/day_change.py` |
| Títulos distintos | El último reporte de GBM y el libro no coinciden | `imports/snapshots.py` |
| 10 % de dividendos | Vence en los próximos 10 días (siempre es el día 17) | `portfolio/dividend_tax.py` |
| Cierre del año | Del 15 al 31 de diciembre, si hay ganancias en ventas de acciones y pérdidas sin vender | `portfolio/year_end.py` |
| Ejercicio declarado que cambió | Un año marcado como declarado ya no da las mismas cifras | `portfolio/tax_years.py` |
| Declaración anual | En abril, si el año anterior tuvo ventas o dividendos y no está marcado como declarado | `portfolio/tax_years.py` |

## Supuestos

* El 5 %, los 7, 4 y 10 días y el 15 de diciembre son valores fijos de la app, elegidos para no llenar la pantalla. No son una
  medida de riesgo.
* Una emisora con movimientos en el libro posteriores al reporte no se compara: es normal que difiera hasta el siguiente reporte.
  Tampoco se compara si el libro está vacío o si hay dos reportes con la misma hora.
* Si falta el efectivo de alguna cuenta no se evalúa el mínimo de efectivo, igual que en Inteligencia.
* La app no sabe si un impuesto ya se pagó. Las cifras fiscales son de referencia; se confirman con un contador.
* Que no haya avisos no significa que no haya riesgos: solo que ninguna de estas condiciones se cumple.
