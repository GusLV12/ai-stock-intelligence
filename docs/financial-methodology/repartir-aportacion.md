# Repartir una aportación

Responde a «si meto esta cantidad, ¿cuánto tocaría a cada acción que ya tengo?». Se ve en Inteligencia, «Aportar y rebalancear». Código:
`intelligence/contribution.py`. Solo calcula: no guarda, no compra y no elige emisoras.

## Los tres repartos

* **Como está hoy**: en proporción a lo que vale cada posición. Los pesos entre ellas no cambian.
* **Lo mismo a cada una**: la aportación entre el número de emisoras.
* **Primero las más pequeñas**: sube a las que menos valen hasta emparejarlas entre sí o agotar el dinero. Una posición es pequeña porque se
  compró poco o porque bajó; el cálculo no distingue los casos ni dice si conviene comprarla.

Se puede limitar a algunas emisoras de las que ya se tienen.

## Cómo se calcula

* **Precios**: los que ya usa Inteligencia, con su antigüedad. Una posición sin precio en USD queda fuera y se dice cuál.
* **Pesos a dólares**: con el tipo de cambio guardado, que no es el del broker. Sin él, solo se acepta la aportación en USD.
* **Comisión**: el porcentaje que cobró el broker en el año más reciente con operaciones documentadas. Se aparta de la aportación.
* **Títulos**: se redondean hacia abajo a la fracción de cada emisora; lo que sobra se queda sin invertir.
* **Efectivo**: el que ya hay no se usa, pero cuenta en los pesos.
* **Política**: si hay una guardada, avisa de los límites que se empezarían a incumplir.

Los pesos de «antes» y «después» son sobre el valor total. No incluye impuestos.
