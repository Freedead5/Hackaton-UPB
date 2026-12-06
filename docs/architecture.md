# Arquitectura de SmartLocker Bimodal

```mermaid
flowchart LR
    UI["React · Envíos, Recepción, Almacén, Retiro, Buses y Alertas"] --> API["FastAPI · REST, JWT y Pydantic"]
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
- **Transporte.** Se recomienda la salida futura compatible más próxima con al menos 15 minutos de carga, cupo y capacidad de peso y volumen. Al guardar, se verifica nuevamente la capacidad. Las salidas registran carga, partida y llegada.
- **Recepción.** La guía de identificación establece qué encomienda llegó. Los daños y condiciones especiales requieren revisión. El operador confirma las medidas y especifica si se permite rotar el paquete.
- **Almacén.** Hay 48 posiciones en cuatro racks y 24 casilleros. El algoritmo compara dimensiones útiles, abertura, peso y fragilidad, luego elige clase y volumen útil menores, nivel y distancia. El prototipo aplica 2 cm de holgura a las posiciones de rack. El peso máximo inicial de los casilleros es 8, 18 y 30 kg, según tamaño. Ambos parámetros se pueden ajustar en posiciones libres.
- **Casillero.** Requiere una sola pieza, autorización, prepago confirmado y condiciones de manejo compatibles. El QR de identificación solo contiene la guía. El QR de retiro tiene token aleatorio, hash persistido, vencimiento, límite de intentos y uso único. Está vinculado a una posición específica. La liberación ocurre tras confirmar retiro y cierre.
- **Ventanilla.** Verifica la identidad, exige saldo cero y confirma entrega física. Admite cobros parciales con identificador de transacción e historial. Se pueden registrar llegada, inicio de atención y localización para medir tiempos observados.
- **Cola.** Cuando se libera una posición, se reevalúa por orden de recepción. Una guía incompatible puede quedar en espera mientras se procesa la siguiente que sí cabe.
- **Alertas.** Antigüedad medida desde `available_at`, revisada cada minuto. Los avisos simulados son idempotentes por guía, tipo y canal. La vista actualiza ocupación mediante consulta cada cinco segundos. La etiqueta crítica aparece a partir de 120 horas.
- **Operación local.** El diseño físico corresponde a la sucursal de Santa Cruz. Los envíos a otras ciudades se registran y viajan con trazabilidad; su recepción queda en cola si el destino carece de un almacén configurado.

## FlexSim y métricas

E0 usa la operación convencional observada. E1 usa 48 posiciones de rack. E2 añade 24 casilleros. Usa la misma demanda, turnos y recursos en las réplicas. La API ofrece capacidad equivalente como parámetro de comparación y permite seleccionar el diseño por escenario. Los eventos importados de FlexSim quedan separados de pagos, inventario y movimientos operativos. Los indicadores sin observaciones suficientes devuelven `null`.

La configuración del prototipo usa JWT y Argon2, credenciales de demostración para localhost y control simulado. Un despliegue externo debe provisionar cuentas propias, fijar un secreto de aplicación, restringir orígenes e integrar un controlador físico y proveedores autorizados.
