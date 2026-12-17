# Pruebas de caja negra del portafolio

Especificación y casos: [docs/qa/portafolio-caja-negra.md](../../docs/qa/portafolio-caja-negra.md).

```powershell
# Base temporal propia (levanta y apaga su backend en el puerto 8020); datos ficticios
apps\backend\.venv\Scripts\python.exe tests\blackbox\run_blackbox.py --spawn --report docs\qa\resultado-sintetico.md
```

Contra una instancia existente (por ejemplo, una **copia** de tu base con un acceso de prueba), la contraseña va en la variable
de entorno `BB_PASS`; no la escribas en archivos:

```powershell
$env:BB_PASS = "..."
apps\backend\.venv\Scripts\python.exe tests\blackbox\run_blackbox.py --base http://127.0.0.1:8030 --user USUARIO `
  --real-xlsx "C:\ruta\reporte.xlsx" --real-pdf-dir "C:\ruta\reportes"
```

Con `--real-*` guarda el reporte XLSX y anexa los PDF **a esa instancia**: úsalo solo sobre una copia. El XLSX no crea movimientos. Nunca versiones los archivos reales
ni los informes de esa corrida.
