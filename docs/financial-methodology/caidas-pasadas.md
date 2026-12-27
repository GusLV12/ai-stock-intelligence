# Si se repitiera una caída del mercado

`intelligence/past_falls.py`, en Inteligencia → Escenarios (`GET /api/v1/portfolio/past-falls`). Solo lee.

## Caídas reales

- Se buscan en los cierres guardados del fondo que sigue al S&P 500, hasta cinco años atrás.
- Una caída va del máximo al cierre más bajo antes de recuperar ese máximo. Cuentan las de 8 % o más; se muestran las cinco más hondas.
- A cada posición de hoy se le aplica el cambio de su propio cierre entre esas dos fechas, ajustado por splits. El punto más bajo es el del índice: una emisora pudo caer más antes o después.
- Si no hay cierres de esas fechas (a una semana como máximo), se supone la caída del índice por su beta y se marca «Estimada». Sin beta medible se supone 1.

## Si el índice cayera 10, 20 o 30 %

Cada posición cambia según su beta de todo el historial guardado. Ninguna pierde más de lo que vale. En una caída fuerte las acciones suelen moverse más juntas, así que puede quedarse corta.

## Lo que no dice

- No es una predicción ni una probabilidad.
- No incluye dividendos, comisiones, impuestos ni el cambio del dólar. El efectivo no cambia.
- Usa lo que se tiene hoy: son empresas que ya sobrevivieron a esas caídas, y eso lo hace favorable.
