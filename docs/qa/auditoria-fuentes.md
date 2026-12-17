# Auditoría de fuentes de GBM contra la base (17 de diciembre de 2026)

Criterio del usuario: **los Excel y los PDF que entrega GBM son la fuente de información**; la base debe reflejarlos.
Solo lectura sobre una copia de la base. No se copian datos de operaciones a este documento.

## Las fuentes están bien

| Verificación | Resultado |
|---|---|
| PDF leídos | 55 de 56 con operaciones; el otro es el formulario fiscal 1042-S |
| Filas perdidas o avisos de lectura | Ninguno |
| Estados de cuenta encadenados (jun a oct 2026) | Cuadran el 100 % de las emisoras en los cuatro cambios de mes |

## La base no las refleja (hallazgo principal)

| Comparación | Resultado |
|---|---|
| Libro | 22 aperturas del 13-nov; 0 operaciones reales y 0 movimientos de efectivo |
| Operaciones de jun a oct en los PDF | 180; al anexarlas hoy solo entrarían **7** |
| Libro contra estado de octubre | 8 emisoras distintas |
| Libro contra el Excel del 12-dic | 7 emisoras distintas |
| Eventos de efectivo en los PDF | 41 depósitos, 20 dividendos y 19 retenciones sin cargar |

**Causa:** el saldo de apertura se tomó de un Excel del 13-nov. Todo lo anterior se considera «ya incluido», así que los
estados de cuenta, que son la fuente con precio y fecha, quedan sin efecto.

**Cambio propuesto:** que el libro parta del estado de cuenta de junio (posiciones al 1 de junio) y cargue las operaciones
reales. En un ensayo anterior con script, así coincidían 22 de 22 emisoras con el estado de octubre. La aplicación todavía no
sabe hacerlo. Los Excel quedan como comprobación.

## Lo que falta de las fuentes

- **Del 1 de noviembre en adelante no hay PDF.** Entre el 31-oct y el 12-dic cambiaron 10 emisoras según los Excel. Hace
  falta el estado de noviembre (y el de diciembre cuando salga).
- **Antes de junio de 2026** solo hay confirmaciones parciales.
- **Excel anteriores:** de los cinco reportes cargados solo se encontró el archivo del 12-dic en el Escritorio. Conviene
  guardarlos todos junto a los PDF.

## Otros

- En la carpeta `reportes` hay una subcarpeta `conciliacion-aislada` con una base SQLite de prueba. Si contiene datos tuyos,
  conviene borrarla cuando ya no se use.
- Sigue sin corregirse que el efectivo no se lee cuando la fila se llama `liquidez` (`imports/gbm_positions.py`).

## Pruebas

`pytest` completo: 1200 pasan (16-dic). Portafolio, importaciones y núcleo: 406 pasan; `ruff check` sin errores; sin migraciones
pendientes de generar (17-dic).
