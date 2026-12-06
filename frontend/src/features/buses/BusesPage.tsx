import { useState } from 'react'
import type { FormEvent } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { BusFront, CalendarDays, Eye, FileText, Plus, RefreshCw, Search } from 'lucide-react'
import { ErrorNotice, Heading, Rows, Section, Status } from '../../components/OperationsUI'
import { ShipmentDirectory } from '../../components/ShipmentDirectory'
import { formatDate, get, invalidateOperations, patch, post, shipmentLink, shipmentPath, useAction, useQuery } from '../../services/operations'
import type { Bus, City, Shipment, Trip } from '../../services/operations'

export function BusesPage() {
  const [parameters] = useSearchParams()
  const linkedGuide = parameters.get('guia') ?? ''
  const linked = useQuery<Shipment>(linkedGuide ? shipmentPath(linkedGuide) : null, 6000)
  const linkedTrip = useQuery<Trip>(linked.data?.departure_id ? `/departures/${linked.data.departure_id}` : null, 6000)
  const trips = useQuery<Trip[]>('/departures', 8000)
  const buses = useQuery<Bus[]>('/buses')
  const cities = useQuery<City[]>('/destinations')
  const [selected, setSelected] = useState<number>()
  const [query, setQuery] = useState('')
  const [destination, setDestination] = useState('')
  const [status, setStatus] = useState('')
  const [day, setDay] = useState('')
  const [drawer, setDrawer] = useState<'departure' | 'bus'>()
  const [guide, setGuide] = useState(linkedGuide)
  const [suggestion, setSuggestion] = useState<{ trip: Trip | null; parcel: Shipment }>()
  const action = useAction()
  const city = (code: string) => cities.data?.find((item) => item.code === code)?.name ?? code
  const rows = (trips.data ?? []).filter((trip) =>
    (trip.bus_code + ' ' + trip.plate + ' ' + city(trip.destination)).toLowerCase().includes(query.toLowerCase())
    && (!destination || trip.destination === destination) && (!status || trip.status === status)
    && (!day || new Date(Date.parse(trip.scheduled_at) - 4 * 3_600_000).toISOString().slice(0, 10) === day))
  const trip = selected ? rows.find((row) => row.id === selected) ?? rows[0] :
    linkedGuide ? linkedTrip.data : rows[0]
  const manifest = useQuery<Shipment[]>(trip ? `/departures/${trip.id}/shipments` : null)
  const refresh = () => { trips.refresh(); buses.refresh(); manifest.refresh(); invalidateOperations() }

  async function addBus(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const data = new FormData(event.currentTarget)
    const result = await action.act(() => post<Bus>('/buses', {
      code: String(data.get('code')).toUpperCase(), plate: String(data.get('plate')).toUpperCase(),
      max_weight_kg: Number(data.get('weight')), max_volume_cm3: Number(data.get('volume')) * 1_000_000,
    }))
    if (result) { refresh(); setDrawer('departure') }
  }
  async function addTrip(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const data = new FormData(event.currentTarget)
    const result = await action.act(() => post<Trip>('/departures', {
      bus_id: Number(data.get('bus')), origin: data.get('origin'), destination: data.get('destination'),
      scheduled_at: String(data.get('scheduled')) + ':00-04:00', estimated_arrival_at: String(data.get('arrival')) + ':00-04:00',
      parcel_limit: Number(data.get('spaces')),
    }))
    if (result) { refresh(); setSelected(result.id); setDrawer(undefined) }
  }
  async function recommend(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const result = await action.act(async () => {
      const parcel = await get<Shipment>(shipmentPath(guide.trim()))
      const data = await get<{ recommended: Trip | null }>(`/shipments/${parcel.id}/departure-options`)
      return { parcel, trip: data.recommended }
    })
    setSuggestion(result)
  }

  return <>
    <Heading title="Gestión de buses y salidas" icon={<BusFront />} />
    <ErrorNotice message={linked.error || linkedTrip.error} />
    {linked.data && <p className="banner info">
      <Link to={shipmentLink(linked.data.guide)}>{linked.data.guide}</Link>
      <Status value={linked.data.status} />
      {linked.data.bus_code ? 'Bus asignado: ' + linked.data.bus_code : 'Sin bus asignado. Solicita una recomendación.'}
    </p>}
    <div className="route-grid">
      <section className="stack">
        <div className="panel bus-recommend">
          <div><h2>Bus recomendado</h2><p>{suggestion ? suggestion.trip ? `Guía ${suggestion.parcel.guide} · Bus ${suggestion.trip.bus_code} · ${formatDate(suggestion.trip.scheduled_at)}` :
            'No hay salidas compatibles para la guía.' : 'Consulta la próxima salida compatible con la guía.'}</p></div>
          <form className="inline-form" onSubmit={recommend}><label className="sr-only" htmlFor="bus-guide">Número de guía</label>
            <input id="bus-guide" placeholder="Número de guía" value={guide} onChange={(event) => setGuide(event.target.value)} required />
            <button className="secondary" disabled={action.busy}><Search size={16} /> Recomendar</button>
          </form>
          {suggestion?.trip && ['pendiente_transporte', 'asignada_bus'].includes(suggestion.parcel.status) && <button type="button" className="primary" disabled={action.busy} onClick={async () => {
            const result = await action.act(() => patch(`/shipments/${suggestion.parcel.id}`, { departure_id: suggestion.trip?.id }))
            if (result) { setSuggestion(undefined); refresh() }
          }}>Asignar al bus {suggestion.trip.bus_code}</button>}
        </div>
        <div className="split bus-subheading"><h2>Buses programados</h2><button className="primary" type="button" onClick={() => setDrawer(drawer === 'departure' ? undefined : 'departure')}><Plus size={18} /> Registrar bus o salida</button></div>
        {drawer && <Section title={drawer === 'bus' ? 'Registrar bus' : 'Programar salida'} icon={<CalendarDays />}>
          {drawer === 'bus' ? <form className="fields two" onSubmit={addBus}>
            <label>Número de bus<input name="code" required maxLength={20} /></label><label>Placa<input name="plate" required maxLength={20} /></label>
            <label>Carga máxima (kg)<input name="weight" required min="1" max="5000" type="number" /></label>
            <label>Volumen máximo (m³)<input name="volume" required step=".01" min=".01" type="number" /></label>
            <button className="primary" disabled={action.busy}>Registrar bus</button>
          </form> : <form className="fields three" onSubmit={addTrip}>
            <label>Bus<select name="bus" required><option value="">Selecciona un bus</option>{buses.data?.filter((bus) => bus.enabled).map((bus) => <option value={bus.id} key={bus.id}>{bus.code} · {bus.plate}</option>)}</select></label>
            <label>Origen<select name="origin" defaultValue="SCZ">{cities.data?.map((item) => <option key={item.code} value={item.code}>{item.name}</option>)}</select></label>
            <label>Destino<select name="destination" defaultValue="LPZ">{cities.data?.map((item) => <option key={item.code} value={item.code}>{item.name}</option>)}</select></label>
            <label>Salida (hora de Bolivia)<input name="scheduled" required type="datetime-local" /></label>
            <label>Llegada estimada<input name="arrival" required type="datetime-local" /></label>
            <label>Cupo de encomiendas<input name="spaces" required type="number" min="1" max="1000" defaultValue={40} /></label>
            <button className="primary" disabled={action.busy}>Programar salida</button>
            <button type="button" className="secondary" onClick={() => setDrawer('bus')}>Dar de alta un bus</button>
          </form>}
        </Section>}
        <div className="panel filter-row">
          <input aria-label="Buscar buses" placeholder="Buscar por bus, placa o destino" value={query} onChange={(event) => setQuery(event.target.value)} />
          <select aria-label="Destino" value={destination} onChange={(event) => setDestination(event.target.value)}><option value="">Todos los destinos</option>{cities.data?.map((item) => <option value={item.code} key={item.code}>{item.name}</option>)}</select>
          <select aria-label="Estado" value={status} onChange={(event) => setStatus(event.target.value)}><option value="">Todos los estados</option>{['programada', 'en_carga', 'en_transito', 'llegada', 'cancelada'].map((item) => <option value={item} key={item}>{item.replaceAll('_', ' ')}</option>)}</select>
          <input type="date" aria-label="Fecha de salida" value={day} onChange={(event) => setDay(event.target.value)} />
          <button type="button" className="secondary" onClick={refresh} aria-label="Actualizar salidas"><RefreshCw size={16} /></button>
        </div>
        <ErrorNotice message={action.error || trips.error} />
        <div className="panel table-wrap"><table><thead><tr>{['N.º bus', 'Placa', 'Origen', 'Destino', 'Salida', 'Asignadas', 'Capacidad libre', 'Estado', 'Detalle'].map((item) => <th key={item}>{item}</th>)}</tr></thead>
          <tbody>{rows.map((row) => <tr key={row.id} className={trip?.id === row.id ? 'selected' : ''}>
            <td><strong>{row.bus_code}</strong></td><td>{row.plate}</td><td>{city(row.origin)}</td><td>{city(row.destination)}</td>
            <td>{formatDate(row.scheduled_at)}</td><td>{row.parcel_count}</td><td>{row.spaces}</td><td><Status value={row.status} /></td>
            <td><button type="button" className="icon-button" aria-label={'Ver bus ' + row.bus_code} onClick={() => setSelected(row.id)}><Eye size={17} /></button></td>
          </tr>)}</tbody></table>{rows.length === 0 && <p className="empty-state">Sin salidas para estos filtros.</p>}</div>
      </section>
      {trip && <Section title={'Bus ' + trip.bus_code} icon={<BusFront />}>
        <Status value={trip.status} /><Rows entries={[
          ['Placa', trip.plate], ['Ruta', city(trip.origin) + ' → ' + city(trip.destination)], ['Salida', formatDate(trip.scheduled_at)],
          ['Capacidad total', trip.parcel_limit], ['Encomiendas asignadas', trip.parcel_count], ['Capacidad disponible', trip.spaces],
          ['Peso acumulado', trip.weight_used + ' kg'], ['Volumen acumulado', (trip.volume_used / 1_000_000).toFixed(2) + ' m³'],
        ]} />
        <label>Estado de carga<progress value={trip.parcel_count} max={trip.parcel_limit} /></label>
        <div className="print-target"><h3>Manifiesto · {trip.bus_code}</h3>
          {manifest.data?.length ? <ul className="manifest">{manifest.data.map((item) => <li key={item.guide}><strong>{item.guide}</strong> {item.recipient_name}</li>)}</ul> : <p className="muted">Sin encomiendas asignadas.</p>}
        </div>
        <div className="actions">
          <button type="button" className="secondary" onClick={() => window.print()}><FileText size={16} /> Imprimir manifiesto</button>
          {(trip.status === 'programada' || trip.status === 'en_carga' || trip.status === 'en_transito') &&
            (trip.status === 'programada' ? [['load', 'Registrar carga'], ['depart', 'Registrar salida']] :
              trip.status === 'en_carga' ? [['depart', 'Registrar salida']] : [['arrive', 'Registrar llegada']]).map(([operation, label]) =>
              <button key={operation} type="button" className="primary" disabled={action.busy} onClick={async () => {
                const result = await action.act(() => post(`/departures/${trip.id}/${operation}`))
                if (result) refresh()
              }}>{label}</button>)}
        </div>
      </Section>}
    </div>
    <div className="workspace-list"><ShipmentDirectory title="Encomiendas y asignación de buses" stage="transport"
      target={(item) => '/buses?guia=' + encodeURIComponent(item.guide)} /></div>
  </>
}
