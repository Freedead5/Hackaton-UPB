# SmartLocker Bimodal

Prototipo local para registrar, transportar, recibir, almacenar y entregar encomiendas. React y TypeScript consumen FastAPI. PostgreSQL conserva la trazabilidad, el catálogo del almacén y los estados de operación.

## Ejecutar en Windows

Desde la raíz del proyecto, usa la instancia dedicada si tienes PostgreSQL 17 instalado. El script inicia la base `smartlocker` en `55432` y configura `backend/.env`. Si usas otro PostgreSQL, define `SMARTLOCKER_DATABASE_URL` a partir de `backend/.env.example`.

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\backend\scripts\Start-LocalPostgres.ps1
cd backend
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8001 --reload
```

Si el entorno virtual ya existe, usa su ejecutable sin volver a crearlo. La migración se aplica una vez por base y se conservan las guías anteriores. En otra terminal:

```powershell
cd frontend
npm.cmd ci
$env:VITE_API_URL = 'http://127.0.0.1:8001/api/v1'
npm.cmd run dev
```

Abre [SmartLocker](http://127.0.0.1:5173). La [API interactiva](http://127.0.0.1:8001/docs) y [salud de PostgreSQL](http://127.0.0.1:8001/health) están disponibles por separado. Con Docker puedes usar `docker compose up --build`; Compose configura sus propios puertos y volumen.

## Datos y usuarios de demostración

**Entrar a la demo** inicia sesión con `demo` y `SmartLockerDemo!`. Para probar permisos, los usuarios `envios`, `recepcion` y `ventanilla` usan la misma contraseña de demostración. Puedes cambiarla para una base nueva con `SMARTLOCKER_DEMO_PASSWORD` antes de crear las cuentas. El modo de demostración está pensado para ejecución local.

- `SMARTLOCKER_DEMO_INVENTORY=occupied` carga datos ficticios consistentes y alertas al iniciar una base nueva.
- `SMARTLOCKER_DEMO_INVENTORY=empty` carga el catálogo y las rutas sin crear encomiendas nuevas. El modo vacío se elige antes de sembrar la base.
- `python -m app.seed --mode occupied` permite sembrar una base vacía desde `backend`. La carga es repetible.
- `SMARTLOCKER_SIMULATED=false` deshabilita el controlador simulado y la importación/reinicio de FlexSim. `SMARTLOCKER_DEMO=false` omite la creación de cuentas y datos ficticios. Para aprovisionar un administrador en ese caso, usa `python -m app.seed --admin TU_USUARIO`.

## Recorrido de demostración

1. En **Envíos**, registra una encomienda de La Paz a Santa Cruz (`LPZ → SCZ`) con una pieza sencilla, por ejemplo 30 × 22 × 18 cm y 2,4 kg. Marca autorización para autoservicio y confirma el prepago. El sistema recomienda una salida y genera la guía y un QR de identificación.
2. En **Buses**, busca la salida asignada. Registra la salida real y luego la llegada. Para las rutas con destino Santa Cruz, **Recepción** usa el almacén de la Terminal Bimodal.
3. En **Recepción**, abre la guía en la bandeja, búscala o carga la imagen de su QR. Verifica las medidas, reserva una posición y confirma el depósito físico. Aparecerá un QR seguro de retiro si corresponde a casillero.
4. En **Retiro**, pega el código o escanea la imagen del QR de retiro. Valida, simula la apertura y confirma el retiro y cierre. En **Almacén** podrás ver la posición nuevamente libre.
5. Para probar el otro canal, registra una guía por pagar. Guárdala en un rack, registra el cobro de ventanilla y verifica la cédula del destinatario antes de entregar.
6. En **Alertas**, consulta las guías ficticias con más de 72 horas. El aviso simulado se registra en PostgreSQL. Las guías notificadas pasan a **Notificadas** y siguen disponibles para retirar.

Cada registro aparece en **Envíos registrados** y se puede abrir desde la búsqueda superior. Desde su ficha se puede editar el paquete y asignar una salida antes de la carga. Las bandejas de Buses, Recepción, Almacén y Retiro muestran las guías de cada etapa. **Ver todas las guías** permite consultar las demás.

### Cita de retiro en rack

1. Una vez confirmado el depósito en rack, pulsa **Mostrar código para programar retiro** en Recepción, Almacén o Retiro. Comparte la guía y su código privado con el destinatario.
2. En [Portal de clientes](http://127.0.0.1:5173/clientes), el destinatario abre la guía con ese código y selecciona fecha y hora en horario de Bolivia. También puede avisar su llegada sin una cita previa.
3. Al llegar, pulsa **Ya llegué** y muestra la referencia en ventanilla. En el panel de la empresa, la campana y **Citas y llegadas a ventanilla** indican la nueva llegada.
4. El operador pulsa **Preparar paquete** para reconocer el aviso y ver la posición. La confirmación de entrega sigue el flujo habitual de identidad y pago.

La dirección local es para la demo en este equipo. Para que el destinatario use su propio teléfono, el portal y la API deben estar alojados en una dirección accesible para él.

Los pagos se registran manualmente. El lector usa la imagen QR o el texto que entrega un lector externo. El control de puerta y los canales SMS/WhatsApp funcionan en modo simulado. El proyecto exporta datos a FlexSim e importa sus resultados a tablas separadas; el modelo de FlexSim se ejecuta fuera de la web.

## Verificación

```powershell
cd backend
.\.venv\Scripts\python.exe -m pip install -e ".[test]"
.\.venv\Scripts\python.exe -m pytest -q
cd ..\frontend
npm.cmd run lint
npm.cmd run build
```

Las pruebas de integración crean y eliminan exclusivamente un esquema temporal en PostgreSQL. Usa `SMARTLOCKER_TEST_DATABASE_URL` para dedicar una base a las pruebas. Consulta [arquitectura y reglas](docs/architecture.md), [modelo entidad-relación](docs/data-model.md) y [ejemplos API y FlexSim](docs/api-examples.md).
