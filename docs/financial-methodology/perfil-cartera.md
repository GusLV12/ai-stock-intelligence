# Perfil de la cartera

Pestaña «Perfil» de Inteligencia (`intelligence/profile.py`, plan 8.3). Describe las empresas que se tienen hoy con lo ya guardado: no
consulta proveedores y no dice qué comprar o vender.

| Dato | Cómo se calcula |
|---|---|
| País | Sede principal, en `instruments/known.py`. No es de dónde vienen sus ventas |
| Tamaño | Valor de mercado en USD: muy grandes desde 200 mil millones, grandes desde 10 mil, medianas desde 2 mil |
| P/E y P/S | Valor de las acciones entre la parte de utilidades (o ventas) que les toca |
| Crecimiento | Ingresos del último ejercicio frente al anterior, ponderado por el valor de cada posición |
| Impulso | Rendimiento con dividendos de hace 12 meses a hace 1 mes, ponderado, junto al del fondo del S&P 500 |
| Solidez | Margen, ROIC, años de deuda y razón corriente de cada empresa en su último ejercicio (`estados-financieros.md`) |

```text
P/E de la cartera = Σ valor / Σ (valor × utilidad / valor de mercado)
```

## Supuestos

* Las pérdidas **restan** en el P/E. Promediar los P/E de cada emisora las escondería, porque una empresa que pierde no tiene P/E. Si en
  conjunto pierden, no hay P/E.
* Una emisora sin utilidad, ingresos o valor de mercado conocidos queda sin dato, no en cero.
* Cada promedio dice qué emisoras faltan. Con menos del 75 % del valor en empresas no se muestra.
* El crecimiento dice qué emisora aporta más: una sola con un año excepcional puede mover todo el promedio.
* El impulso mide a todas entre las mismas fechas. Usa las posiciones de hoy, así que no es la ganancia del usuario; además favorece a lo
  que se compró después de subir.
* Los fondos no se reparten entre países, tamaños ni empresas. El efectivo va aparte.
* El P/E y el P/S usan los últimos 12 meses si se conocen; el crecimiento y la solidez, ejercicios completos. Los límites de la fuente están en `estados-financieros.md`.
