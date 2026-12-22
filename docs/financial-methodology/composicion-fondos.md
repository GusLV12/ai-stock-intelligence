# Composición de los fondos

Suma lo que se tiene de cada empresa de dos formas: directamente y dentro de los fondos (ETF).

* **Fuente:** el archivo CSV o XLSX que publica la emisora del fondo. Lo descarga y lo sube el usuario; la app no consulta ninguna página ni redistribuye esos datos.
* **Cálculo:** peso indirecto = peso del fondo en la cartera × peso de la empresa en el fondo. Se suman todos los fondos con composición cargada.
* **Pesos:** se aceptan como porcentaje (`7.12`, `7.12%`) o como fracción de Excel (`0.0712`). Si suman más de 103 %, el archivo se rechaza.
* **Sin identificar:** efectivo, futuros, filas sin símbolo y lo que el archivo no incluya. No se reparte entre las empresas.
* **Fecha:** manda la composición con la fecha de datos más reciente. Con más de 120 días se avisa. Las cargas anteriores se conservan.

## Límites

* Los símbolos se comparan como texto (`BRK.B` y `BRK-B` son iguales). Dos series de una empresa, como GOOG y GOOGL, salen por separado, y un símbolo de otra bolsa puede coincidir con uno de Estados Unidos.
* Un fondo que contiene otros fondos no se desglosa más.
* Un fondo de metales (GLDM, PSLV) no contiene empresas: no se pide su composición y la sección solo aparece si hay otro fondo.
* Probado con archivos ficticios; los encabezados de una emisora concreta pueden necesitar un ajuste.
* Los límites de la política siguen midiendo solo las posiciones directas.
