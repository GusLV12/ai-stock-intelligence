# Beta, caída máxima y pérdida en un día malo

Dónde: Inteligencia → Riesgo histórico. Código: `modules/intelligence/risk.py`.

- **Serie diaria:** a la cartera de hoy (pesos actuales, con el efectivo en cero) se le aplican los cambios diarios
  de la ventana, solo en las fechas que tienen todas las posiciones con historial. No es el historial real de la
  cuenta: no incluye compras, ventas ni comisiones.
- **Beta:** covarianza entre la cartera y el fondo del S&P 500, dividida entre la varianza del fondo, con al menos 60
  fechas comunes. Se usa VOO, SPY o IVV, el que tenga más cierres guardados. Sin esos cierres no es evaluable.
- **VaR 95 % a un día:** simulación histórica, sin suponer una distribución normal. Se ordenan los días y se toma el
  peor 5 % (redondeado hacia arriba); el VaR es la pérdida menor de ese grupo. Exige 100 días.
- **Expected Shortfall 95 %:** el promedio de ese mismo grupo. Siempre es igual o mayor que el VaR.
- **En dinero:** el porcentaje por el valor total actual en USD, con efectivo.
- **Mayor caída de la cartera de hoy:** se encadenan los cambios de la serie diaria y se mide la mayor bajada desde un
  máximo anterior, con sus fechas. No es la caída que tuvo la cuenta. Supone los pesos actuales todos los días.
- **Límite de la política:** la «caída máxima tolerable» solo se compara con esa cifra; no ordena vender.
- **Parte del riesgo:** peso de la emisora por su covarianza con la cartera, entre la varianza de la cartera. Suma
  100 % entre las posiciones con historial; una parte negativa reduce los altibajos.

## Límites

- El VaR no es la pérdida máxima: dice que uno de cada veinte días fue igual o peor.
- Solo conoce lo que ocurrió en la ventana. Si no hubo una crisis, no la refleja; compara un año con cinco.
- No se calcula al 99 %: con un año quedarían dos o tres días, demasiado pocos.
- Si las posiciones con historial cubren menos del 80 % de lo invertido, la app avisa de que las medidas son parciales.
