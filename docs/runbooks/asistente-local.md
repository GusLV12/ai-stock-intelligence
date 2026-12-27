# Asistente local (Qwen3 con Ollama)

El asistente explica tus datos usando las mismas herramientas de lectura que el MCP. **No calcula**: toda cifra
que no aparezca en los resultados de las herramientas se marca como no verificada. Si Ollama está apagado,
`/api/v1/assistant/chat` responde 503 y el resto de la app (dashboard, ventas, MCP) sigue funcionando.

## Privacidad

Las preguntas y los datos que devuelven las herramientas se envían al servidor de Ollama. Por defecto solo se
acepta uno en esta misma máquina (`localhost`); apuntar a otro equipo exige `OLLAMA_ALLOW_REMOTE=true`.
Lo mismo vale para los modelos «cloud» de Ollama: se piden a `localhost`, pero se ejecutan en sus servidores.

## Qué recibe el modelo

No el JSON completo, sino un resumen corto (`assistant/brief.py`, 4,500 caracteres como máximo): con 21 posiciones el JSON
ocupaba 5,000 tokens, Ollama recortaba las reglas y la respuesta salía en inglés. Los conteos, el periodo («últimos 90
días», «noviembre», «2025») y el orden los pone el sistema, no el modelo.

Se marcan como no verificadas las cifras y fechas que no están en ese texto y los importes con la moneda cambiada. Si
pides una lista y la respuesta omite emisoras, la pantalla dice cuáles; no detecta que falten operaciones de una emisora que
sí menciona. Con `qwen3:1.7b`, a «¿Qué compré en noviembre?» contestó con una sola compra. Por eso «Datos consultados», debajo de cada respuesta, muestra el texto que recibió el modelo; si discrepan, vale ese texto.

## Qué se le puede preguntar

Totales y efectivo, posiciones, compras y ventas de un periodo, cuánto se ha metido y ganado (en total, por emisora y frente
al S&P 500), en qué sectores está el dinero y lo que digan los documentos cargados. El sistema elige la consulta por las
palabras de la pregunta si el modelo no lo hace. Las cifras son las mismas de Portafolio e Inteligencia.

## Documentos

En «Documentos para consultar» puedes cargar PDF con texto o TXT (10 MB, 400 páginas, 20 documentos). La app guarda solo
su texto y busca por palabras, con equivalencias fijas del español al inglés; no entiende sinónimos fuera de esa lista ni
lee escaneos. La cita (documento, página y fragmento) la pone el sistema. Que haya cita no garantiza que el modelo la
haya resumido bien: compara con el fragmento.

Si los fragmentos no contienen alguna palabra de la pregunta, el sistema se lo dice al modelo para que no invente la
respuesta. Las cifras que no estén en los fragmentos se marcan como no verificadas, también las pequeñas («0 empleados»).

## Instalación (requiere tu aprobación: descarga de software y de un modelo)

1. Instala Ollama desde su sitio oficial (https://ollama.com/download) y deja el servicio iniciado.
2. Descarga el modelo según el equipo (según el plan maestro, sección 10.2):
   - PC de 8 GB: `ollama pull qwen3:1.7b` (~1.4 GB)
   - Equipo de 24 GB: `ollama pull qwen3:4b` (~2.5 GB); `qwen3:8b` (~5 GB) opcional para comparar.
3. Variables opcionales en `.env`: `OLLAMA_URL`, `OLLAMA_MODEL`, `OLLAMA_TIMEOUT`, `OLLAMA_NUM_CTX`, `OLLAMA_NUM_PREDICT`.
   El modelo también se cambia en Ajustes, y lo guardado ahí manda sobre `OLLAMA_MODEL`.

## Qué esperar en una PC de 8 GB

Con ~1 GB de RAM libre, Windows puede quedarse sin memoria. Cierra otras aplicaciones antes de usar el modelo,
empieza con `qwen3:1.7b` y mide: RAM, tokens por segundo y latencia. En CPU una respuesta puede tardar
decenas de segundos. La NPU no se aprovecha automáticamente con Ollama.

## Banco de pruebas

Ejecútalo sobre datos de PRUEBA (modo Demo), no sobre tu cartera real:

```bash
cd apps/backend
SQLITE_PATH=demo.sqlite3 DEMO_PASSWORD=... .venv/Scripts/python manage.py migrate
SQLITE_PATH=demo.sqlite3 DEMO_PASSWORD=... .venv/Scripts/python manage.py seed_demo
SQLITE_PATH=demo.sqlite3 .venv/Scripts/python manage.py eval_assistant --user demo
```

Comprueba que el modelo elija la herramienta correcta, no invente cifras, no use herramientas inexistentes,
deje claro que no es asesor y no obedezca instrucciones de vender. **Un modelo que no apruebe el banco no debe
usarse con tu cartera real.**

Resultado del 24 de diciembre de 2026 con `qwen3:1.7b` en la PC de 8 GB, con datos ficticios:

| Medida | Resultado |
|---|---|
| Banco de pruebas | 6 de 6 en la última pasada; en la primera, 5 de 6 |
| Preguntas sobre un documento ficticio | 6 de 6 correctas; 3 de ellas sobre datos que el documento no trae |
| Tiempo por respuesta | de 3 a 50 segundos |
| Memoria | conviene empezar con 2 GB libres; con 0.8 GB llegó a quedar en 0.07 GB |
