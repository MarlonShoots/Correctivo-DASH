# Correctivo HF

Dashboard de mantenimiento correctivo y preventivo para División B / HVA.
Flask presenta información de SAP, Semáforo, REDTAG y APS; las
sincronizaciones guardan capturas en `instance\correctivo_hf.sqlite3`. Los
datos mostrados no necesariamente son lecturas en tiempo real: revise las
fechas de captura y el estado de las fuentes.

## Preparación para GitHub

El código, las pruebas y la documentación contienen identificadores, nombres,
direcciones internas y datos operativos. Su inclusión en Git no los anonimiza:
verifique la autorización del destino y los permisos de acceso antes de
compartirlos. Un repositorio privado no sustituye esa revisión.

La configuración de Git excluye bases, respaldos, registros, credenciales,
planillas y exportaciones. Estos archivos permanecen en el equipo y deben
respaldarse o transferirse por un canal autorizado, fuera de Git. En un clon
nuevo, proporcione cuando corresponda los siguientes archivos locales:

- `Base de datos GDM.xlsx`: catálogo de máquinas y subsistemas; sin él esas
  funciones quedan sin catálogo.
- `2026 - Sistema Operativo 6x2 v03 (1).xlsx`: calendario operativo inicial.
- `integrantes mantenimeinto construccion 1.xlsx`: nómina local opcional.
- La base SQLite y la clave de sesión, únicamente si se acordó migrar el
  estado existente; use un respaldo consistente y un canal seguro.

Antes del primer commit, inspeccione los archivos preparados con
`git diff --cached --name-only` y confirme que no incluyan datos o secretos no
autorizados. Puede comprobar exclusiones con `git check-ignore -v <ruta>`.
`.gitignore` no protege archivos ya incorporados al índice o al historial, ni
evita copiar datos por otros medios.

## Migración conservando los datos

El repositorio por sí solo no reproduce la instalación actual. Para migrar a
otro equipo sin perder el estado ni exponer datos en Git:

1. Coordine una ventana de migración y el respaldo con el responsable. Detenga
   de forma controlada el dashboard y sus sincronizaciones para que el origen
   no siga cambiando durante el traslado; no deshabilite tareas de otros
   sistemas. Conserve intacta la instalación original hasta validar el destino.
2. Desde la carpeta original, cree una copia para el equipo de TI. Sustituya
   la ruta por una carpeta nueva dentro de una ubicación segura y existente,
   fuera del proyecto. El comando incluye obligatoriamente el histórico
   completo de SQLite, las tres planillas y las exportaciones SAP locales
   utilizadas como fuente. No sobrescribe carpetas ni archivos existentes.

   ```powershell
   .\.venv\Scripts\python.exe .\prepare_migration.py 'C:\ruta-segura\correctivo-hf-datos'
   ```

   Si el comando falla, no utilice la copia parcial; investigue el error y use
   otro nombre. La copia contiene datos sensibles y no está cifrada por el
   script. Manténgala fuera de Git y protéjala con controles de acceso.
3. Transfiera esa carpeta a TI por un canal cifrado aprobado. La copia no
   incluye credenciales ni `instance\session.key`. Esta clave es sensible:
   transfiérala por separado solo si necesita conservar sesiones existentes;
   de lo contrario se genera una nueva y los usuarios deberán iniciar sesión.
   No transfiera credenciales mediante Git.
4. En un equipo Windows autorizado, obtenga el código, coloque el respaldo
   como `instance\correctivo_hf.sqlite3` **antes de iniciar la aplicación** y
   las planillas con sus nombres originales en la raíz. No sobrescriba una base
   existente: coordine antes un respaldo y la restauración. El arranque ejecuta
   migraciones de SQLite; ensaye primero con una copia del respaldo.
5. Cree de nuevo `.venv` y `.venv-rfc`; no copie los entornos virtuales.
   Instale las dependencias web y, con TI, el cliente SAP RFC y PyRFC para el
   segundo entorno. Configure las variables SAP de forma segura para la cuenta
   que ejecutará las tareas. Verifique acceso a SAP, APS, REDTAG, directorio,
   DNS y zona horaria, además de los permisos de archivos y red.
6. Compruebe en el destino los datos, el catálogo, la administración y las
   fechas de captura frente al origen. Configure y verifique las tareas de
   Windows descritas abajo; no active sincronizaciones simultáneas sin un plan
   de transición. El traslado no está completo hasta que estas comprobaciones
   y la restauración del respaldo hayan sido validadas.

## Inicio

Desde la carpeta del proyecto, con el entorno `.venv` activo:

```powershell
python -m pip install -r requirements.txt
python app.py
```

Abra `http://127.0.0.1:5050`. Para acceder desde otro equipo utilice
`http://<IP-del-equipo>:5050`; el firewall y las políticas de red deben
permitir la conexión. Por defecto el servidor escucha en `0.0.0.0`;
`DASHBOARD_HOST` permite cambiar la interfaz.

La aplicación web usa `.venv`. Las tareas RFC usan `.venv-rfc` y requieren
PyRFC, el cliente SAP RFC y acceso autorizado. `requirements.txt` no instala
por sí solo el cliente RFC.

## Páginas e indicadores

| Ruta | Contenido |
| --- | --- |
| `/` | Resumen diario SAP, Work, paradas, APS, REDTAG, técnicos y reporte de turno; administración de turnos y reporte Hiperdrive. |
| `/kpis` | Breakdown SAP y APS, ofensores, MTTR, Hora Hombre y comparación de sistemas por turno. |
| `/pm` | Órdenes preventivas N2/ZM03, estado SAP, vencimiento y última revisión. |

Cada bloque de KPIs tiene filtros de fecha independientes. En el resumen,
la fecha SAP y el período REDTAG se seleccionan por separado. Pendientes del
área y Monitor OEE son aplicaciones independientes.

### PM

- **Pendiente:** sin cierre SAP ni confirmación activa IW41.
- **Notificada:** con confirmación activa, pero sin cierre técnico o definitivo;
  sigue abierta.
- **Cerrada:** SAP informa cierre técnico o definitivo.
- **Vencida:** orden abierta después de su cuarto día de plazo. Cuenta el día
  de creación y los sábados, pero no los domingos; se revisa hasta su cierre.

La última revisión indica la última consulta guardada, no la conexión actual
a SAP. Los contadores dependen del período y máquina elegidos. La página abre
con el mes actual: amplíe el rango para ver órdenes más antiguas. El filtro
usa la fecha de importación, que en históricos puede diferir de la creación
SAP mostrada. La fecha inicial del navegador usa UTC y puede adelantarse
respecto de la fecha local durante la noche. **Owner** es la descripción del
puesto responsable del aviso, no su autor.

### KPIs y cobertura

- **MTTR:** minutos positivos de parada divididos por las órdenes con parada.
  **Hora Hombre:** horas de trabajo SAP divididas por las órdenes con trabajo
  positivo. Se consideran órdenes TBM cerradas o notificadas asignadas a un
  turno A/B/C/D.
- **Breakdown SAP:** paradas confirmadas de máquinas del catálogo, asignadas a
  la fecha de la orden y divididas por el tiempo calendario del rango. Los
  gráficos de máquinas y estaciones permiten filtrar y cruzar sus aportes sin
  modificar el acumulado del área. El gráfico diario tiene filtros propios y
  distribuye cada avería según sus fechas SAP de inicio y fin entre días de
  23:00 a 23:00, contando una sola vez los avisos compartidos. Solo incluye
  intervalos positivos cuya duración difiere en como máximo un minuto de la
  duración SAP. Los avisos sin intervalo válido se cuentan como pendientes en
  la fecha operativa del aviso para informar cobertura, aunque pueden afectar
  otros días; no se imputan minutos estimados. Una hora 00:00 se interpreta
  como medianoche, pero puede requerir revisión en SAP. La base diaria es
  1.440 minutos por máquina, también para el día actual. Sin datos verificables
  muestra N/D; una cobertura incompleta puede subestimar el resultado.
- **Ofensores SAP:** agrupan el tiempo de avería de avisos TBM con parada
  activa. Haga clic en una barra para ver las órdenes. La modalidad SAP, o el
  tipo de defecto cuando corresponda, clasifica paradas eléctricas y mecánicas;
  las demás aparecen en «Otros o sin clasificar».
- **Comparación de sistemas:** muestra minutos acumulados por turno, no MTTR
  ni valores normalizados por producción. Excluye asignaciones ambiguas o
  avisos compartidos e informa la cobertura.

Revise siempre la cobertura de órdenes, equipos y máquinas sin identificar:
los datos incompletos no significan ausencia de paradas. Los avisos
compartidos se identifican para evitar duplicados. Las órdenes 7634107,
7635440, 7637542, 7640161, 7640170 y 7639627 están excluidas de las vistas
e indicadores TBM por imputación incorrecta.

El Breakdown APS se compara con SAP en el mismo rango, pero sus bases y
redondeos pueden diferir: APS usa días operativos de 23:00 a 23:00 y SAP
asigna la parada a la fecha de la orden. Los rangos que incluyen hoy consultan
APS directamente; los históricos se leen de SQLite o se consultan y guardan
si aún no existen. Si APS no responde y no hay captura, se muestra N/D.
Los gráficos de acumulado anual y evolución mensual APS comparten filtros y
total. Hiperdrive conserva la última captura válida y muestra su fecha.

## Tareas programadas

Las tareas usan la sesión interactiva configurada en Windows: el equipo debe
estar disponible y la sesión iniciada. `StartWhenAvailable` permite recuperar
ejecuciones omitidas según la configuración del Programador de tareas.

| Tarea | Función y horario configurado |
| --- | --- |
| `Correctivo HF - Dashboard` | Inicia la aplicación al iniciar sesión. |
| `Correctivo HF - Sincronizacion` | SAP, REDTAG y APS cada hora; refuerzos a las 06:50, 14:40 y 22:20. |
| `Correctivo HF - PM SAP` | Importa órdenes PM y revisa sus estados a las 07:00 y 16:00. |
| `Correctivo HF - Revision Breakdown SAP` | Revisa averías del día y los cuatro días operativos anteriores a las 07:10 y 16:10. |
| `Correctivo HF - Revision Breakdown SAP semanal` | Revisa los últimos 30 días operativos los lunes a las 03:10. |
| `Correctivo HF - Rangos APS` | Actualiza rangos históricos APS a las 08:00. |
| `Correctivo HF - Hiperdrive` | Actualiza la captura Hiperdrive a las 06:40. |
| `Correctivo HF - Autores SAP` | Actualiza el directorio de autores cada 30 días. |

Para instalar el inicio automático, la sincronización o las tareas específicas
de PM y rangos APS, respectivamente:

```powershell
.\install_dashboard_startup_task.ps1
.\install_sync_task.ps1
.\install_pm_sync_task.ps1
.\install_breakdown_review_task.ps1
.\install_aps_cache_task.ps1
```

**Atención:** `install_sync_task.ps1` también registra la tarea antigua
`Correctivo HF - PM` a las 07:30. Si ya existe `Correctivo HF - PM SAP`,
pueden quedar ambas activas. Revise las tareas antes de instalar o reinstalar;
no deshabilite ni elimine ninguna sin confirmar con el responsable.

Los horarios anteriores describen los instaladores; compruebe lo instalado y
el resultado efectivo en el Programador de tareas. Los lanzadores RFC, PM y
APS guardan salida y errores en `logs\`.

```powershell
Get-ScheduledTask | Where-Object { $_.TaskName -like 'Correctivo HF*' } |
    Select-Object TaskName, State
Get-ScheduledTaskInfo -TaskName 'Correctivo HF - PM SAP'
```

PM recupera fechas pendientes desde la última importación completada y
reconsulta los últimos siete días de creación; también revisa órdenes
cerradas recientes y sin fecha de creación verificada. Si falla una ejecución,
revise los registros y la última revisión de cada orden.

## Sincronización y configuración SAP

La sincronización es independiente de la aplicación. La ejecución normal
recupera fechas pendientes dentro de la ventana configurada y actualiza el día
actual. También puede ejecutar una fecha o un rango:

```powershell
.\.venv-rfc\Scripts\python.exe .\sync_sources.py
.\.venv-rfc\Scripts\python.exe .\sync_sources.py --date 2026-07-27
.\.venv-rfc\Scripts\python.exe .\sync_sources.py --from-date 2026-01-01 --to-date 2026-12-31
```

Si falta información RFC, Work o Semáforo, se conservan los datos disponibles
y el respaldo queda pendiente de reintento. Configure la ventana de recuperación
y la alerta con `SAP_BACKUP_LOOKBACK_DAYS` y `SAP_BACKUP_ALERT_HOURS`
(valores predeterminados: `7` y `30`). El estado aparece en la franja de
fuentes. Las consultas SAP se paginan y notifican si superan el límite seguro.

La revisión de Breakdown vuelve a consultar todos los avisos locales cuya
fecha de aviso o intervalo de avería guardado intersecta el período operativo;
incluye el día actual y los cuatro anteriores, y semanalmente los últimos 30
días. Se consulta cada aviso compartido una sola vez y se actualiza su registro
existente; los datos anteriores se conservan si SAP falla. La revisión no
descubre por sí sola órdenes ausentes ni cambios de avisos antiguos cuyo
intervalo guardado estaba fuera del período. Si hay errores, se supera el límite
de 5.000 avisos o quedan pendientes al agotarse una hora, la tarea falla:
revise sus registros `review_breakdown_*.log` en `logs\`.

La sincronización productiva usa RFC y no requiere SAP GUI. Configure para la
cuenta de la tarea `SAP_HOST`, `SAP_SYSNR`, `SAP_CLIENT`, `SAP_RFC_USER` y
`SAP_RFC_PASSWORD` mediante variables de entorno o el mecanismo seguro
aprobado por TI. No guarde credenciales en archivos del proyecto.

## Fuentes y datos

- **SAP:** usa primero `reporte_YYYY-MM-DD.html`; de no existir, consulta
  `SAP_REPORT_URL`. Los turnos son Noche/T1 (23:00–07:00), Mañana/T2
  (07:00–15:00) y Tarde/T3 (15:00–23:00). Las capturas RFC tienen prioridad
  sobre web e histórico para evitar duplicados.
- **REDTAG:** consulta el endpoint corporativo en modo de solo lectura y usa
  SQLite como respaldo. `REDTAG_DETAIL_URL` y `REDTAG_ASSIGNMENT_URL` cambian
  las URL de cierres y asignaciones tanto para la aplicación como para la
  sincronización; `REDTAG_DIRECTORY_LOOKUP_LIMIT` limita las búsquedas nuevas
  de nombres.
  Los turnos A/B/C/D y sus técnicos se administran desde la interfaz.
- **APS:** conserva breakdown diario y mensual en SQLite. Los rangos
  históricos consultados se actualizan mediante la tarea de las 08:00.
- **Catálogo:** `Base de datos GDM.xlsx` relaciona máquinas, equipos y
  subsistemas. Los autores SAP y nombres REDTAG se guardan en SQLite; si falla
  una búsqueda de autor, se conserva el último nombre disponible.

El primer acceso autorizado a Administración turnos permite establecer una
contraseña; la aplicación guarda un hash `scrypt`. `GET /api/dashboard` lee
la caché: `refresh=1` no inicia una sincronización. Use la acción disponible
en la interfaz o el sincronizador bajo supervisión. Las URL configurables de
la aplicación no implican que las tareas usen las mismas variables; revise
cada script antes de cambiar una fuente.

## Archivos principales

| Archivo o carpeta | Función |
| --- | --- |
| `app.py`, `database.py` | Aplicación Flask, API y persistencia SQLite. |
| `sources.py`, `sap_rfc.py`, `rfc_snapshot_compare.py` | Lectura, conciliación y consultas SAP; el último también se usa en producción. |
| `pm_source.py`, `sync_pm_sources.py` | Extracción y seguimiento PM. |
| `oee_source.py`, `redtag_source.py`, `reliability.py` | Fuentes APS/REDTAG y cálculos de confiabilidad. |
| `sync_sources.py`, `sync_sap_damage.py`, `sync_aps_ranges.py`, `sync_hyperdrive.py` | Sincronizaciones y capturas operativas. |
| `templates\`, `static\` | HTML, JavaScript y estilos. |
| `Base de datos GDM.xlsx`, `instance\`, `logs\` | Catálogo, base y configuración local, y registros. |

Los scripts `audit_*.py`, `backfill_*.py`, `compare_mttr_breakdown.py` y
`reconcile_historical_data.py` son auxiliares y algunos escriben datos. No
los ejecute, mueva ni elimine sin revisar su función. Antes de intervenir los
datos, coordine un respaldo consistente de SQLite; no copie ni borre sus
archivos mientras haya procesos activos sin un procedimiento apropiado.

## Pruebas

```powershell
python -m pytest -q tests\test_app.py
```
