# Arquitectura de SmartLocker Bimodal

```mermaid
flowchart LR
    UI["React · Plataforma, Empresas y Clientes"] --> API["FastAPI · REST, JWT y Pydantic"]
    API --> USE["Casos de uso · transporte, almacén y notificación"]
    USE --> RULES["Dominio · estados, compatibilidad y recomendación"]
    USE --> STORE["Repositorio PostgreSQL · Psycopg"]
    STORE --> PG[("PostgreSQL")]
    USE --> SIMLOCK["Controlador simulado · puerta y presencia"]
    USE --> NOTICE["Proveedor simulado · SMS y WhatsApp"]
    API --> IO["CSV y JSON · FlexSim"]
    CLOCK["Revisión cada minuto"] --> USE
```

Las rutas y validaciones se organizan en `backend/app/presentation/api`. Las reglas de capacidad, clasificación y transiciones están en `domain` y `application`. PostgreSQL aplica claves foráneas, guías únicas, correlativos y un índice parcial que impide la doble ocupación. El adaptador mantiene las migraciones SQL ordenadas y registra cada versión aplicada. Las mutaciones usan una transacción con bloqueo asesor de almacén; el prototipo serializa asignaciones de buses, pagos y posiciones.

## Reglas operativas

- **Guía.** El consecutivo se calcula por destino y día en `America/La_Paz`, dentro de la transacción de envío. Las cancelaciones conservan la guía.
- **Transporte.** Las transportadoras registran y programan sus viajes terrestres en PostgreSQL. Cada vínculo requiere un margen mínimo de dos horas y cupo por piezas, peso y volumen. Carga, partida, llegada, recepción física y verificación son eventos distintos. El operador aéreo permanece en el historial.
- **Recepción.** La guía de identificación establece qué encomienda llegó. Los daños y condiciones especiales requieren revisión. El operador confirma las medidas y especifica si se permite rotar el paquete.
- **Almacén.** El piloto de Bodega N.º 19 reutiliza racks existentes codificados y conserva el banco de referencia de 24 casilleros (12 S, 8 M y 4 L). Los interiores S/M/L son 50×20×60, 50×40×60 y 50×60×60 cm, con 10/15/25 kg; la abertura útil aplica dos centímetros de holgura por eje. El algoritmo valida dimensiones de abertura, peso, fragilidad y rotación. La ampliación agrega módulos sin reasignar reservas existentes.
- **Encomienda y Carga.** Sobres/paquetes de una pieza compatibles, autorizados y con pago permitido pueden usar locker. Desde 30 kg, mudanzas o bultos incompatibles se clasifican como Carga asistida y no se asignan a casillero. Cada rack conserva su propio límite configurado; no hay un tope global ficticio de peso para Carga.
- **Horario.** Cada sede registra horario lunes-sábado, domingo y festivos, además de fechas festivas propias. Las citas de locker y de atención en rack se rechazan fuera del horario local de la sede.
- **Casillero.** Requiere una pieza, autorización y condiciones de manejo compatibles. El QR de identificación solo contiene la guía. El QR de retiro tiene token aleatorio, hash persistido, vencimiento, límite de intentos y uso único. La cita dura 24 horas desde su hora agendada; consultar estado no consume credenciales. La liberación ocurre tras confirmar retiro/cierre o devolución física al rack.
- **Ventanilla.** Verifica la identidad, exige saldo cero y confirma entrega física. Admite cobros parciales con identificador de transacción e historial. Se pueden registrar llegada, inicio de atención y localización para medir tiempos observados.
- **Cola.** Cuando se libera una posición, se reevalúa por orden de recepción. Una guía incompatible puede quedar en espera mientras se procesa la siguiente que sí cabe.
- **Alertas.** Antigüedad medida desde `available_at`, revisada cada minuto. Los avisos simulados son idempotentes por guía, tipo y canal. La vista actualiza ocupación mediante consulta cada cinco segundos. La etiqueta crítica aparece a partir de 120 horas.
- **Accesos.** Plataforma tiene una cuenta administrativa sin transportadora vinculada. Los operadores B2B consultan datos bajo aislamiento por empresa y sede asignada. Los clientes reciben una sesión de emisor separado y vinculan guías mediante prueba privada. La tabla de titularidad limita las consultas privadas a sus propias guías.
- **Operación local.** El diseño físico corresponde a la sucursal de Santa Cruz. Los envíos a otras ciudades se registran y viajan con trazabilidad; su recepción queda en cola si el destino carece de un almacén configurado.

## FlexSim y métricas

E0 usa la operación convencional observada. E1 usa 48 posiciones de rack. E2 añade 24 casilleros. Usa la misma demanda, turnos y recursos en las réplicas. La API ofrece capacidad equivalente como parámetro de comparación y permite seleccionar el diseño por escenario. Los eventos importados de FlexSim quedan separados de pagos, inventario y movimientos operativos. Los indicadores sin observaciones suficientes devuelven `null`.

El tablero usa hora de Bolivia y filtra por sede, rango, turno, ruta y bus dentro de la empresa de la sesión. Los tiempos y tasas usan los eventos observados y muestran su muestra. La disponibilidad de posiciones es una lectura actual. El escenario financiero editable se calcula en el frontend con supuestos de costo y volumen mensual.

La configuración del prototipo usa JWT y Argon2, credenciales de demostración para localhost y control simulado. Un despliegue externo debe provisionar cuentas propias, fijar un secreto de aplicación, restringir orígenes e integrar un controlador físico y proveedores autorizados.
