# Modelo de datos

```mermaid
erDiagram
    DESTINATIONS ||--o{ WAREHOUSES : ubica
    WAREHOUSES ||--o{ WAREHOUSE_HOLIDAYS : calendario
    DESTINATIONS ||--o{ GUIDE_COUNTERS : secuencia
    DESTINATIONS ||--o{ DEPARTURES : ruta
    BUSES ||--o{ DEPARTURES : realiza
    DEPARTURES o|--o{ PARCELS : transporta
    PEOPLE o|--o{ PARCELS : remite
    PEOPLE o|--o{ PARCELS : recibe
    WAREHOUSES ||--o{ RACKS : contiene
    WAREHOUSES ||--o{ LOCKER_MODULES : contiene
    RACKS ||--o{ RACK_LEVELS : organiza
    RACK_LEVELS o|--o{ SLOTS : distribuye
    LOCKER_MODULES o|--o{ SLOTS : agrupa
    PARCELS ||--o{ STORAGE_ASSIGNMENTS : ocupa
    SLOTS ||--o{ STORAGE_ASSIGNMENTS : historial
    SLOTS ||--o| LOCKER_STATE : sensor_simulado
    PARCELS ||--o{ QR_TOKENS : autoriza
    PARCELS ||--|| PAYMENTS : liquida
    PAYMENTS ||--o{ PAYMENT_TRANSACTIONS : registra
    PARCELS ||--o{ PARCEL_EVENTS : traza
    OPERATORS o|--o{ PARCEL_EVENTS : opera
    PARCELS ||--o{ ALERTS : permanece
    ALERTS o|--o{ NOTIFICATIONS : recuerda
    PARCELS ||--o{ NOTIFICATIONS : informa
    DEPARTURES ||--o{ TRIP_EVENTS : audita
    OPERATORS ||--o{ PLATFORM_EVENTS : configura
    CUSTOMER_ACCOUNTS ||--o{ CUSTOMER_SHIPMENTS : vincula
    PARCELS ||--o| CUSTOMER_SHIPMENTS : verifica
```

- `parcels` contiene una clave numérica y una guía única. El volumen se calcula en PostgreSQL a partir de las tres dimensiones. Las fechas se guardan con zona horaria y se muestran en horario boliviano.
- `people` conserva cédula, complemento y celular como texto; el par cédula y complemento identifica a una persona. El seguimiento público devuelve únicamente campos logísticos.
- `slots` conserva dimensiones interiores/nominales, las tres aberturas útiles, carga y coordenadas. La posición ocupada se deriva de la guía activa. `storage_assignments` conserva las asignaciones anteriores.
- `warehouses` guarda horario L-S, horario de domingo y horario festivo; `warehouse_holidays` registra las fechas festivas por sede para validar citas en hora local.
- `payments` conserva importes NUMERIC en bolivianos. Cada cobro enlaza usuario, método, hora y UUID de reintento.
- `parcel_events` conserva fecha, guía, actor, estados y posiciones previas/nuevas y observación. La API ofrece lectura cronológica.
- `qr_tokens` conserva la huella del token, guía, casillero, caducidad y revocación. El PNG se entrega al emitir la credencial.
- `notifications` separa canal, tipo, intentos, error, envío simulado y resolución. `alerts` es única por guía y tipo.
- `simulation_events` conserva el UUID de origen del evento de FlexSim. Sus importaciones son repetibles y pueden consultarse sin modificar las operaciones.
- `trip_events` y `platform_events` conservan auditoría de solo adición. `customer_accounts` guarda contraseñas con Argon2 y `customer_shipments` registra la vinculación verificada de cada guía.

El [esquema inicial](../backend/app/infrastructure/sql/schema.sql), [modelo operativo](../backend/app/infrastructure/sql/002_operations.sql), [catálogo físico](../backend/app/infrastructure/sql/003_layout.sql) y [alcance terrestre](../backend/app/infrastructure/sql/011_terrestrial_locker_scope.sql) se aplican en secuencia. Los filtros de posición y el acceso a datos personales requieren cuenta de operador.
