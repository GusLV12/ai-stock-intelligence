# Paper trading (Etapa 12)

Cuenta **virtual** de práctica para medir si una idea (por ejemplo, el ranking de un experimento del Quant Lab) habría funcionado
con ejecución realista. **No hay dinero real, ni conexión con ningún broker, ni forma de enviar una orden real**: el módulo
`modules/paper` no importa red, clientes de brokers ni el libro contable (`portfolio`, `imports`), y una prueba lo verifica leyendo
el código. Tu portafolio, lotes y capa fiscal reales nunca se tocan.

## Reglas del simulador (todas explícitas)

* Solo posiciones **largas**: sin ventas en corto ni apalancamiento; el efectivo nunca queda negativo.
* **Orden a mercado**: se ejecuta al último precio conocido (el más reciente entre un precio guardado y el último cierre diario),
  con su proveedor y antigüedad, **± deslizamiento adverso** (compra más cara, venta más barata; 5 pb por defecto) y comisión
  configurable. Si el precio tiene más de 5 días, la orden se **rechaza** y queda guardada con el motivo.
* **Orden limitada**: espera y se reevalúa con `process_paper_orders` (o el botón *Reprocesar pendientes*). Con cierres diarios no se
  ven toques intradía, así que es una aproximación **optimista** de cuándo habría ejecutado; vence a los 30 días. Nunca se ejecuta
  peor que el límite.
* **Límites que pones tú** (`PUT /api/v1/paper/accounts/<id>/limits`, tarjeta *Tus límites*; sin valores por defecto). Solo frenan compras:
  vender siempre se puede. Se revisan al ejecutar, también en las órdenes limitadas, y la compra que no los cumple queda **rechazada**
  con su motivo. Cada cambio se escribe solo en el diario.
  * **Pérdida máxima al día**: valor actual de la cuenta contra el que tenía al terminar el último día anterior (hora de México, con el último
    cierre guardado), comisiones incluidas. Se mide de nuevo en cada compra: si el precio se recupera, se vuelve a poder comprar. Si falta
    un precio reciente de una posición, el de ayer también es viejo o parece haber un split, no se puede medir y no se compra.
  * **Máximo de posiciones abiertas**: emisoras distintas a la vez. Aumentar una que ya tienes no cuenta como otra.
  * **Máximo invertido**: parte del valor de la cuenta que puede estar en posiciones después de la compra; el resto queda en efectivo.
  * **Máximo por sector**: suma las emisoras del mismo grupo (`instruments/known.py`, agrupación propia y no oficial). Una emisora sin grupo
    no cuenta en este límite, y la pantalla dice cuántas son.
  * Los dos últimos usan el último precio conocido de cada posición y, si no hay, su costo. Si la cuenta los rebasa porque subió un precio,
    no se vende nada: solo se frenan las compras.
  * **Máximo por emisora**: el tope de siempre, ahora editable (35 % si se deja vacío).
  * **Pérdida máxima por operación**: cada compra necesita un **precio de salida**. Se compara con el valor de la cuenta lo que se perdería al
    vender ahí, con deslizamiento y comisiones de ida y vuelta. Si el precio cae de golpe por debajo, la pérdida real es mayor.
  * **Horario para comprar** (hora de México, dentro del mismo día): se revisa al colocar la compra. Una limitada que ya estaba puesta puede
    ejecutarse a cualquier hora, porque con cierres diarios no se sabe a qué hora habría ocurrido.
* **Precio de salida** (opcional si no hay máximo por operación): cuando el último precio llega a él o lo pasa, la pantalla lo avisa. **La app no
  vende sola.** Vale el de la compra abierta más reciente que lo tenga, y un split lo ajusta.
* Moneda igual a la de la cuenta (USD).
* Utilidad realizada con **FIFO** y comisiones incluidas. Todo con `Decimal`.
* **Splits**: al reconstruir la cuenta multiplican los títulos y dividen su costo; las órdenes guardadas no cambian. Se reconocen con
  los cierres guardados, así que hay que actualizar el historial después del split. Si el precio difiere mucho del último cierre, la
  orden nueva se rechaza y la limitada espera.
* El estado se reconstruye siempre desde las órdenes ejecutadas (única fuente de verdad). Las órdenes decididas y el diario son
  **inmutables**; las cuentas no se borran.
* Cada ejecución guarda precio de referencia, procedencia y **discrepancia (deslizamiento adverso en pb)**: así se ve cuánto se
  habría perdido en fricción respecto de lo que supone un backtest.

## Uso

* Web: `/paper` (crear cuenta, orden simulada, propuesta desde un experimento, posiciones, órdenes, curva de capital, métricas y
  diario de decisiones).
* La **propuesta desde un experimento** convierte el ranking más reciente en órdenes *propuestas* equiponderadas (con banda del 2 %
  para no operar por diferencias insignificantes y respetando el tope por emisora). Las propuestas no se ejecutan solas, y si el
  experimento no fue promovido lo dice (úsalo como ensayo, sin esperar ventaja).
* `python manage.py process_paper_orders` reevalúa las órdenes limitadas de todas las cuentas con los precios guardados
  (corre antes `refresh_market_data` o `refresh_price_history`).
* API: `/api/v1/paper/accounts…` (ver `modules/paper/api.py`). Todo requiere sesión y está aislado por usuario.

## Métricas y sus límites

Capital diario, rendimiento, caída máxima, operaciones cerradas, tasa de acierto, factor de beneficio y deslizamiento adverso medio.
El Sharpe **no se calcula** con menos de 30 observaciones diarias (sería ruido), y la tasa de acierto se marca como no concluyente
con menos de 30 operaciones cerradas. Una cuenta de práctica de semanas no prueba nada: sirve para ver el flujo, la fricción real y
tu propia disciplina, no para validar una estrategia.
