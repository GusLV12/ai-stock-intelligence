# Meta de inversión

Responde a «si aporto esto cada mes, ¿hasta dónde llegaría y cuándo?». Código: `intelligence/goal.py` (cálculo) y
`intelligence/goal_api.py` (`GET`, `PUT` y `DELETE` en `/api/v1/portfolio/goal`). Se guarda una sola meta por usuario.

* **Punto de partida**: posiciones de hoy más el efectivo reportado, igual que en Inteligencia. En pesos se convierte con el último
  USD/MXN guardado. Si falta un precio o el tipo de cambio no hay escenarios y se dice cuál falta; si falta el efectivo de una cuenta, se avisa.
* **Plazo**: meses entre el mes actual (hora de México) y el de la meta, de 1 a 600.
* **Crecimiento**: tasa mensual equivalente a la anual, `(1 + r)^(1/12) − 1`. La aportación entra al cierre de cada mes y no cambia:

  ```text
  final = inicial · (1 + r)^(n/12) + aportación · ((1 + m)^n − 1) / m      (m = tasa mensual; con m = 0, aportación · n)
  ```

* **Aportación para llegar a tiempo**: la misma fórmula despejada; cero si lo que ya hay alcanza.
* **Rendimiento necesario**: el anual constante con el que se llega justo a la meta, por bisección entre 0 y 100 %.
* **Mes en que se llega**: el primero en que el saldo alcanza la meta, hasta 50 años.
* **Dinero de hoy**: si se pone una inflación, divide el resultado entre los precios acumulados. No cambia la meta ni el avance.

**Límites.** Los rendimientos y la inflación los supone el usuario; los valores iniciales (0, 5 y 10 %) no son una expectativa. Un
rendimiento constante no existe: el orden de las subidas y bajadas cambia el resultado. No incluye impuestos, comisiones ni cambios
futuros del dólar. Es un escenario, no una predicción ni una recomendación.
