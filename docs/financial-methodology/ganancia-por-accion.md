# Cuánto has ganado con cada acción

Suma, por emisora y desde el primer movimiento del libro, lo ganado en ventas, lo que sigue en cartera y los dividendos. Código:
`portfolio/results.py`. Se ve en Portafolio y en la ficha de cada acción, también en las que ya vendiste.

* **En ventas**: ingreso neto de comisión menos el costo de los lotes vendidos (FIFO).
* **Sin vender**: títulos de hoy por el último precio guardado, menos el costo que les queda.
* **Dividendos netos**: dividendos menos retenciones.
* **Todo lo que compraste**: suma de todas las compras con su comisión. El porcentaje es la ganancia total entre esa cifra.

Comprobación: ganancia total = ventas netas + valor de hoy + dividendos netos − todo lo comprado. Una prueba lo verifica con operaciones
al azar, con splits incluidos.

## Cuando hay un split

Los títulos del libro solo cambian al registrar el split, y el precio puede ser de antes o de después. Código: `portfolio/ledger_price.py`;
lo usan también la vista del libro, «Antes de cerrar el año», Inteligencia y «Yo contra el S&P 500».

* **Registrado y con precio anterior**: el precio se divide entre la proporción del split.
* **Los cierres muestran un split que el libro no tiene**: no hay ganancia de esa emisora ni total, y se dice que falta registrarlo. No se
  ajusta solo, porque podría contar dos veces títulos ya registrados de otra forma.
* **El precio salta como un split y los cierres aún no lo muestran**: tampoco hay cifra hasta tener el siguiente cierre. Una caída real de ese
  tamaño (más o menos un 30 % o más en un día) también queda en espera. No se aplica a un precio escrito a mano ni si el último cierre tiene más
  de 7 días.

## Frente al S&P 500

Responde a «¿me habría ido mejor con ese dinero en el índice?», acción por acción. Código: `portfolio/stock_benchmark.py`.

* **Método**: el costo de cada compra (con comisión) entra a VOO ese día y sale el día en que se vendió esa parte, por lotes FIFO. Lo que no
  se ha vendido sigue en el fondo hasta su último cierre guardado. Diferencia = tu ganancia al cierre de ese mismo día menos la del fondo.
* **El mismo día**: el fondo suele ir un día atrás del precio de tus acciones. Sin igualarlos, un mal día de mercado parecería una derrota
  tuya. Lo comprado después de ese día cuenta cero en los dos, y lo vendido después se valora a ese cierre. Si una emisora no tiene cierre
  de ese día se usa su último precio y se dice.
* **Suma**: como va por lotes, las emisoras suman lo mismo que el total.
* **Medida**: cierre ajustado de VOO (o SPY, o IVV), que reinvierte sus dividendos antes de impuestos y no paga comisión. Los tuyos cuentan
  netos y sin reinvertir: la comparación favorece un poco al fondo. Por eso haber tenido el propio VOO da una diferencia pequeña, no cero.
* **Otra cifra parecida**: «Evolución de tus acciones» compara la cartera entera con otro método (retiros en proporción a la cartera) y
  termina en el último día documentado, así que su diferencia no es la misma.
* **No evaluable** si faltan cierres del fondo desde tu primera compra, si hay un saldo de apertura (no se sabe cuándo se compró) o si falta el
  precio de la acción. Solo se comparan compras en dólares.

## Cuánto dinero has metido

Arriba, en el resumen de Portafolio, junto a la ganancia total. Código: `portfolio/contributed.py`.

* **Has metido**: depósitos menos retiros del libro. Los dividendos no cuentan, porque no salieron de tu bolsillo.
* **Estimado**: si las compras superan al efectivo que explican los movimientos, falta registrar una aportación. Es el saldo negativo
  final del libro, por cuenta, y se dice aparte. Un faltante de unos días no cuenta: el broker registra algunos depósitos después de la
  compra. Hasta 5 centavos es redondeo. Si una aportación falta y a la vez sobra efectivo sin invertir, no se detecta: para eso está
  «Cuadre de efectivo».
* **Porcentaje**: ganancia total entre lo metido. No es anual ni tiene en cuenta el tiempo.
* **En pesos**: solo los depósitos y retiros registrados, cada uno al FIX de su día. No son los pesos que cobró el broker.
* **No evaluable** si el libro empieza con un saldo de apertura o si una cuenta con compras no tiene depósitos.

Comprobación: lo metido más la ganancia total es igual al valor de las posiciones más el efectivo sin invertir.

## Límites

* No es la ganancia fiscal: esa usa costo promedio, INPC y pesos (`costo-promedio.md`).
* El porcentaje no es un rendimiento anual ni tiene en cuenta el tiempo. Si vendes y vuelves a comprar, lo comprado crece aunque el dinero
  sea el mismo. Para el rendimiento de tu dinero están el XIRR y el TWR de «Evolución de tus acciones», que además terminan en el último día
  documentado: por eso su ganancia puede ser distinta.
* Sin el precio de una posición no hay total. Lo que dependa de movimientos estimados se marca.
* Sale del libro, no del reporte de GBM: si difieren en títulos, la ganancia sin vender también.
