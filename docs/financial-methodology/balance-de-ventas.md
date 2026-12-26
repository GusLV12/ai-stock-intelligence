# Balance de las ventas (`portfolio/sales_review.py`)

Resume todas las ventas confirmadas del libro, por moneda. Una venta es todo lo vendido de una emisora en un día y una cuenta: el
intermediario parte una orden en varias ejecuciones.

```text
ganancia       = ingreso neto de comisión − costo contable FIFO
días           = promedio de días entre cada compra y la venta, ponderado por títulos
hoy valdrían   = títulos vendidos, en la base de precio actual × último cierre guardado
desde vender   = hoy valdrían − ingreso neto
```

* Los promedios en porcentaje son por venta, no por dinero: una venta chica cuenta igual que una grande.
* Si hubo un split después de vender, los títulos se convierten con el cierre del día de la venta. Si la diferencia no es la de un split
  claro, si no hay cierre de esa fecha o si el último tiene más de 7 días, la venta no se compara y se dice cuál es.
* Con una fecha de compra o venta estimada no se cuentan días.

Límites: solo mira lo vendido. Quien vende lo que gana y conserva lo que pierde verá muchos aciertos. No incluye los dividendos que se
habrían cobrado ni lo que se hizo con el dinero, así que no dice si vender fue buena decisión.
