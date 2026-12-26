# Cambio del día y exposición por sector

## Cambio del día (`portfolio/day_change.py`)

```text
cambio = títulos de hoy × (precio observado − cierre de la sesión anterior)
%      = cambio / (títulos de hoy × cierre de la sesión anterior)
```

* La sesión es la fecha del precio en Nueva York. Si el reporte se bajó en fin de semana, en asueto o antes de abrir, su precio es
  todavía el último cierre: se muestra el cambio de esa última sesión, con su fecha.
* El cierre anterior sale de los cierres guardados, en la base de precio actual si hubo un split, y puede tener hasta 5 días naturales.
* Una posición sin cierre comparable, de otra sesión o con un salto de 1.4 veces o más (posible split) queda sin cifra. El total solo se
  muestra si todas las posiciones se miden en la misma sesión; si no, se dice cuáles faltan.

Límites: una compra de ese día cuenta como si ya se tuviera, y un dividendo que se descuenta del precio aparece como baja.

## Sectores (`instruments/known.py`, `intelligence/exposure.py`)

Agrupación propia de la app para juntar negocios parecidos; no es GICS ni SIC. El peso se calcula sobre el valor total, **con efectivo**,
para compararlo directo con el máximo por sector de la política.

* Los fondos de metales van en «Oro y plata». Los demás fondos van en «Otros fondos»: no se reparten entre los sectores de lo que contienen.
* «Otros fondos», «Sin clasificar», cripto y efectivo no son sectores y no cuentan para el máximo por sector.
* Una emisora nueva sale en «Sin clasificar», con aviso, hasta agregarla en `PEER_GROUPS`. Ese grupo también define sus comparables.
