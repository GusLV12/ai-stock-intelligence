# Lo que te cobra el broker

Código: `portfolio/broker_costs.py`. Pantalla: Movimientos, «Lo que te cobra tu broker». API: `GET /api/v1/portfolio/broker-costs`.

## Comisiones

Suma las comisiones de las compras y ventas vigentes del libro, por año (hora de México) y por moneda, y las divide entre lo comprado
y vendido. Ya están descontadas de las ganancias que muestra la app.

- No cuenta los saldos de apertura ni lo revertido.
- Las operaciones estimadas a partir de un reporte no traen comisión: se dicen aparte y no bajan el porcentaje.
- No cuenta las operaciones leídas de un PDF que todavía no entran al libro.

## Cambio de pesos a dólares

El estado de cuenta solo trae los dólares. Los pesos los escribe el usuario en `ExchangedPesos`, una nota ligada al depósito o retiro que
no cambia el movimiento, el efectivo ni ninguna otra cifra.

- Dólar aplicado = pesos / dólares.
- Costo de un depósito = pesos pagados − dólares × FIX. Costo de un retiro = dólares × FIX − pesos recibidos.
- El porcentaje total es la suma de los costos entre la suma de los importes al FIX, no un promedio de porcentajes.
- Usa el FIX del día del cambio. Sin esa fecha usa el del registro de los dólares, que puede ser posterior.
- Sin FIX guardado para ese día no hay costo ni entra al total.
- Rechaza un dólar a más de 15 % del FIX y una fecha a más de 31 días del movimiento: son errores al teclear.

El FIX es una referencia para comparar, no un precio al que el broker deba vender. La diferencia es lo que costó cambiar el dinero.
