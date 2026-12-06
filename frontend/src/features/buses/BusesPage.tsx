import { useEffect, useState } from 'react'
import type { FormEvent } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { BusFront, CalendarDays, Eye, FileText, RefreshCw, Search } from 'lucide-react'
import { ErrorNotice, Heading, Rows, Section, Status } from '../../components/OperationsUI'
import { TransportIdentity } from '../../components/TransportIdentity'
import { ShipmentDirectory } from '../../components/ShipmentDirectory'
import { TripEditor } from './TripEditor'
import {
  formatDate, get, invalidateOperations, patch, post, shipmentLink, shipmentPath,
  statusLabel, transportLabels, useAction, useQuery,
} from '../../services/operations'
import type { Shipment, TransportOperator, Trip, User } from '../../services/operations'

export function BusesPage({ user }: { user: User }) {
  const [parameters] = useSearchParams()
  const linkedGuide = parameters.get('guia') ?? ''
  const linked = useQuery<Shipment>(linkedGuide ? shipmentPath(linkedGuide) : null, 6000)
  const linkedTrip = useQuery<Trip>(linked.data?.departure_id ? `/departures/${linked.data.departure_id}` : null, 6000)
  const mode = 'terrestre'
  const operators = useQuery<TransportOperator[]>(`/transport-operators?mode=${mode}`)
  const [carrierId, setCarrierId] = useState('')
  const own = carrierId === user.company_id
  const tripsPath = own ? '/managed-departures' : carrierId
    ? `/departures?mode=${mode}&carrier_company_id=${encodeURIComponent(carrierId)}` : null
  const trips = useQuery<Trip[]>(tripsPath, 8000)
  const cities = useQuery<{ code: string; name: string }[]>('/destinations')
  const [selected, setSelected] = useState<number>()
  const [query, setQuery] = useState('')
  const [origin, setOrigin] = useState('')
  const [destination, setDestination] = useState('')
  const [day, setDay] = useState('')
  const [guide, setGuide] = useState(linkedGuide)
  const [suggestion, setSuggestion] = useState<{ trip: Trip | null; parcel: Shipment }>()
  const [editing, setEditing] = useState<number>()
  const [cancelArmed, setCancelArmed] = useState<number>()
  const action = useAction()
  const city = (code: string) => cities.data?.find((item) => item.code === code)?.name ?? code
  const carrier = operators.data?.find((item) => item.id === carrierId)

  useEffect(() => {
    if (!operators.data) return
    if (!operators.data.some((item) => item.id === carrierId)) {
      const currentCompany = operators.data.find((item) => item.id === user.company_id)
      setCarrierId((currentCompany ?? operators.data[0])?.id ?? '')
    }
  }, [operators.data, carrierId, user.company_id])

  const rows = (trips.data ?? []).filter((trip) =>
    (trip.bus_code + ' ' + trip.external_reference + ' ' + city(trip.origin) + ' ' + city(trip.destination))
      .toLowerCase().includes(query.toLowerCase())
    && (!origin || trip.origin === origin) && (!destination || trip.destination === destination)
    && (!day || new Date(Date.parse(trip.scheduled_at) - 4 * 3_600_000).toISOString().slice(0, 10) === day))
  const trip = selected ? rows.find((row) => row.id === selected) ?? rows[0] :
    linkedGuide ? linkedTrip.data : rows[0]
  const manifest = useQuery<Shipment[]>(trip ? `/departures/${trip.id}/shipments` : null)
  const managed = trip?.company_id === user.company_id
  const canEdit = user.role === 'admin' || user.role === 'envios'
  const audit = useQuery<{ id: number; action: string; occurred_at: string; operator: string }[]>(managed && trip ? `/departures/${trip.id}/history` : null)
  const refresh = () => { trips.refresh(); manifest.refresh(); audit.refresh(); linkedTrip.refresh(); invalidateOperations() }

  async function recommend(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const result = await action.act(async () => {
      const parcel = await get<Shipment>(shipmentPath(guide.trim()))
      const data = await get<{ recommended: Trip | null }>(`/shipments/${parcel.id}/departure-options`)
      return { parcel, trip: data.recommended }
    })
    if (result) setSuggestion(result)
  }

  const sourceLabel = (row: Trip) => row.source_kind === 'demo'
    ? 'DEMO · FICTICIO' : row.source_kind === 'operator_import'
      ? 'Importación histórica' : row.source_kind === 'registered' ? 'Registro interno' : 'Histórico'
  return <>
    <Heading title="Viajes terrestres" subtitle="Programa salidas, consulta el historial y vincula guías." icon={<BusFront />} />
    <section className="panel stack">
      <div><h2>Buscar por modalidad y empresa</h2>
        <p className="muted">Las salidas se muestran en hora de Bolivia. Para vincular una guía se requieren dos horas de anticipación y cupo.</p></div>
      <div className="fields two">
        <p className="badge">Modalidad terrestre</p>
        <label>Empresa transportadora<select value={carrierId} onChange={(event) => {
          setCarrierId(event.target.value); setSelected(undefined)
        }} disabled={!operators.data?.length}>
          <option value="">Selecciona una empresa</option>
          {operators.data?.map((item) => <option key={item.id} value={item.id}>{item.name}</option>)}
        </select></label>
      </div>
      <TransportIdentity mode={mode} operator={carrier} />
      <ErrorNotice message={operators.error || trips.error || action.error} />
    </section>
    {own && canEdit && <details className="panel portal-record"><summary>Registrar un bus o viaje</summary>
      <TripEditor cities={cities.data ?? []} saved={(created) => { setSelected(created.id); refresh() }} />
    </details>}

    {linked.data && <p className="banner info">
      <Link to={shipmentLink(linked.data.guide)}>{linked.data.guide}</Link>
      <Status value={linked.data.status} />
      {linked.data.departure_id ? `Salida: ${linked.data.bus_code ?? '—'}` : 'Sin salida vinculada.'}
    </p>}
    <div className="route-grid">
      <section className="stack">
        <div className="panel bus-recommend">
          <div><h2>Vincular guía a una salida existente</h2><p>{suggestion
            ? suggestion.trip ? `${suggestion.parcel.guide} · ${suggestion.trip.carrier_name} · ${suggestion.trip.external_reference ?? suggestion.trip.bus_code} · ${formatDate(suggestion.trip.scheduled_at)}`
              : 'No hay una salida compatible con la guía y el operador seleccionado.'
            : 'Consulta las salidas disponibles para la empresa asignada a la guía.'}</p></div>
          <form className="inline-form" onSubmit={(event) => { void recommend(event) }}>
            <label className="sr-only" htmlFor="trip-guide">Número de guía</label>
            <input id="trip-guide" placeholder="Número de guía" value={guide} onChange={(event) => setGuide(event.target.value)} required />
            <button className="secondary" disabled={action.busy}><Search size={16} /> Buscar salidas</button>
          </form>
          {suggestion?.trip && ['pendiente_transporte', 'asignada_bus'].includes(suggestion.parcel.status) &&
            <button type="button" className="primary" disabled={action.busy} onClick={async () => {
              const result = await action.act(() => patch(`/shipments/${suggestion.parcel.id}`, {
                departure_id: suggestion.trip?.id,
              }))
              if (result) { setSuggestion(undefined); refresh() }
            }}>Vincular salida {suggestion.trip.external_reference ?? suggestion.trip.bus_code}</button>}
        </div>
        <div className="split bus-subheading"><h2>{own ? 'Programación e historial de mi empresa' : 'Salidas compatibles para vinculación'}</h2>
          <button type="button" className="secondary" onClick={refresh} aria-label="Actualizar salidas"><RefreshCw size={16} /></button>
        </div>
        <div className="panel filter-row">
          <input aria-label="Buscar salidas" placeholder="Buscar operador, vuelo o ruta" value={query} onChange={(event) => setQuery(event.target.value)} />
          <select aria-label="Origen" value={origin} onChange={(event) => setOrigin(event.target.value)}>
            <option value="">Todos los orígenes</option>{cities.data?.map((item) => <option value={item.code} key={item.code}>{item.name}</option>)}
          </select>
          <select aria-label="Destino" value={destination} onChange={(event) => setDestination(event.target.value)}>
            <option value="">Todos los destinos</option>{cities.data?.map((item) => <option value={item.code} key={item.code}>{item.name}</option>)}
          </select>
          <input type="date" aria-label="Fecha de salida" value={day} onChange={(event) => setDay(event.target.value)} />
        </div>
        <div className="panel table-wrap"><table><thead><tr>
          {['Operador / salida', 'Origen', 'Destino', 'Fecha y hora (Bolivia)', 'Estado', 'Fuente / actualización', 'Detalle'].map((item) => <th key={item}>{item}</th>)}
        </tr></thead><tbody>{rows.map((row) => <tr key={row.id} className={trip?.id === row.id ? 'selected' : ''}>
          <td><strong>{row.carrier_name}</strong><br />{transportLabels[row.transport_mode]} · {row.external_reference ?? row.bus_code}</td>
          <td>{city(row.origin)}</td><td>{city(row.destination)}</td><td>{formatDate(row.scheduled_at)}</td>
          <td><Status value={row.status} /></td>
          <td><strong>{sourceLabel(row)}</strong><br />{row.source_stale ? 'DESACTUALIZADO · ' : ''}{formatDate(row.source_updated_at ?? row.last_updated_at)}</td>
          <td><button type="button" className="icon-button" aria-label={'Ver salida ' + row.bus_code} onClick={() => setSelected(row.id)}><Eye size={17} /></button></td>
        </tr>)}</tbody></table>{rows.length === 0 && <p className="empty-state">No hay salidas con estos filtros.</p>}</div>
      </section>
      {trip && <Section title={trip.carrier_name + ' · ' + (trip.external_reference ?? trip.bus_code)} icon={<CalendarDays />}>
        <Status value={trip.status} />
        <Rows entries={[
          ['Estado de la guía', linked.data?.status ? statusLabel(linked.data.status) : 'Consulta de salida'],
          ['Modalidad', transportLabels[trip.transport_mode]],
          ['Ruta', city(trip.origin) + ' → ' + city(trip.destination)],
          ['Salida programada (hora de Bolivia)', formatDate(trip.scheduled_at)],
          ['Llegada estimada', formatDate(trip.estimated_arrival_at)],
          ['Placa / matrícula', trip.plate_confirmed ? trip.plate : 'Pendiente de confirmación manual'],
          ['Capacidad de carga', trip.capacity_confirmed ? `${trip.max_weight_kg} kg · ${trip.max_volume_cm3} cm³` : 'Pendiente de confirmación manual'],
          ['Encomiendas del sistema', trip.parcel_count],
          ['Referencia de salida', trip.external_reference ?? '—'],
          ['Fuente', sourceLabel(trip)],
          ['Actualizado en fuente', formatDate(trip.source_updated_at)],
          ['Última actualización', formatDate(trip.last_updated_at)],
        ]} />
        {trip.source_stale && <p className="banner warning">La fuente lleva más de 24 horas sin actualizarse. Confirma la salida antes de vincular.</p>}
        <TransportIdentity mode={mode} operator={{name: trip.carrier_name, logo_path: trip.carrier_logo_path}} />
        <div className="print-target"><h3>Paquetes cargados · manifiesto</h3>
          {manifest.data?.length ? <ul className="manifest">{manifest.data.map((item) =>
            <li key={item.guide}><strong>{item.guide}</strong> {item.recipient_name}</li>)}</ul> :
            <p className="muted">El horario publicado no confirma carga ni llegada de paquetes.</p>}
        </div>
        {managed && <div className="actions">
          <button type="button" className="secondary" onClick={() => window.print()}><FileText size={16} /> Imprimir manifiesto</button>
          {user.role !== 'ventanilla' && (trip.status === 'programada' || trip.status === 'en_carga' || trip.status === 'en_transito') &&
            (trip.status === 'programada' ? [['load', 'Confirmar paquetes cargados'], ['depart', 'Registrar salida real']] :
              trip.status === 'en_carga' ? [['depart', 'Registrar salida real']] : [['arrive', 'Registrar llegada real']]).map(([operation, label]) =>
              <button key={operation} type="button" className="primary" disabled={action.busy} onClick={async () => {
                const result = await action.act(() => post(`/departures/${trip.id}/${operation}`))
                if (result) refresh()
              }}>{label}</button>)}
          {canEdit && trip.status === 'programada' && <button type="button" className="secondary" onClick={() => setEditing(editing === trip.id ? undefined : trip.id)}>Editar viaje</button>}
          {canEdit && ['programada','en_carga'].includes(trip.status) && <button type="button" className="secondary" disabled={action.busy} onClick={async () => {
            if (cancelArmed !== trip.id) { setCancelArmed(trip.id); return }
            if (await action.act(() => post(`/departures/${trip.id}/cancel`))) { setCancelArmed(undefined); refresh() }
          }}>{cancelArmed === trip.id ? 'Confirmar cancelación' : 'Cancelar viaje'}</button>}
        </div>}
        {managed && editing === trip.id && <TripEditor key={trip.id} trip={trip} cities={cities.data ?? []} saved={() => { setEditing(undefined); refresh() }} />}
        {managed && <details><summary>Historial de cambios</summary><ErrorNotice message={audit.error} />
          <ul>{audit.data?.map((item) => <li key={item.id}>{statusLabel(item.action)} · {formatDate(item.occurred_at)} · {item.operator}</li>)}</ul></details>}
      </Section>}
    </div>
    <div className="workspace-list"><ShipmentDirectory title="Encomiendas y vinculación de salidas" stage="transport"
      target={(item) => '/buses?guia=' + encodeURIComponent(item.guide)} /></div>
  </>
}
