# SmartLocker Bimodal

Prototipo de logística terrestre para la Bodega N.º 19 de la Terminal Bimodal de Santa Cruz. La solución combina software de trazabilidad y módulos de casilleros inteligentes con la reutilización de los racks que ya pertenecen a la bodega. La operación pesada continúa atendida por personal en recepción/ventanilla.

## Alcance del piloto

- **Empresas iniciales:** Trans Copacabana S.A. y El Dorado. La sede del piloto es la Bodega N.º 19.
- **Operación terrestre:** cada empresa registra sus buses y viajes en PostgreSQL. Los vuelos y guías aéreas históricas conservan su trazabilidad.
- **Encomienda:** sobres y paquetes de una pieza compatibles con un casillero, sujetos a autorización y reglas de pago del operador.
- **Carga:** desde 30 kg, mudanzas o bultos incompatibles con lockers. No se asigna a casillero; utiliza un rack codificado existente y retiro asistido en horario laboral. La app no impone un límite global de peso para Carga; cada posición de rack conserva su capacidad física configurada.
- **Módulo de referencia:** 24 puertas (12 S, 8 M y 4 L). Dimensiones interiores y peso máximo:

  | Tamaño | Interior | Abertura útil / holgura | Peso |
  |---|---:|---:|---:|
  | S | 50 × 20 × 60 cm | 48 × 18 × 58 cm | 10 kg |
  | M | 50 × 40 × 60 cm | 48 × 38 × 58 cm | 15 kg |
  | L | 50 × 60 × 60 cm | 48 × 58 × 58 cm | 25 kg |

- **Acceso a la sede:** lunes a sábado, 07:00–20:00; domingos y feriados configurados, 07:00–16:00 (hora de Bolivia). Los feriados se registran por sede y las citas fuera del horario aplicable se rechazan.
- **Retiro:** la cita de casillero dura 24 horas desde la hora agendada. Consultar una guía o cita no consume la credencial; el retiro confirmado es el que registra la entrega y libera el espacio. Cuando una cita vence, el operador confirma la devolución física al rack antes de asignar otra cita.
- **Comercial:** valores de referencia de la propuesta, no una cotización contractual verificada: Bs 28.500 de instalación del módulo piloto y Bs 850 mensuales por software, soporte y mantenimiento. La puesta en marcha y el cobro por retiro compartido son configurables; el retiro normal no añade recargo al destinatario. No hay facturación fiscal ni pagos nuevos.

Los racks existentes no se venden ni se reemplazan en este alcance: se codifican y monitorizan. La ampliación de lockers agrega puertas sin borrar posiciones, asignaciones ni eventos existentes. La apertura de puertas, avisos y pagos manuales continúan simulados en esta demo.

## Ejecutar en Windows

Desde la raíz del proyecto:

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\backend\scripts\Start-LocalPostgres.ps1
cd backend
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8001 --reload
```

En otra terminal:

```powershell
cd frontend
npm.cmd ci
npm.cmd run dev
```

Abre [SmartLocker](http://127.0.0.1:5173). Vite reenvía `/api` a `http://127.0.0.1:8001` por defecto. Si cambias el puerto del backend, configura `SMARTLOCKER_API_TARGET` desde `frontend/.env.local`. Consulta el estado y la versión de FastAPI mediante [el diagnóstico](http://127.0.0.1:5173/api/v1/health) y las rutas mediante [OpenAPI](http://127.0.0.1:8001/docs). En Docker, `docker compose up --build` usa el backend por la red interna del proyecto.

Si PostgreSQL rechaza la autenticación, revisa `SMARTLOCKER_DATABASE_URL` en `backend/.env` con el usuario y la contraseña de la instancia existente. Conserva `SMARTLOCKER_SECRET` para que sigan funcionando las credenciales emitidas. El script de Windows crea una contraseña aleatoria al inicializar una instancia nueva.

## Publicar la demo en Netlify

1. Despliega FastAPI con una base de demostración en la nube. Si usas Render, crea un Blueprint desde la rama actualizada del repositorio. `render.yaml` prepara un servicio web y PostgreSQL privados entre sí y genera el secreto JWT y la contraseña demo en el servidor. Espera a que `https://<tu-api>.onrender.com/health` responda con PostgreSQL disponible. El plan gratuito de Render suspende el servicio tras inactividad y su base vence a los 30 días.
2. Importa la rama actualizada en Netlify y agrega `SMARTLOCKER_PUBLIC_API_ORIGIN` con el origen HTTPS de FastAPI, por ejemplo `https://<tu-api>.onrender.com`. `netlify.toml` establece `frontend` como directorio base y publica `dist`. La compilación reenvía `/api` a FastAPI y mantiene las rutas directas de React como `/clientes` y `/plataforma`.
3. Publica y verifica `/api/v1/health` desde el dominio público `.netlify.app`. Para mostrar el flujo B2B, entra como `demo` con la contraseña generada en el backend. Comparte esa contraseña solo con las personas que operarán la demo.

Para un despliegue manual con Netlify Drop, compila desde `frontend` y sube la carpeta `dist` resultante:

```powershell
$env:SMARTLOCKER_PUBLIC_API_ORIGIN = 'https://tu-api.onrender.com'
npm.cmd ci
npm.cmd run build:netlify
```

## Datos de demostración

La cuenta `demo` administra Trans Copacabana. `envios`, `recepcion` y `ventanilla` prueban los roles operativos. Las cuentas `eldorado_envios`, `eldorado_recepcion` y `eldorado_ventanilla` muestran el aislamiento entre empresas. `plataforma.demo` accede por `/plataforma`. Todas usan `SmartLockerDemo!` por defecto. Configura `SMARTLOCKER_DEMO_PASSWORD` antes de sembrar una base nueva para cambiarlo.

- `SMARTLOCKER_DEMO_INVENTORY=empty`: catálogo, sedes, salidas ficticias e inventario vacío.
- `SMARTLOCKER_DEMO_INVENTORY=occupied`: añade guías ficticias en distintas etapas, incluidos Carga en rack y una cita de casillero vencida.
- `python -m app.seed --mode occupied`: carga repetible desde `backend`.
- La suite de integración requiere una base PostgreSQL exclusiva mediante `SMARTLOCKER_TEST_DATABASE_URL`.

Las guías, eventos y datos de empresas anteriores no se eliminan al aplicar la migración. La migración inactiva el operador aéreo y sus buses para evitar nuevas asignaciones, pero conserva sus referencias históricas.

## Viajes, identidad y accesos

En **Viajes**, los perfiles de Envíos y Gerencia pueden registrar buses, programar salidas y consultar el historial. El selector de **Envíos** filtra por empresa, ruta, cupo y una anticipación mínima de dos horas. La API valida los mismos criterios al guardar. Las guías sin salida quedan pendientes y permiten vincular un viaje después. El registro de viajes funciona con PostgreSQL y distingue las salidas ficticias de las internas. Los archivos previamente importados conservan su trazabilidad.

- **Plataforma (`/plataforma`).** Administra empresas, sedes, usuarios, módulos y contratos. Para crear un administrador propio, usa `python -m app.seed --admin nombre` desde `backend`.
- **Empresas (`/`).** Gerencia y operadores trabajan sobre las guías de su empresa. Los operadores tienen una sede de trabajo asignada y gerencia puede consultar las sedes autorizadas.
- **Clientes (`/clientes`).** La consulta pública muestra estado, sede y horario. Para vincular una guía a una cuenta, solicita a la empresa el código privado de titularidad. El destinatario puede consultar su historial, agendar el retiro y avisar su llegada a ventanilla desde el portal.

Guarda los logos oficiales autorizados en `frontend/public/brand/operators/`, con un nombre que coincida con el identificador de la empresa, por ejemplo `el-dorado.png`. Vincula `/brand/operators/el-dorado.png` desde **Plataforma**. Hasta contar con el archivo, se muestra el nombre comercial.

## Recorrido para probar

1. Inicia sesión como `demo`. En **Envíos**, registra una encomienda o Carga: completa origen, destino, dimensiones y peso; la tarifa terrestre de demostración se calcula automáticamente. Un paquete dentro de S/M/L y hasta el límite de peso puede ser Encomienda; desde 30 kg, mudanza o incompatibilidad con la abertura se maneja como Carga asistida.
2. Elige una salida compatible o guarda la guía pendiente. En **Viajes**, registra la programación, vincula la guía, confirma la carga y registra la salida y el arribo.
3. En **Recepción**, confirma la recepción física de la pieza, verifica las condiciones y reserva una posición. Carga y excepciones se atienden en rack por ventanilla.
4. Confirma el depósito. El QR/PIN de retiro se habilita tras confirmar depósito y cita. En **Portal de retiro**, consulta solo con el número de guía; una consulta es de solo lectura y no marca retiro ni consume credenciales.
5. Para casillero, agenda dentro del horario de la sede. A las 24 horas vence la cita; un operador confirma el retorno al rack y el destinatario agenda de nuevo. Para Carga o paquetes grandes, verifica identidad y entrega por ventanilla.
6. En **Almacén**, revisa ocupación, registra incidencias y codifica racks propios. En **Tablero**, gerencia puede revisar muestras y percentiles y comparar costos con supuestos editables de instalación y mensualidad.

El controlador de casilleros y los avisos del prototipo funcionan en modo simulado.

## Verificación

```powershell
cd backend
.\.venv\Scripts\python.exe -m pytest -q
cd ..\frontend
npm.cmd run lint
npm.cmd run build
```

Consulta [arquitectura y reglas](docs/architecture.md), [modelo entidad-relación](docs/data-model.md) y [ejemplos API y FlexSim](docs/api-examples.md).
