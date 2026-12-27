# Dónde está el precio de cada acción

Responde a dos preguntas por emisora: en qué parte de su año está el precio y a cuánto se recupera lo que costó. Código:
`intelligence/price_range.py`. Se ve en Portafolio y en la ficha de cada acción. Solo lee cierres guardados.
El menú «Columnas» de Posiciones puede mostrar también estos datos y el sector; la elección se guarda en el navegador.

## Rango de 52 semanas

* **Máximo y mínimo**: de los cierres de las 52 semanas que terminan el día del precio, contando también ese precio. No son los máximos
  dentro del día que publican otras páginas, así que pueden diferir un poco.
* **Desde el máximo**: precio entre máximo, menos uno. La barra muestra el lugar entre el mínimo (izquierda) y el máximo (derecha).
* **Splits**: los cierres anteriores a un split se leen en la base de hoy; lo guardado no cambia.
* **Historial corto**: si empieza más de una semana tarde, se dice desde qué día hay cierres.
* **No evaluable** con menos de 20 cierres, si el último es más de una semana anterior al precio o si el precio y ese cierre difieren 1.4
  veces o más (puede ser un split que el historial aún no muestra).

## Precio en que recuperas tu costo

Costo promedio ÷ (1 − comisión). El costo es el mismo que muestra Portafolio, que ya incluye la comisión de compra. La comisión de venta es lo
que el broker cobró, en promedio, en el año más reciente con operaciones documentadas.

* Recuperarse pide más que la caída: si una acción baja 20 %, tiene que subir 25 % para volver.
* No incluye impuestos, dividendos cobrados ni el tipo de cambio: es la cifra en la moneda de la emisora.
* Es aritmética sobre el pasado. No dice si el precio llegará ahí ni qué conviene hacer.
