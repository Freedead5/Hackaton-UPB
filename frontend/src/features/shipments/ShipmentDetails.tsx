import { useState } from 'react'
import type { FormEvent } from 'react'
import { Link, useParams } from 'react-router-dom'
import { BusFront, PackageCheck } from 'lucide-react'
import { ErrorNotice, Heading, History, QRImage, Rows, Section, Status } from '../../components/OperationsUI'
import { dimensions, formatDate, invalidateOperations, patch, post, shipmentPath, useAction, useQuery } from '../../services/operations'
import type { Event, Shipment, Trip, User } from '../../services/operations'

export function ShipmentDetails({ user }: { user: User }) {
  const { guide = '' } = useParams()
  const result = useQuery<Shipment>(shipmentPath(guide), 8000)
  const item = result.data
  const events = useQuery<Event[]>(item ? `/shipments/${item.id}/history` : null, 8000)
  const canEdit = user.role === 'admin' || user.role === 'envios'
  const beforeLoading = item && ['pendiente_transporte', 'asignada_bus'].includes(item.status)
  return <div className="stack">
    <Heading title={guide} icon={<PackageCheck />} subtitle="Gestiona la encomienda y sigue sus movimientos." />
    <ErrorNotice message={result.error} />
    {item && <>
      <div className="actions">
        <Link className="button secondary" to="/">Envíos registrados</Link>
        <Link className="button secondary" to={'/buses?guia=' + encodeURIComponent(guide)}>Ver transporte</Link>
        <Link className="button secondary" to={'/recepcion?guia=' + encodeURIComponent(guide)}>Abrir en Recepción</Link>
        {item.slot_code && item.status !== 'entregada' && <Link className="button secondary" to={'/almacen?posicion=' + encodeURIComponent(item.slot_code)}>Ver posición</Link>}
        {['disponible', 'retiro_en_proceso'].includes(item.status) && <Link className="button secondary" to={'/retiro?guia=' + encodeURIComponent(guide)}>Abrir en Retiro</Link>}
      </div>
      <div className="fields two">
        <Section title="Datos de la encomienda">
          <div className="receipt-info"><QRImage id={item.id} /><Rows entries={[
            ['Estado', <Status value={item.status} />], ['Remitente', item.sender_name],
            ['Destinatario', item.recipient_name], ['Ruta', item.origin && item.destination ? item.origin + ' → ' + item.destination : '—'],
            ['Tipo de servicio', item.service_type === 'carga' ? 'Carga · retiro asistido' : 'Encomienda'],
            ['Transportadora', item.carrier_name ?? '—'], ['Guía externa', item.carrier_reference ?? '—'],
            ['Salida / vuelo', item.bus_code ?? 'Sin asignar'], ['Llegada', formatDate(item.arrived_at)],
            ['Posición', item.slot_code], ['Dimensiones', dimensions(item)], ['Peso', item.weight + ' kg'],
          ]} /></div>
        </Section>
        {canEdit && beforeLoading && <PackageEditor key={item.id} item={item} />}
        <CustomerProof key={item.guide} guide={item.guide} />
      </div>
      <Section title="Historial de movimientos"><ErrorNotice message={events.error} /><History events={events.data ?? []} /></Section>
    </>}
  </div>
}

function CustomerProof({ guide }: { guide: string }) {
  const action = useAction()
  const [code, setCode] = useState('')
  return <Section title="Vinculación con el cliente">
    <p>Verifica la identidad del destinatario antes de entregarle este código privado.</p>
    <button type="button" className="secondary" disabled={action.busy} onClick={async () => {
      const proof = await action.act(() => post<{ code: string }>(`/shipments/${encodeURIComponent(guide)}/customer-proof`))
      if (proof) setCode(proof.code)
    }}>{code ? 'Mostrar código de nuevo' : 'Mostrar código de titularidad'}</button>
    {code && <p><code>{code}</code></p>}
    <ErrorNotice message={action.error} />
  </Section>
}

function PackageEditor({ item }: { item: Shipment }) {
  const action = useAction()
  const departures = useQuery<{ recommended: Trip | null; alternatives: Trip[] }>(`/shipments/${item.id}/departure-options`, 10_000)
  const [confirmation, setConfirmation] = useState('')
  const [editing, setEditing] = useState(false)
  const options = [departures.data?.recommended, ...(departures.data?.alternatives ?? [])].filter((trip): trip is Trip => Boolean(trip))
  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const data = new FormData(event.currentTarget)
    const departure = data.get('departure_id')
    const changes = editing ? {
      description: String(data.get('description')),
      width: Number(data.get('width')), height: Number(data.get('height')), depth: Number(data.get('depth')),
      weight: Number(data.get('weight')), pieces: Number(data.get('pieces')),
      fragile: data.has('fragile'), can_rotate: data.has('can_rotate'),
      authorized: data.has('authorized'), special_conditions: data.has('special_conditions'),
      service_type: data.get('service_type'), is_moving: data.has('is_moving'),
      observations: String(data.get('observations')),
    } : {}
    if (!editing && !departure) return
    const updated = await action.act(() => patch<Shipment>(`/shipments/${item.id}`, {
      ...changes, ...(departure === 'auto' ? { reassign_bus: true } : departure ? { departure_id: Number(departure) } : {}),
    }))
    if (!updated) return
    setEditing(false)
    setConfirmation('Cambios guardados.')
    invalidateOperations()
  }
  return <Section title="Edición y asignación" icon={<BusFront />}>
    <form className="stack" onSubmit={submit}>
      <label>Salida / vuelo<select key={item.departure_id} name="departure_id" defaultValue="">
        <option value="">{item.bus_code ? 'Conservar bus ' + item.bus_code : 'Sin asignar'}</option>
        {options.length > 0 && <option value="auto">Asignar automáticamente</option>}
        {options.map((trip) => <option key={trip.id} value={trip.id}>{trip.carrier_name} · {trip.external_reference ?? trip.bus_code} · {formatDate(trip.scheduled_at)}</option>)}
      </select></label>
      {editing ? <>
        <label>Descripción<input name="description" required maxLength={500} defaultValue={item.description ?? ''} /></label>
        <label>Tipo de servicio<select name="service_type" defaultValue={item.service_type}>
          <option value="encomienda">Encomienda</option><option value="carga">Carga / mudanza / bulto grande</option>
        </select></label>
        <label><input type="checkbox" name="is_moving" defaultChecked={item.is_moving} /> Mudanza</label>
        <div className="fields three">{([['width', 'Ancho (cm)'], ['height', 'Alto (cm)'], ['depth', 'Fondo (cm)'],
          ['weight', 'Peso (kg)'], ['pieces', 'Piezas']] as const).map(([key, label]) => <label key={key}>{label}
          <input name={key} type="number" min={key === 'pieces' ? 1 : 0.01} step={key === 'pieces' ? 1 : 'any'} defaultValue={item[key]} required />
        </label>)}</div>
        <div className="checks">{([['fragile', 'Frágil'], ['can_rotate', 'Permitir rotación'], ['authorized', 'Autorizar autoservicio'],
          ['special_conditions', 'Condiciones especiales']] as const).map(([key, label]) => <label key={key}>
          <input type="checkbox" name={key} defaultChecked={item[key]} />{label}
        </label>)}</div>
        <label>Observaciones<input name="observations" maxLength={500} defaultValue={item.observations ?? ''} /></label>
      </> : <button className="secondary" type="button" onClick={() => { setEditing(true); setConfirmation('') }}>Editar datos del paquete</button>}
      <ErrorNotice message={action.error || departures.error} />
      {confirmation && <p className="banner success" role="status">{confirmation}</p>}
      <button className="primary" disabled={action.busy}>{editing ? 'Guardar cambios' : 'Guardar asignación'}</button>
    </form>
  </Section>
}
