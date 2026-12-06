# API y formato de intercambio FlexSim

La API interactiva está en [Swagger](http://127.0.0.1:8001/docs). La base de rutas es `/api/v1`. En Swagger, usa **Authorize** para pegar el JWT de la respuesta de inicio de sesión.

## Peticiones desde PowerShell

```powershell
$base = "http://127.0.0.1:8001/api/v1"
$session = Invoke-RestMethod "$base/auth/login" -Method Post -ContentType "application/json" -Body '{"username":"demo","password":"SmartLockerDemo!"}'
$auth = @{ Authorization = "Bearer $($session.access_token)" }
Invoke-RestMethod "$base/warehouse/summary" -Headers $auth
Invoke-RestMethod "$base/departures?origin=LPZ&destination=SCZ" -Headers $auth
Invoke-RestMethod "$base/alerts/pending" -Headers $auth
```

## Registrar un envío

Envía este JSON a `POST /shipments` con el JWT de una cuenta de envíos o administración. Omite `departure_id` para usar la recomendación automática.

```json
{
  "sender": {"full_name":"Remitente ficticio","identity_number":"FIC-S001","phone":"00000000"},
  "recipient": {"full_name":"Destinatario ficticio","identity_number":"FIC-D001","phone":"00000000"},
  "origin":"LPZ", "destination":"SCZ", "width_cm":30, "height_cm":22, "depth_cm":18, "weight_kg":2.4,
  "pieces":1, "description":"Material de oficina", "fragile":false, "authorized":true,
  "mode":"prepago", "amount":"45.00", "confirm_payment":true
}
```

La respuesta incluye `id`, `guide`, `status`, `departure_id`, datos de bus y saldo. Descarga el PNG de identificación en `GET /shipments/{id}/qr`.

| Operación | Endpoint | Ejemplo de cuerpo |
| --- | --- | --- |
| Partida y llegada | `POST /departures/{id}/depart`, `POST /departures/{id}/arrive` | Sin cuerpo |
| Leer identificación | `POST /reception/scan` | `{"value":"SMARTLOCKER:GUIA:SCZ-261205-0001"}` |
| Verificar recepción | `POST /reception/verify` | `{"guide":"SCZ-261205-0001","weight":2.4,"damaged":false}` |
| Recomendar y reservar | `POST /reception/recommend-position`, `POST /reception/reserve` | `{"guide":"SCZ-261205-0001"}` |
| Confirmar depósito | `POST /reception/confirm-storage` | `{"guide":"SCZ-261205-0001","present":true,"closed":true}` |
| Validar y abrir | `POST /pickup/validate-qr`, `POST /pickup/authorize-opening` | `{"token":"SBL1_…"}` |
| Cerrar retiro | `POST /pickup/confirm` | `{"token":"SBL1_…","removed":true,"closed":true}` |
| Cobrar ventanilla | `POST /pickup/register-payment` | `{"guide":"SCZ-261205-0001","amount":"45.00","method":"efectivo","request_id":"d3299682-7c4e-4adf-8825-858e12825050"}` |
| Entregar en ventanilla | `POST /pickup/assisted` | `{"guide":"SCZ-261205-0001","identity_number":"FIC-D001","confirmed":true}` |
| Registrar aviso simulado | `POST /alerts/{id}/notify` | `{"channel":"sms"}` |

Un depósito exitoso devuelve `shipment` y, para casillero elegible, `credential` con `token`, `image` PNG en base64 y `expires_at`. El estado de la posición y la bitácora se consultan en `GET /warehouse/positions/{code}`. El registro público reducido está en `GET /tracking/{guide}`.

## FlexSim

Autenticado como administrador, exporta `GET /simulation/export/json` o `GET /simulation/export/csv?dataset=inventory`. Los demás conjuntos CSV son `positions`, `departures`, `events` y `movements`. `GET /simulation/warehouse-layout?scenario=E1` devuelve solo racks. `GET /simulation/parameters?equivalent_capacity=48` etiqueta la capacidad equivalente del experimento. FlexSim aplica ese límite en su configuración.

Para importar el resultado de una réplica, envía a `POST /simulation/import-events`:

```json
{
  "events": [{
    "id":"348e44a6-77a9-4f09-9d67-31a348828de5",
    "scenario":"E2",
    "kind":"almacenamiento",
    "occurred_at":"2026-12-05T14:20:00-04:00",
    "guide":"SCZ-261205-0001",
    "slot_code":"R3-N2-C",
    "data":{"replication":1,"seconds":38}
  }]
}
```

Cada UUID identifica un evento de la simulación. Reenviar el mismo lote conserva una sola copia. `data` contiene mediciones de proceso sin datos personales. `POST /simulation/reset-demo?scenario=E2` limpia únicamente los eventos importados de ese escenario. Consulta `GET /metrics` para indicadores de operación y los eventos importados por separado para evaluar las réplicas.
