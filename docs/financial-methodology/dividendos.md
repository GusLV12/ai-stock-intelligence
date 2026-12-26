# Lo que pagan tus acciones

Responde a «¿cuánto me dan mis dividendos sobre lo que me costaron?» (plan §7.6, *yield on cost*). Código: `portfolio/dividends.py`.

* **Dividendo por acción**: se deduce de los cierres guardados, sin consultar a nadie. El día ex-dividendo, la razón entre el cierre
  ajustado y el cierre cambia en `dividendo / cierre anterior`.
* **Qué cierres usa**: una sola serie por emisora, la de Quant Lab o la de Técnico; entre las que cubren el año completo, la más
  reciente. No se mezclan, porque cada descarga ajusta la suya. La de Técnico se actualiza sola al abrir Portafolio.
* **En 12 meses**: suma de los pagos con fecha ex-dividendo en los 365 días anteriores al último cierre, por los títulos de hoy. Es bruto:
  no descuenta la retención.
* **Sobre costo y sobre valor**: ese importe entre el costo y entre el valor actual. El total incluye las posiciones que no pagan.
* **Cuándo suelen pagar**: cada pago del último año, repetido 364 días después (mismo día de la semana), con el importe por acción del pago
  más reciente y los títulos de hoy; si ese último pago fue extraordinario, el estimado sale alto. Es la fecha ex-dividendo aproximada, no la de cobro ni una fecha anunciada. Lo que ya habría pasado no se muestra.
* **Cobrado cada año**: sale del libro (dividendos y retenciones confirmados), no de la deducción anterior.

## Límites

* Describe pagos pasados. Una empresa puede subir, bajar o cancelar su dividendo; un pago extraordinario también cuenta.
* Si una fecha ex-dividendo se mueve unos días entre años, la ventana puede tener un pago de más o de menos: la tabla dice cuántos hay.
* No es evaluable si falta un año de cierres, falta algún cierre ajustado o hay un salto del 20 % o más, que indica un split a medio
  ajustar. En ese caso el total no lleva porcentajes.
