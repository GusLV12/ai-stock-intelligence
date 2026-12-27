# Estados financieros anuales

De ellos salen los múltiplos, los comparables, el F-Score del Screener y los datos que se pueden copiar a Fair Value.

## De dónde salen

| Fuente | Cuándo se usa | Límites |
|---|---|---|
| CSV, Excel o captura | Lo que cargue el usuario | Nunca se reemplaza con datos de Yahoo |
| SEC EDGAR | Si `SEC_CONTACT` está en el `.env` | Solo informes 10-K en US-GAAP |
| Yahoo (no oficial) | En los demás casos, si está encendido en Ajustes | Unos cuatro ejercicios; puede cambiar o fallar sin aviso |

Se consultan las acciones y los ADR visibles del catálogo, una vez cada 30 días: al terminar la descarga diaria de cierres
y al abrir Fair Value o el Screener. A Yahoo solo se envía el símbolo. Si una emisora no tiene estados, se guarda el motivo.

## Cómo se leen los de Yahoo

* **Ingresos** = utilidad bruta + costo de ventas. El «ingreso operativo» de Yahoo no siempre es el total: solo se usa si
  coincide con esa suma (±1 %) en otro ejercicio de la misma emisora. Si no se puede comprobar, queda vacío.
* **EBITDA** = utilidad de operación + depreciación y amortización.
* **Acciones** = en circulación al cierre, no diluidas. En empresas con varias clases puede faltar alguna. Vienen ajustadas
  por los splits conocidos al descargarlas; un split posterior se ajusta con los cierres guardados.
* **Cierre del ejercicio** redondeado a fin de mes y **sin fecha de publicación**: una corrida del Screener «hasta una fecha»
  no usa estos datos, porque no se puede probar que ya eran públicos.

## Últimos 12 meses

La misma consulta a Yahoo trae los resultados de los últimos 12 meses y el balance del trimestre más reciente. Con ellos se
calculan los múltiplos de la ficha, los comparables, Fair Value → «Múltiplos de tus acciones» y el P/E del Perfil.

* Se usan solo si son posteriores al último ejercicio (45 días o más) y tienen menos de 270 días. Si no, vale el ejercicio.
  La pantalla dice cuál de los dos es y hasta qué día llega.
* El balance puede ir un trimestre detrás de los resultados; con más de 200 días de diferencia no se usan.
* El ROE divide entre el promedio del capital de ese balance y el de un año antes.
* Solo se guarda la descarga más reciente. El **Screener**, la calidad del negocio y los datos que se copian a Fair Value siguen
  usando ejercicios completos, que sí tienen versión.
* En las empresas que crecen o caen rápido, los dos P/E pueden ser muy distintos.

## Calidad del negocio (`fundamentals/quality.py`)

| Medida | Cálculo |
|---|---|
| Margen operativo | Utilidad de operación / ingresos |
| ROIC | Utilidad de operación × (1 − 21 %) / promedio de (capital contable + deuda − efectivo) |
| Efectivo sobre utilidad | Flujo operativo / utilidad neta, si fue positiva |
| Años de deuda | (Deuda total − efectivo) / EBITDA; cero si tiene más efectivo que deuda, vacío si debe y su EBITDA no es positivo |
| Razón corriente | Activo circulante / pasivo circulante |
| Dilución | Acciones / acciones del año anterior − 1, sin contar splits |
| Crecimiento de la utilidad por acción | (1 + cambio de la utilidad neta) / (1 + dilución) − 1; vacío si el año anterior no hubo utilidad |
| Crecimiento del flujo libre | Flujo libre / el del año anterior − 1; vacío si el anterior no fue positivo |

* El 21 % es un supuesto fijo para todas (tasa federal de EE. UU.), no lo que pagó cada una. Una pérdida no recibe descuento.
* El ROIC queda vacío si el capital invertido no llega al 10 % de los activos: con mucho efectivo o capital negativo saldría enorme sin
  significar nada. No resta inversiones, solo efectivo, así que sale algo bajo en empresas con muchas inversiones.
* Los años de deuda no restan inversiones de corto plazo: exageran la deuda de quien guarda ahí su dinero.
* Ni la deuda ni la razón corriente se comparan entre giros distintos: una tienda cobra antes de pagar y puede vivir con menos de 1.
* En los bancos solo se muestran la dilución y el crecimiento de la utilidad por acción.

## Filtros del Screener

Además del F-Score, margen, deuda, crecimiento y flujo: P/E, ROIC, margen de operación, crecimiento de la utilidad por acción y del flujo libre, dilución, valor de mercado y volumen diario en USD, sector y país de
la sede (agrupación propia, en `instruments/known.py`). Un dato que falta no aprueba. Una empresa que perdió dinero **no cumple** un P/E
máximo: ahí no falta el dato. El volumen es el promedio negociado en las últimas 20 sesiones guardadas. En una corrida con fecha pasada
no se usa el tipo de cambio de hoy.

## Otra moneda

Si la empresa no informa en dólares, el precio se convierte a su moneda con el último tipo de cambio guardado (de diez días
como máximo). Sin él solo salen los múltiplos que no usan el precio. En un ADR se usa cuántas acciones ordinarias representa.

## Fair Value

«Usar estos datos» copia el flujo de caja libre (operativo menos inversión), la deuda neta, las acciones, la utilidad por
acción y el P/E de los comparables, si hay al menos tres. El flujo libre ya descuenta intereses, así que se queda algo corto
frente al FCFF. **El crecimiento, el WACC y los años son supuestos del usuario**: solo se muestra el crecimiento pasado.
