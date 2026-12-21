# Portafolio: especificación funcional y pruebas de caja negra

Este documento dice **qué debe hacer** el módulo de portafolio (carga de reportes, libro, ventas, anexión de PDF) y cómo se
prueba **sin mirar el código**: solo entradas y salidas por la API HTTP (que es lo mismo que usa la pantalla). Cada caso tiene
un resultado esperado que se calcula **de forma independiente** (con aritmética propia del ejecutor, no con funciones de la app).
Si el resultado obtenido no coincide con el esperado, el caso falla y se registra la diferencia.

No es asesoría financiera: las cifras son contables y reproducibles. Los datos de esta guía son ficticios.

## 1. Alcance

| Incluido | Fuera de alcance |
|---|---|
| Carga del XLSX de GBM y conciliación contra el libro | Cálculo fiscal de ISR (solo resumen contable) |
| Sincronización del libro con el reporte (compras/ventas estimadas) | Precios de mercado en vivo y proveedores |
| Captura manual de compras y ventas, FIFO y ganancia realizada | Paper trading, Quant Lab, MCP |
| Anexión de PDF de DriveWealth (estados y confirmaciones) | Lectura de PDF reales de otros brokers |
| Dividendos, retenciones y depósitos | Acciones corporativas (splits) |
| Historial de movimientos y efectivo | Rendimiento anualizado (XIRR) |

## 2. Reglas funcionales (lo que debe cumplirse)

**Seguridad y aislamiento**
- RF-01. Toda ruta exige sesión. Sin sesión, responde 401 o 403.
- RF-02. Un usuario nunca ve ni modifica cuentas, reportes, lotes o movimientos de otro (responde 404/400, no 200).

**Carga del XLSX**
- RF-10. Un XLSX válido crea un reporte con una línea por emisora y el efectivo; no cambia el libro.
- RF-11. El mismo archivo no se carga dos veces en la misma cuenta.
- RF-12. Un archivo que no es un XLSX de GBM se rechaza con un mensaje claro y no deja datos a medias.
- RF-13. Sin fecha (ni en el nombre ni en el formulario) se rechaza; la fecha lleva zona horaria.
- RF-14. Las cantidades se conservan con hasta 8 decimales exactos.

**Conciliación y sincronización**
- RF-20. La conciliación compara cantidad y costo promedio contra el libro y clasifica: coincide, diferencia, falta en el libro, falta en el reporte.
- RF-21. El plan de sincronización no escribe nada: lista una compra por aumento y una venta por disminución (o ausencia).
- RF-22. Aplicar el plan deja las cantidades del libro iguales al reporte en todas las emisoras.
- RF-23. Los movimientos inferidos se marcan como estimados (origen del reporte) y llevan la fecha del reporte.
- RF-24. Un reporte se aplica una sola vez; aplicarlo otra vez se rechaza.
- RF-25. Un reporte anterior a movimientos ya registrados no se puede aplicar.
- RF-26. Si algo falla al aplicar, no queda ningún movimiento a medias.
- RF-27. Una diferencia menor a 0.00000001 títulos no genera movimientos.

**Libro, FIFO y ventas**
- RF-30. No se vende más de lo disponible; precio negativo, cantidad cero o comisión negativa se rechazan.
- RF-31. Las ventas consumen los lotes más antiguos primero (FIFO). La ganancia realizada = ingreso − comisión − costo del lote consumido.
- RF-32. El costo de un lote incluye la comisión de compra.
- RF-33. No se puede insertar una operación anterior a una venta ya registrada de la misma emisora.
- RF-34. Los movimientos no se borran: se corrigen con una reversa (ver RF-35).
- RF-35. Revertir una compra con títulos vendidos, o una venta que no es la última de la emisora, se rechaza.

**Anexión de PDF**
- RF-40. La vista previa lee uno o varios PDF y **no** escribe en el libro.
- RF-41. Cada evento se clasifica: se anexará, cubierto por el saldo de apertura, o ya anexado.
- RF-42. La misma operación en una confirmación y en un estado se anexa **una** vez; las ejecuciones idénticas dentro de un documento son distintas.
- RF-43. La comisión de una confirmación es la suma de comisión y cargos; la de un estado se deriva del importe (compra: importe − principal; venta: principal − importe), nunca negativa.
- RF-44. Confirmar anexa operaciones, dividendos, retenciones y depósitos; reanexar el mismo conjunto se rechaza y no duplica.
- RF-45. Un PDF ilegible se reporta por documento sin impedir los demás; un archivo repetido se avisa.
- RF-46. Lo anterior al saldo de apertura no se vuelve a sumar a las cantidades.

**Efectivo y movimientos**
- RF-50. El efectivo del libro = depósitos + dividendos − retenciones − retiros + ventas netas − compras (con comisión).
- RF-51. Si el libro tiene apertura o movimientos estimados, el efectivo se declara «no comparable» (no se inventa).
- RF-52. El historial de movimientos reúne operaciones y efectivo, ordenado de más reciente a más antiguo, con filtros por tipo, emisora y cuenta y paginación.

## 3. Datos de prueba

El ejecutor genera sus propios archivos ficticios en cada corrida (XLSX con `openpyxl`, PDF de texto mínimos), de modo que los
valores esperados se conocen de antemano. Para una corrida con **tus datos reales** se le indica la carpeta de PDF y el XLSX; ahí
los esperados salen de cálculos independientes sobre esos mismos archivos (suma de operaciones por emisora contra el reporte).

Escenario sintético base (cuenta nueva, libro vacío):

| Reporte 1 (2026-03-10) | Títulos | Costo prom. | Precio |
|---|---|---|---|
| AAA | 2.5 | 100.00 | 110.00 |
| BBB | 4 | 20.50 | 19.00 |
| CCC | 1.23456789 | 50.00 | 55.00 |

| Reporte 2 (2026-03-20) | Cambio esperado |
|---|---|
| AAA 3.5 (costo prom. 110.00) | compra de 1 título; costo implícito = (3.5·110 − 2.5·100) / 1 = 135 |
| BBB 1.5 | venta de 2.5 títulos al precio del reporte (19.00) |
| CCC (ausente) | venta total de 1.23456789 títulos |
| DDD 2 (costo 30.00) | emisora nueva: compra de 2 títulos a 30.00 |

## 4. Casos de prueba

Pasos = llamadas HTTP o acciones de pantalla equivalentes. «Esperado» es lo único que se compara.

| ID | Regla | Pasos | Resultado esperado |
|---|---|---|---|
| BB-01 | RF-01 | Pedir cuentas, reportes, movimientos y dashboard sin sesión | 401/403 en todos |
| BB-02 | RF-02 | Un segundo usuario consulta el reporte, el plan y los movimientos del primero | 404/400/0 resultados; nada modificado |
| BB-10 | RF-10, RF-14 | Cargar XLSX del reporte 1 | 201; 3 líneas; CCC = 1.23456789 exacto; el libro sigue vacío (0 movimientos) |
| BB-11 | RF-11 | Cargar el mismo archivo otra vez | 400 «ya fue cargado»; sigue habiendo 1 reporte |
| BB-12 | RF-12 | Subir bytes que no son XLSX y un XLSX sin encabezado GBM | 400 con mensaje; reportes = 1 |
| BB-13 | RF-13 | Subir un XLSX con nombre sin fecha y sin `as_of`; y con `as_of` sin zona | 400 ambas veces |
| BB-14 | RF-20 | Pedir la conciliación del reporte 1 | las 3 emisoras «falta en el libro» |
| BB-15 | RF-21 | Pedir el plan del reporte 1 | 3 compras estimadas (AAA 2.5 @100, BBB 4 @20.5, CCC 1.23456789 @50); 3 emisoras nuevas; 0 movimientos escritos |
| BB-16 | RF-22 | Aplicar sin haber revisado el plan y pedir la apertura automática | 400 y 404 (la ruta se retiró); 0 movimientos |
| BB-17 | RF-24 | Aplicar otra vez | 400; movimientos siguen en 3 |
| BB-18 | RF-25 | Cargar un reporte con fecha anterior (2026-03-01) y pedir su plan | 400 «movimientos posteriores» |
| BB-19 | RF-21, RF-22 | Cargar reporte 2, pedir plan, aplicar | plan: AAA compra 1 @135; BBB venta 2.5 @19; CCC venta 1.23456789; DDD compra 2 @30; al aplicar, cantidades del libro = reporte 2 y conciliación sin diferencias de cantidad |
| BB-20 | RF-31 | Revisar el historial de ventas tras BB-19 | BBB: costo FIFO = 2.5·20.5 = 51.25; ingreso 47.50; resultado −3.75. CCC: ingreso 1.23456789·55 = 67.90 (redondeo a 10 decimales), costo 61.7283945, resultado ≈ +6.17 |
| BB-21 | RF-10, RF-27 | Cargar reporte 3 con AAA 3.50000001 | plan vacío (diferencia dentro de tolerancia) |
| BB-30 | RF-30 | Compra manual válida; venta de más; precio −1; cantidad 0; comisión −1 | 201 solo la primera; el resto 400; libro sin cambios |
| BB-31 | RF-31, RF-32 | Compra 2 @100 (comisión 1), compra 2 @120, venta 3 @150 (comisión 3) | costo lote 1 = 201 (100.5 por título), lote 2 = 240; consume 2 del lote 1 + 1 del lote 2; costo = 201 + 120 = 321; ingreso neto = 450 − 3 = 447; resultado = 126 |
| BB-32 | RF-33 | Compra con fecha anterior a la venta de BB-31 | 400 «ventas posteriores» |
| BB-40 | RF-44 | Importar CSV canónico (preview → confirmar) con una fila inválida; luego corregido; reimportar | el inválido bloquea la confirmación; el corregido crea los movimientos; reimportar = 400 o duplicados omitidos; nunca duplica |
| BB-50 | RF-40, RF-41 | Subir un PDF de confirmación y uno de estado ficticios | lote en vista previa; 0 movimientos nuevos en el libro; filas con estado |
| BB-51 | RF-42 | Subir confirmación + estado con la misma compra | 1 evento (de la confirmación) |
| BB-52 | RF-42 | Confirmación con 3 ejecuciones idénticas | 3 eventos con referencias distintas |
| BB-53 | RF-43 | Estado: compra 0.5 @100 con importe −50.43; venta 0.5 @100 con importe 49.60; compra 1 @100 con importe −99.99 | comisiones 0.43, 0.40 y 0 |
| BB-54 | RF-44 | Confirmar el lote de BB-50 | operaciones y efectivo creados en las cantidades esperadas; reanexar el mismo conjunto = 400 |
| BB-55 | RF-45 | Subir un PDF ilegible junto con uno válido | error solo en el ilegible; el válido se procesa |
| BB-56 | RF-46 | Con un reporte cargado, pedir su apertura automática y anexar compras del 2026-02-01 y del 2026-04-01 | 404 (la ruta se retiró) y solo se registran las dos compras documentadas |
| BB-60 | RF-52 | Pedir movimientos sin filtro, por tipo, por emisora, con límite y desplazamiento, y con un tipo inválido | orden descendente; filtros correctos; conteos exactos; 400 en el tipo inválido |
| BB-70 | RF-50, RF-51 | Depósito 1000, compra 2 @100 (comisión 0.5), venta 1 @120 (comisión 0.5), dividendo 3, retención 0.9 | efectivo del libro 921.1; con un reporte de efectivo 921.10 → «coincide»; con apertura o estimados → «no comparable» |

## 5. Criterios de aprobación

- **Aprobado**: todos los casos pasan y no hubo errores 500.
- **Aprobado con observaciones**: fallan casos no críticos (presentación) y están documentados.
- **Rechazado**: falla cualquier caso de seguridad (RF-01, RF-02), de integridad del libro (RF-22, RF-26, RF-31, RF-44) o hay un 500.

## 6. Cómo ejecutarlo

```powershell
# Corrida sintética en una base temporal propia (levanta y apaga su propio backend)
apps\backend\.venv\Scripts\python.exe tests\blackbox\run_blackbox.py --spawn --report docs\qa\resultado-sintetico.md

# Contra una instancia existente (p. ej. una copia de tu base): la contraseña va en la variable BB_PASS, nunca en un archivo
$env:BB_PASS = "..."; apps\backend\.venv\Scripts\python.exe tests\blackbox\run_blackbox.py --base http://localhost:8030 --user mi_usuario --real-pdf-dir "C:\ruta\reportes" --real-xlsx "C:\ruta\reporte.xlsx"
```

El ejecutor imprime cada caso (esperado, obtenido, aprobado/falló) y escribe el informe en Markdown. Las corridas con datos reales no
se guardan en el repositorio.

## 7. Resultados de la última corrida

| Corrida | Casos | Aprobados | Detalle |
|---|---|---|---|
| Sintética (base temporal, 2 usuarios) | 46 | 46 | [resultado-sintetico.md](resultado-sintetico.md) |
| Datos reales sobre una **copia** de la base (XLSX + 56 PDF) | 11 | 11 | No se guarda en el repositorio |

Verificaciones de la corrida real, con oráculos independientes: el plan de sincronización es exactamente la diferencia entre el
XLSX (leído con `openpyxl`) y el libro; tras aplicarlo las 21 posiciones del libro igualan al XLSX; la vista previa de los PDF no escribe;
al anexar, los movimientos nuevos son iguales a las operaciones y eventos de efectivo informados; las posiciones siguen
iguales al XLSX (lo histórico no se suma otra vez); reanexar los mismos PDF se rechaza; no hay cantidades ≤ 0 ni precios negativos.

### Hallazgos de la primera corrida y su corrección

| Caso | Qué falló | Causa | Corrección |
|---|---|---|---|
| BB-19 / BB-20 | CCC (ausente del reporte 2) se vendió a 50.00 (su costo) y no a 55.00 (su último precio), así que la ganancia salió 0 | Al sincronizar emisoras nuevas no se guardaban los precios del reporte; sin precio conocido, la venta caía al costo promedio | `apply_snapshot_sync` guarda los precios del reporte (`ingest_prices`); prueba de regresión `test_los_precios_del_reporte_se_guardan_al_sincronizar_emisoras_nuevas` |
| BB-15 / BB-19 | Esperado «100» y se obtuvo «1E+2» | Error del ejecutor: comparaba notación científica | El ejecutor normaliza decimales con `nz()` |

Tras la corrección, la segunda corrida sintética dio 46 de 46.
