# Resultado de la corrida de caja negra (2026-12-05 23:34 UTC)

Casos: 46 · Aprobados: 46 · Fallidos: 0

| Caso | Regla | Verificación | Esperado | Obtenido | Resultado |
|---|---|---|---|---|---|
| BB-01 | RF-01 | sin sesión todas las rutas piden autenticación | True | True | ✅ |
| BB-12 | RF-12 | bytes que no son XLSX y XLSX sin encabezado GBM se rechazan | (400, 400) | (400, 400) | ✅ |
| BB-13 | RF-13 | sin fecha y con fecha sin zona se rechazan | (400, 400) | (400, 400) | ✅ |
| BB-10 | RF-10 | carga válida responde 201 con 3 líneas | (201, 3) | (201, 3) | ✅ |
| BB-10 | RF-14 | CCC conserva 8 decimales exactos | 1.23456789 | 1.23456789 | ✅ |
| BB-10 | RF-10 | la carga no escribe movimientos en el libro | 0 | 0 | ✅ |
| BB-11 | RF-11 | el mismo archivo se rechaza | True | True | ✅ |
| BB-14 | RF-20 | libro vacío: las 3 emisoras faltan en el libro | ['falta_en_libro', 'falta_en_libro', 'falta_en_libro'] | ['falta_en_libro', 'falta_en_libro', 'falta_en_libro'] | ✅ |
| BB-15 | RF-21 | plan = 3 compras con costo reportado y emisoras nuevas | {'AAA': ('BUY', '2.5', '100', True), 'BBB': ('BUY', '4', '20.5', True), 'CCC': ('BUY', '1.23456789', '50', True)} | {'AAA': ('BUY', '2.5', '100', True), 'BBB': ('BUY', '4', '20.5', True), 'CCC': ('BUY', '1.23456789', '50', True)} | ✅ |
| BB-15 | RF-21 | el plan no escribe movimientos | 0 | 0 | ✅ |
| BB-16 | RF-22 | aplicar: 3 movimientos y conciliación sin diferencias | (200, 3, {'ok'}) | (200, 3, {'ok'}) | ✅ |
| BB-16 | RF-23 | los movimientos son estimados y llevan la fecha del reporte | ({'SNAPSHOT'}, {'2026-03-10'}) | ({'SNAPSHOT'}, {'2026-03-10'}) | ✅ |
| BB-16 | RF-51 | con movimientos estimados el efectivo no es comparable | no_comparable | no_comparable | ✅ |
| BB-17 | RF-24 | aplicar otra vez se rechaza y no duplica | (400, 3) | (400, 3) | ✅ |
| BB-18 | RF-25 | un reporte anterior a movimientos registrados no se sincroniza | True | True | ✅ |
| BB-19 | RF-21 | plan del reporte 2: compra AAA, ventas BBB y CCC, emisora nueva DDD | {'AAA': ('BUY', '1', '135'), 'BBB': ('SELL', '2.5', '19'), 'CCC': ('SELL', '1.23456789', '55'), 'DDD': ('BUY', '2', '30')} | {'BBB': ('SELL', '2.5', '19'), 'CCC': ('SELL', '1.23456789', '55'), 'AAA': ('BUY', '1', '135'), 'DDD': ('BUY', '2', '30')} | ✅ |
| BB-19 | RF-22 | al aplicar, cantidades del libro = reporte 2 (sin diferencias) | {'ok'} | {'ok'} | ✅ |
| BB-19 | RF-22 | las bajas quedan explicadas por ventas estimadas del libro | {'estimada'} | {'estimada'} | ✅ |
| BB-20 | RF-31 | BBB: costo FIFO 51.25, ingreso 47.50, resultado −3.75 | ('51.25', '47.5', '-3.75') | ('51.25', '47.5', '-3.75') | ✅ |
| BB-20 | RF-31 | CCC: costo 61.7283945, ingreso 67.90123395, resultado 6.17283945 | 61.72839450/67.90123395/6.17283945 | 61.7283945000000/67.9012339500000/6.1728394500000 | ✅ |
| BB-21 | RF-27 | una diferencia de 1e-8 títulos no genera movimientos | [] | [] | ✅ |
| BB-30 | RF-30 | compra válida 201; venta de más, precio −1, cantidad 0 y comisión −1 dan 400 | (201, [400, 400, 400, 400], 1) | (201, [400, 400, 400, 400], 1) | ✅ |
| BB-31 | RF-31/32 | FIFO: costo 321 (201 + 120), ingreso neto 447, resultado 126 | ('321', '447', '126') | ('321', '447', '126') | ✅ |
| BB-32 | RF-33 | no se inserta una compra anterior a una venta ya registrada | True | True | ✅ |
| BB-60 | RF-52 | movimientos: 3 en orden descendente | (3, True) | (3, True) | ✅ |
| BB-60 | RF-52 | filtro por tipo SELL devuelve 1; BUY devuelve 2 | (1, 2) | (1, 2) | ✅ |
| BB-60 | RF-52 | paginación: limit=1&offset=2 devuelve 1 de 3 | (3, 1) | (3, 1) | ✅ |
| BB-60 | RF-52 | tipo inválido = 400 | 400 | 400 | ✅ |
| BB-60 | RF-52 | filtro por emisora inexistente devuelve 0 | 0 | 0 | ✅ |
| BB-02 | RF-02 | otro usuario: cuenta ajena 404, sin movimientos propios, no puede escribir | (404, 0, 400) | (404, 0, 400) | ✅ |
| BB-40 | RF-44 | CSV inválido bloquea; CSV corregido crea 2; reimportar el mismo archivo se rechaza | (201, 400, 201, 200, 2, 400) | (201, 400, 201, 200, 2, 400) | ✅ |
| BB-40 | RF-44 | tras todo el flujo hay exactamente 2 movimientos | 2 | 2 | ✅ |
| BB-51 | RF-42 | la misma compra en confirmación y estado produce 1 evento (el de la confirmación) | (1, 'confirmation') | (1, 'confirmation') | ✅ |
| BB-50 | RF-40 | la vista previa no escribe en el libro | 0 | 0 | ✅ |
| BB-55 | RF-45 | los documentos se reportan por separado | 2 | 2 | ✅ |
| BB-52 | RF-42 | 3 ejecuciones idénticas = 3 eventos con referencias distintas | (3, 3) | (3, 3) | ✅ |
| BB-53 | RF-43 | comisión derivada del importe: 0.43, 0.40 y 0 (nunca negativa) | ('0.43', '0.4', '0') | ('0.43', '0.4', '0') | ✅ |
| BB-55 | RF-45 | un PDF ilegible se reporta sin impedir el válido | (True, False) | (True, False) | ✅ |
| BB-54 | RF-44 | confirmar anexa 1 operación | (200, 1, 1) | (200, 1, 1) | ✅ |
| BB-54 | RF-44 | reanexar el mismo conjunto se rechaza y no duplica | (400, 1) | (400, 1) | ✅ |
| BB-70 | RF-44 | se anexan 2 operaciones y 3 eventos de efectivo | (200, 2, 3) | (200, 2, 3) | ✅ |
| BB-70 | RF-50 | efectivo del libro = 921.10 (1000 − 200.50 + 119.50 + 3 − 0.90) | 921.1 | 921.1 | ✅ |
| BB-70 | RF-50/51 | con libro completo el efectivo se concilia: coincide | ok | ok | ✅ |
| BB-70 | RF-50 | con otro efectivo reportado se marca diferencia | diferencia | diferencia | ✅ |
| BB-56 | RF-46 | con apertura del 10-mar: la compra de febrero queda cubierta y la de abril se anexará | {'2026-02-01': 'COVERED', '2026-04-01': 'VALID'} | {'2026-02-01': 'COVERED', '2026-04-01': 'VALID'} | ✅ |
| BB-56 | RF-46 | tras anexar, la posición suma la apertura (2) + abril (1) = 3, no 4 | 3 | 3 | ✅ |
