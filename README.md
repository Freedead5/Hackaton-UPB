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

### Piloto B2B y horarios

La demo conserva el banco dedicado de 24 puertas de Trans Copacabana y crea una sede/banco ficticio separado para El Dorado. Inicia sesión con `eldorado_envios`, `eldorado_recepcion` o `eldorado_ventanilla`; comparten la contraseña de demo configurada en `SMARTLOCKER_DEMO_PASSWORD`. La cuenta `demo` administra la empresa Trans Copacabana. La sede `BOA-CARGO-SCZ` queda registrada como futura e inactiva hasta que BoA habilite un punto de entrega.

Las guías e historial anteriores se asignan a Trans Copacabana al aplicar la migración B2B. Los registros nuevos, consultas, pagos y retiros se aíslan por empresa en PostgreSQL. Las sedes pueden compartir un banco mediante `/api/v1/sites/{codigo}/access`; los detalles de paquetes siguen privados y solo se expone el indicador agregado de ocupación. Los contratos mensuales, horarios, ventanas de retiro y la ampliación no destructiva de bancos se configuran desde **Almacén** (cuenta administradora de la empresa). La puesta en marcha y el recargo por retiro compartido son opcionales; el retiro normal no añade un cobro al destinatario.

En **Viajes disponibles**, selecciona modalidad y empresa. La lista se actualiza al cambiar entre **Terrestre** (Trans Copacabana, El Dorado) y **Aéreo** (BoA Cargo). Solo se muestran salidas existentes, con capacidad confirmada, fuente reciente y salida al menos dos horas después del registro. No se crean buses, vuelos ni horarios desde la aplicación: los endpoints antiguos responden `405`. Los horarios demo están identificados como ficticios.

No se encontró documentación pública de API ni acceso autorizado a datos operativos en vivo. Los sitios enlazados sirven como canales de consulta; cuando un operador entregue una programación y autorice su uso, una persona administradora puede importar el JSON desde **Viajes disponibles**. El importador conserva URL oficial, fecha de actualización y referencia de autorización; horarios con más de 24 horas no se ofrecen para vincular. Los datos de capacidad o placa faltantes siguen pendientes de confirmación manual.

| Operador | Fuente pública consultada | Datos / resultado | Acceso pendiente |
|---|---|---|---|
| Trans Copacabana S.A. | [Encomienda y carga](https://transcopacabanasa.com.bo/index.php/destinos/carga-encomienda) | Información pública del servicio; no se verificó API de horarios, estado o capacidad. La app muestra únicamente sus datos demo/importados. | API o archivo oficial de salidas, credenciales/convenio y confirmación de capacidad. |
| El Dorado | [Encomienda y carga](https://www.flotaeldorado.com/encomienda-y-carga) · [Pasajes](https://www.flotaeldorado.com/pasajes-de-bus) | Canales públicos de servicio y pasajes; no se verificó API de horarios, estado o carga. | API o programación oficial autorizada y confirmación de capacidad. |
| BoA Cargo | [BoA](https://www.boa.bo/) · [Trámite oficial de carga aérea](https://www.gob.bo/tramites/transporte-de-carga-por-via-aerea) | La web de BoA bloqueó la consulta automatizada; el trámite público describe el proceso de carga, no una API de horarios o liberación. La sede demo permanece inactiva hasta que BoA habilite un punto. | Convenio, API/archivo de vuelos, datos de capacidad y autorización de entrega/liberación en el punto habilitado. |

No hay conexión en vivo, compra/reserva de pasajes ni credenciales de operador configuradas. El importador rechaza URL fuera de los dominios oficiales registrados y requiere una referencia de autorización; secretos futuros deben configurarse del lado servidor, no en el frontend.

El archivo de importación incluye `source_url`, `source_updated_at`, `authorization_reference` y `departures`. `carrier_company_id` lo toma de la empresa seleccionada. Ejemplo ficticio:

```json
{
  "source_url": "https://transcopacabanasa.com.bo/index.php/destinos/carga-encomienda",
  "source_updated_at": "2026-12-06T09:00:00-04:00",
  "authorization_reference": "CODIGO-DE-AUTORIZACION-DEL-OPERADOR",
  "departures": [{
    "transport_mode": "terrestre",
    "vehicle_code": "TC-104",
    "external_reference": "SCZ-LPZ-0900",
    "origin": "SCZ",
    "destination": "LPZ",
    "scheduled_at": "2026-12-06T09:00:00-04:00",
    "estimated_arrival_at": "2026-12-06T18:00:00-04:00",
    "plate": null,
    "max_weight_kg": 500,
    "max_volume_cm3": 12000000
  }]
}
```

La placa y ambos límites de capacidad son opcionales; si falta la capacidad, la salida importada se conserva como referencia pero no se ofrece para asignación hasta que la capacidad sea confirmada.

El retiro aéreo sigue requiriendo que un operador registre llegada y liberación/listo para entregar antes de recibir el paquete. No se conectan sistemas de BoA ni se modelan aduana, inspección o liberación aeroportuaria. En demo, el control de puertas, avisos y pagos manuales siguen simulados.

## Recorrido de demostración

1. En **Envíos**, elige modalidad y empresa, una ruta (`LPZ → SCZ`) y un paquete ficticio. Una encomienda de una pieza, liviana/mediana, compatible y autorizada puede optar por casillero. Prepago, pago al destino y cuenta corporativa obedecen la regla configurada por la empresa. Carga se determina desde 30 kg, mudanza o bulto grande y siempre requiere rack/ventanilla.
2. Selecciona una salida disponible o deja la guía pendiente de transporte. La salida debe ser de la empresa y modalidad elegidas y tener al menos dos horas de margen. En **Viajes disponibles**, vincula una guía a una salida existente; **Confirmar paquetes cargados**, salida y llegada son acciones distintas. Una programación o aterrizaje no confirma por sí solo el movimiento de esa encomienda.
3. En **Recepción**, busca la guía y confirma medidas. Para carga aérea nacional, primero registra arribo y **liberación/listo para entregar** del operador; el piloto no cubre aduana, inspección ni liberación de carga real. Reserva un casillero solo si el paquete califica; en caso contrario usa rack.
4. Confirma el depósito físico. En modo demo el controlador simula las puertas. El QR de identificación no sirve para abrir: el QR de retiro de un solo uso se habilita tras el depósito y la cita.
5. Escanea el QR de retiro, simula apertura y confirma retiro y cierre para liberar la puerta y contar el retiro una sola vez. Los paquetes en rack se entregan en ventanilla con comprobación de identidad y pago pendiente.
6. **Almacén** presenta disponibilidad y métricas de ocupación, solicitudes sin cupo, reservas, permanencia, retiros y vencimientos. Al ampliar el banco se agregan puertas sin borrar ubicaciones, reservas ni historial.

Cada registro aparece en **Envíos registrados** y se puede abrir desde la búsqueda superior. Desde su ficha se puede editar el paquete y asignar una salida antes de la carga. Las bandejas de Buses, Recepción, Almacén y Retiro muestran las guías de cada etapa. **Ver todas las guías** permite consultar las demás.

### Cita de retiro en casillero (24 horas)

1. Tras confirmar el depósito en casillero, el operador obtiene **Mostrar código para programar retiro** en Recepción, Almacén o Retiro y comparte guía y código privado con el destinatario.
2. En [Portal de clientes](http://127.0.0.1:5173/clientes?tipo=locker), consulta la cita y selecciona hora dentro del horario real de la sede. La consulta no abre la puerta, consume el QR ni cuenta como retiro; el plazo vence 24 horas después de la hora agendada.
3. El QR/PIN no es válido antes de la cita. Al vencer, el retiro se rechaza; el operador confirma físicamente el retorno a rack desde Almacén. El cliente necesita una nueva asignación/cita sujeta a cupo.
4. Solo la apertura válida y la confirmación de retiro/cierre liberan el casillero y registran el retiro.

### Cita de retiro en rack / ventanilla

1. Una vez confirmado el depósito en rack, pulsa **Mostrar código para programar retiro** en Recepción, Almacén o Retiro. Comparte la guía y su código privado con el destinatario.
2. En [Portal de clientes](http://127.0.0.1:5173/clientes), el destinatario abre la guía con ese código y selecciona fecha y hora en horario de Bolivia. También puede avisar su llegada sin una cita previa.
3. Al llegar, pulsa **Ya llegué** y muestra la referencia en ventanilla. En el panel de la empresa, la campana y **Citas y llegadas a ventanilla** indican la nueva llegada.
4. El operador pulsa **Preparar paquete** para reconocer el aviso y ver la posición. La confirmación de entrega sigue el flujo habitual de identidad y pago.

Los recursos editables de identidad están en `frontend/public/brand/smartlocker-logo.svg`, `smartlocker-logo-monochrome.svg` e `smartlocker-isotipo.svg`; el isotipo se usa como favicon. La dirección local es para la demo en este equipo. Para que el destinatario use su propio teléfono, el portal y la API deben estar alojados en una dirección accesible para él.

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
