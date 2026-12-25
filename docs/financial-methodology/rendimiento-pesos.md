# Rendimiento en pesos y después de la inflación

Responde a «¿cuánto gané para quien gasta en pesos?» (plan §7.3 y §7.6). Código: `portfolio/pesos.py`. Se ve en Portafolio, dentro de
«Evolución de tus acciones», y en el informe.

* **Movimientos**: los mismos de la evolución en USD: valor inicial, compras, ventas, dividendos netos y valor final.
* **Resultado en pesos**: cada movimiento por el FIX de Banxico de su día. Si ese día no hubo, el último de los siete anteriores.
* **Tipo de cambio**: resultado en pesos menos la ganancia en USD al FIX final. Es lo que puso o quitó el movimiento del peso sobre el
  dinero invertido.
* **Después de la inflación**: cada movimiento en pesos se multiplica por INPC del mes final entre INPC de su mes. El resultado queda en
  pesos del final del periodo. Dentro de un mismo mes no se ajusta.
* **XIRR**: igual que en USD, sobre los movimientos en pesos o ya ajustados.

## Cada movimiento en pesos

«Movimientos» muestra junto a cada operación el FIX de su día (fecha de México) y el efectivo convertido, con dos decimales. En fin de
semana o asueto bancario vale el FIX anterior y se indica su fecha. Si falta el de un día hábil no hay cifra. Es la misma regla que usa
«Ventas por ejercicio» (`portfolio/fiscal.py`, `FixRates`).

## Límites

* El FIX es una referencia: el broker aplicó otro tipo de cambio al convertir los depósitos.
* No es la ganancia fiscal: para eso está «Ventas por ejercicio», que usa otras reglas de tipo de cambio y de INPC.
* Si falta un FIX no hay cifras en pesos; si falta un INPC no hay cifra después de inflación. El INPC de un mes se publica hacia el día 10
  del siguiente. «Traer de Banxico» descarga lo que falte y solo envía fechas.
