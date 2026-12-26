# Preparar otra PC (por ejemplo la ROG de 24 GB)

Nada de esto usa tus datos reales: las pruebas y la demo trabajan con una base temporal y datos ficticios.

## 1. Requisitos
Git, Python 3.12, Node 22+ (probado con 24). Opcionales: Python 3.11 (Qlib), Ollama (asistente local), Docker (despliegue).

## 2. Clonar e instalar
```bash
git clone https://github.com/GusLV12/ai-stock-intelligence.git
cd ai-stock-intelligence/apps/backend
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
python manage.py migrate
cd ../web && npm install
```

## 3. Probar que todo funciona
```bash
cd apps/backend && pytest modules/paper modules/quant     # subconjunto rápido; la suite completa tarda
cd tests/e2e && npm install && npx playwright install chromium && npm test
```
Las pruebas e2e levantan solas el backend (8010) y el frontend (3010) con una base temporal en la carpeta temporal del sistema.
Si usas otro Python: `E2E_PYTHON=ruta\python.exe npm test`. Si 3010/8010 están ocupados, ciérralos antes (la prueba no reutiliza servidores).

## 4. Tus datos reales
No viajan por git (`db.sqlite3`, `imports/`, PDF y XLSX están ignorados). Para moverlos usa un respaldo cifrado:
`python manage.py backup_db --dest <carpeta>` en la PC origen (con `BACKUP_KEY` definida en tu terminal; la carpeta puede ser `infra\backups` o una USB), copia el `.asibak` y la clave por un canal seguro (nunca por git ni chat) y
`python manage.py restore_db --target ...` en la nueva PC. Ver `docs/runbooks/despliegue-remoto.md`.

### Respaldo en esta PC
La app guarda copias sin cifrar en `Escritorio\backups`: al abrirla con `iniciar.ps1`, si la última tiene más de siete días; antes de
migrar o de reescribir el libro; y con «Respaldar ahora», en Ajustes. Portafolio avisa si falta un respaldo o es viejo. Para usar otra
carpeta (si sueles limpiar el Escritorio), define `BACKUP_DIR` en las variables de tu usuario de Windows. Guarda también una copia fuera
de esta PC.

«Copiar a E:», en Ajustes, deja además una copia verificada en la carpeta `backups` de otra unidad conectada. Solo escribe al pulsarlo;
la copia no va cifrada. Un disco USB y otra partición del mismo disco se ven igual desde la app: comprueba cuál es.

Para el respaldo cifrado:

`.\respaldar.ps1 -NuevaClave` muestra una clave (guárdala en tu gestor de contraseñas; sin ella el respaldo no se abre).
Después, `.\respaldar.ps1` pide la clave, crea un respaldo cifrado en `Escritorio\backups` y comprueba que se restaura.
Con `BACKUP_KEY` en las variables de tu usuario de Windows no la pide, y `.\respaldar.ps1 -Programar` crea uno cada domingo a las 12:00
(`-Quitar` lo desactiva; avisa si falla y no borra ninguno). Esa clave queda legible para quien use tu sesión: protege el archivo
fuera de la PC, no dentro de ella.

## 5. Skills de diseño
El dashboard se ajustó con estas skills de Claude Code. Para seguir con el mismo criterio en otra PC, instálalas en global:

| Skill | Versión usada | Para qué |
|---|---|---|
| `impeccable` (`pbakaus/impeccable`) | 4.13.16 | Jerarquía, estados, adaptación a móvil y revisión final |
| `emil-design-eng` (`emilkowalski/skills`) | commit 2f93ed7 | Respuesta al presionar, transiciones y detalles de interacción |

```bash
npx skills@latest add pbakaus/impeccable -g
npx skills@latest add emilkowalski/skills -g
```
El proyecto ya trae `skills-lock.json` con `impeccable`, `web-design-guidelines` y `playwright-cli`; esa copia de `impeccable` es la 4.9.1.

## 6. Con más RAM
Con 24 GB caben Qlib y Ollama a la vez: se puede reintentar `eval_quant_llm` con `qwen3:4b/8b` (ver `docs/runbooks/quant-lab.md`).
