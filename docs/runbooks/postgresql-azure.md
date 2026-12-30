# PostgreSQL en Azure: subir la base desde la PC y conectar el backend

Estado al 2026-12-29: en Azure solo hay una **base de ensayo con datos ficticios**. La base real sigue en la PC (`db.sqlite3`) y no se
ha subido. Para subirla: «Subir la base real». `iniciar.ps1` usa la base local, como siempre; `iniciar-azure.ps1` usa la de Azure.

## Qué se creó

| Pieza | Valor |
|---|---|
| Servicio | Azure Database for PostgreSQL, servidor flexible, versión 16 |
| Tamaño | B1ms, 32 GB, sin alta disponibilidad ni crecimiento automático |
| Región | Canada Central (en México Central la creación falló dos veces; Azure no dijo por qué) |
| Acceso | Contraseña de PostgreSQL; el firewall solo admite la IP de la PC |
| Aviso de costo | Presupuesto mensual de 1 USD desde el 2027-01-01. Avisa, no detiene el gasto |

Lo gratuito (750 horas y 32 GB al mes) termina el **2027-09-06**. Hay que usar solo la suscripción de estudiante y no pulsar «Upgrade».

## Subir la base real

Con la app cerrada, desde la raíz del proyecto:

```powershell
powershell -ExecutionPolicy Bypass -File .\subir-azure.ps1 -BorrarEnsayo
```

Pide la contraseña de PostgreSQL, crea la base `asi_real`, copia los datos en bloque (COPY) y compara las dos bases celda por celda. Todo
va en una transacción: si se corta o algo no coincide, no se guarda ningún dato y se puede repetir. La base de la PC solo se lee. Si
`asi_real` ya tiene datos, no se modifica: solo se compara, y dice qué tablas y cuántas filas cambian. Sirve para auditarla después. Las sesiones no se pasan: hay que volver a entrar.

`-BorrarEnsayo` borra después `asi_ensayo`, `asi_interfaz` y `asi_video`, solo si la comparación salió bien y se escribe BORRAR.

* La base queda guardada fuera de la PC, en Canadá, con el usuario de la app y el hash de su contraseña.
* **No se sincronizan**: es una copia de ese momento. Lo que se registre en una no aparece en la otra.
* Los respaldos (`respaldar.ps1`) y las alertas (`avisos.ps1`) siguen usando la base de la PC.

**Ensayado el 2026-12-30** contra un PostgreSQL 16 local con contraseña y certificado, y una copia de la base real: 62 tablas y 163,491 filas
idénticas. De 85 rutas de la app, 82 responden igual con las dos bases; las otras 3 cambian el orden de una lista, los ceros finales
de un número y la hora dentro de un Excel. En Azure tardará más, sobre todo al crear las tablas.

## Cómo se subió la base de ensayo

El camino fue SQLite → PostgreSQL temporal en la PC → archivo `.dump` → Azure. Así los errores aparecen en la PC y no en el servidor.

1. Exportar sin recortar las horas (Django las recorta a milisegundos con el formato normal):

```powershell
python -X utf8 manage.py dumpdata --format exacto --natural-foreign --exclude contenttypes --exclude auth.permission --exclude sessions -o datos.exacto
```

`-X utf8` hace falta en Windows: sin eso los acentos se guardan en otra codificación y la carga falla.

2. En un PostgreSQL 16 local y vacío, con `DB_HOST`, `DB_NAME`, `DB_USER` y `DB_PASSWORD` apuntando a él:

```powershell
python manage.py migrate
python manage.py loaddata datos.exacto
pg_dump -Fc --no-owner --no-acl -d asi_ensayo -f asi.dump
```

3. En Azure, con `PGHOST`, `PGUSER`, `PGSSLMODE=verify-full` y `PGSSLROOTCERT=infra/certs/raices-azure.pem`:

```powershell
createdb asi_ensayo
pg_restore --no-owner --no-acl --exit-on-error -d asi_ensayo asi.dump
```

4. Comparar las tablas del origen y del destino antes de darlo por bueno.

La misma carga se repitió de otras dos formas para aprender: con pgAdmin (base `asi_interfaz`) y con Cloud Shell (base `asi_video`).

**Comprobado:** las 66 tablas y 426 filas del archivo llegaron en las dos repeticiones; en `asi_ensayo`, el contenido de las 62 tablas de la
app es idéntico al de SQLite. Con el volumen real, `loaddata` tarda demasiado: por eso existe `subir-azure.ps1`.

## Conectar el backend

1. Copia `.env.azure.example` como `.env.azure` y pon el servidor. Git ignora ese archivo y **la contraseña no va en él**.
2. Arranca la app. Pide la contraseña sin mostrarla, exige conexión cifrada y comprueba la identidad del servidor:

```powershell
powershell -ExecutionPolicy Bypass -File .\iniciar-azure.ps1
```

La primera vez agrega `-UsuarioLocal <usuario>`: en la base de ensayo, el usuario `demo` toma el nombre y la contraseña de tu usuario
local. Copia solo el nombre y el hash de la contraseña; verás los datos ficticios, no tu portafolio. Con `-NoArrancar` lo aplica sin
reiniciar la app. `-CambiarClave <usuario>` pide una contraseña nueva.

3. Para volver a la base local, detén los servicios con el comando que muestra al final y usa `iniciar.ps1`.

`python manage.py check_db` dice a qué base apunta el backend, si va cifrada y cuánto tarda una consulta.

* **«password authentication failed»**: la contraseña no coincide. Se cambia en el portal con *Reset password*.
* **Se agota el tiempo**: cambió tu IP. Actualízala en el portal, en *Networking*.

## Velocidad medida

Desde la PC, cada consulta tarda 93 ms y abrir una conexión, 858 ms; Django abre una por petición.

| Petición | Ensayo en Azure (medido) | Datos reales, en la PC | Datos reales, en Azure (estimado) |
|---|---|---|---|
| Tablero de Portafolio | 2.5 s (26 consultas) | 0.1 s (78 consultas) | 8 s |
| Qué revisar hoy | 12.2 s (125) | 0.7 s (464) | 46 s |
| Ganancia por emisora | 5.2 s (54) | 0.4 s (209) | 21 s |
| Yo contra el S&P 500 | 9.3 s (96) | 3.4 s (450) | 55 s |
| Ficha de una emisora | 13.4 s (137) | 0.8 s (520) | 52 s |
| Movimientos | 0.9 s (10) | menos de 0.1 s (10) | 2 s |

La estimación usa 97 ms por consulta, la conexión y unos 2.4 MB/s de descarga. El conteo real se hizo en la PC, sobre una copia temporal.

**Conclusión:** con la app en la PC y la base en Canadá, varias pantallas quedan demasiado lentas para el uso diario. Antes de mover la base
real al uso diario hay que reducir las consultas repetidas (traer juntas las que hoy se piden por emisora) o tener la app y la base en la misma región.

## Antes de usarla a diario

* Respaldo reciente y verificado.
* Decidir los respaldos periódicos (`backup_db`): `copy_db` solo copia SQLite.

## Apagar o borrar

Con el servidor detenido se deja de cobrar el cómputo, pero no el almacenamiento, y Azure lo vuelve a encender solo a los 7 días. Para no
dejar nada, borra el grupo de recursos `rg-asi` antes del 2027-08-30.
