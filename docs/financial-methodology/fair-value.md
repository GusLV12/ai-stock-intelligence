# Métodos de Fair Value

Todo resultado depende de los supuestos del usuario: no es un precio verdadero ni una predicción. El código está en
`valuations/engine.py` (fórmulas) y `valuations/fair_value.py` (qué método aplica a cada instrumento).

| Método | Fórmula | Para qué sirve |
|---|---|---|
| DCF | Flujo libre descontado al WACC, más valor terminal | Empresas no financieras |
| DDM | `D1 / (r − g)`; opcional, un crecimiento inicial distinto durante unos años | Empresas con dividendos sostenibles |
| Múltiplos | Métrica × mediana de los comparables; en EV/EBITDA se resta la deuda neta | Contraste, nunca como único método |
| Retorno sobre capital | Valor en libros + ganancias por encima del costo de capital | Bancos |

## Retorno sobre capital

```text
exceso_t = (ROE − r) × capital_(t−1)
capital_t = capital_(t−1) × (1 + ROE × (1 − reparto))
valor = capital_0 + Σ exceso_t / (1 + r)^t + exceso_n × w / (1 + r − w) / (1 + r)^n
```

* Si el banco gana justo su costo de capital (`ROE = r`), vale su capital contable.
* `w` es la parte del exceso que conserva cada año después del periodo. Vacío equivale a 0: el exceso termina ahí.
* El **ROE implícito** es el que justificaría el precio con los demás supuestos; se busca entre 0 y 100 %.
* **No revisa** capital regulatorio, calidad de la cartera, provisiones ni solvencia.

## Qué se copia y qué no

«Usar estos datos» copia lo publicado: flujo libre, deuda neta, acciones, valor en libros (en bancos) y, con al menos tres
comparables, el múltiplo elegido. El ROE, el crecimiento y los dividendos pasados solo se muestran: los futuros son supuestos del
usuario. El ROE pasado es utilidad / capital contable promedio de los dos cierres.

Solo hay valor central si los métodos difieren menos de 1.5 veces entre sí.
