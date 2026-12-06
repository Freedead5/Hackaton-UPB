import { useEffect, useState } from 'react'
import type { FormEvent } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { BusFront, CalendarDays, Eye, FileText, RefreshCw, Search, Upload } from 'lucide-react'
import { ErrorNotice, Heading, Rows, Section, Status } from '../../components/OperationsUI'
import { ShipmentDirectory } from '../../components/ShipmentDirectory'
import {
  formatDate, get, invalidateOperations, patch, post, shipmentLink, shipmentPath,
  statusLabel, transportLabels, useAction, useQuery,
} from '../../services/operations'
import type { Shipment, TransportMode, TransportOperator, Trip, User } from '../../services/operations'

export function BusesPage({ user }: { user: User }) {
  const [parameters] = useSearchParams()
  const linkedGuide = parameters.get('guia') ?? ''
  const linked = useQuery<Shipment>(linkedGuide ? shipmentPath(linkedGuide) : null, 6000)
  const linkedTrip = useQuery<Trip>(linked.data?.departure_id ? `/departures/${linked.data.departure_id}` : null, 6000)
  const [mode, setMode] = useState<TransportMode>('terrestre')
  const operators = useQuery<TransportOperator[]>(`/transport-operators?mode=${mode}`)
  const [carrierId, setCarrierId] = useState('')
  const tripsPath = carrierId
    ? `/departures?mode=${mode}&carrier_company_id=${encodeURIComponent(carrierId)}`
    : null
  const trips = useQuery<Trip[]>(tripsPath, 8000)
  const cities = useQuery<{ code: string; name: string }[]>('/destinations')
  const [selected, setSelected] = useState<number>()
  const [query, setQuery] = useState('')
  const [origin, setOrigin] = useState('')
  const [destination, setDestination] = useState('')
  const [day, setDay] = useState('')
  const [guide, setGuide] = useState(linkedGuide)
  const [suggestion, setSuggestion] = useState<{ trip: Trip | null; parcel: Shipment }>()
  const [scheduleFile, setScheduleFile] = useState<File>()
  const [importReport, setImportReport] = useState('')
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
  const refresh = () => { trips.refresh(); manifest.refresh(); invalidateOperations() }

  async function recommend(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const result = await action.act(async () => {
      const parcel = await get<Shipment>(shipmentPath(guide.trim()))
      const data = await get<{ recommended: Trip | null }>(`/shipments/${parcel.id}/departure-options`)
      return { parcel, trip: data.recommended }
    })
    if (result) setSuggestion(result)
  }

  async function importSchedules() {
    if (!scheduleFile || !carrier) return
    setImportReport('')
    const result = await action.act(async () => {
      const payload = JSON.parse(await scheduleFile.text()) as Record<string, unknown>
      return post<{ batch_id: number; entries_received: number; entries_available: number }>(
        '/transport-schedules/import', { ...payload, carrier_company_id: carrier.id },
      )
    })
    if (result) {
      setImportReport(`Importación ${result.batch_id}: ${result.entries_received} registros; ${result.entries_available} elegibles ahora.`)
      setScheduleFile(undefined)
      refresh()
    }
  }

  const sourceLabel = (row: Trip) => row.source_kind === 'demo'
    ? 'DEMO · FICTICIO' : row.source_kind === 'operator_import'
      ? 'Importación oficial' : row.source_kind === 'official_api' ? 'API del operador' : 'Pendiente de validar'
  return <>
    <Heading title="Viajes disponibles" subtitle="Consulta salidas existentes y vincula una guía. No se crean buses, vuelos ni horarios manualmente." icon={<BusFront />} />
    <section className="panel stack">
      <div><h2>Buscar por modalidad y empresa</h2>
        <p className="muted">Solo aparecen salidas programadas con al menos dos horas de anticipación y capacidad confirmada. La hora se muestra en Bolivia.</p></div>
      <div className="fields two">
        <label>Modalidad<select value={mode} onChange={(event) => {
          setMode(event.target.value as TransportMode); setCarrierId(''); setSelected(undefined)
        }}><option value="terrestre">Terrestre</option><option value="aereo">Aéreo</option></select></label>
        <label>Empresa transportadora<select value={carrierId} onChange={(event) => {
          setCarrierId(event.target.value); setSelected(undefined)
        }} disabled={!operators.data?.length}>
          <option value="">Selecciona una empresa</option>
          {operators.data?.map((item) => <option key={item.id} value={item.id}>{item.name}</option>)}
        </select></label>
      </div>
      {carrier && <div className="actions">
        {carrier.website_url && <a className="button secondary" href={carrier.website_url} target="_blank" rel="noreferrer">Sitio oficial · {carrier.name}</a>}
        {carrier.schedule_docs_url && <a className="button secondary" href={carrier.schedule_docs_url} target="_blank" rel="noreferrer">Fuente / consulta de horarios</a>}
        <span className="badge">{carrier.schedule_access_status === 'api_enabled' ? 'API habilitada' : 'API / convenio pendiente'}</span>
      </div>}
      {carrier && <p className="banner info">Los horarios de demostración se identifican como ficticios. El sitio público no proporciona una API consultable desde esta aplicación; las programaciones autorizadas se importan con procedencia y fecha.</p>}
      {user.role === 'admin' && carrier && <details>
        <summary>Importar archivo JSON oficial proporcionado por la transportadora</summary>
        <div className="stack">
          <p className="muted">La importación conserva empresa, fuente, hora de actualización y referencia de autorización. Placa y capacidades ausentes quedan pendientes; la salida no será elegible hasta confirmar capacidad.</p>
          <label>Archivo de programación<input type="file" accept=".json,application/json" onChange={(event) => setScheduleFile(event.target.files?.[0])} /></label>
          <button type="button" className="secondary" disabled={!scheduleFile || action.busy} onClick={() => { void importSchedules() }}>
            <Upload size={16} /> Importar horarios autorizados
          </button>
          {importReport && <p className="banner success" role="status">{importReport}</p>}
        </div>
      </details>}
      <ErrorNotice message={operators.error || trips.error || action.error} />
    </section>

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
        <div className="split bus-subheading"><h2>Salidas elegibles</h2>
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
        </tr>)}</tbody></table>{rows.length === 0 && <p className="empty-state">No hay salidas elegibles con estos filtros. Confirma la programación oficial o consulta la transportadora.</p>}</div>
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
          ['Última importación', formatDate(trip.last_updated_at)],
        ]} />
        {trip.source_stale && <p className="banner warning">La fuente lleva más de 24 horas sin actualizarse. Confirma la salida antes de vincular.</p>}
        {(trip.source_url || trip.operator_website_url) && <a className="button secondary"
          href={trip.source_url ?? trip.operator_website_url ?? undefined} target="_blank" rel="noreferrer">
          Abrir fuente del horario
        </a>}
        <div className="print-target"><h3>Paquetes cargados · manifiesto</h3>
          {manifest.data?.length ? <ul className="manifest">{manifest.data.map((item) =>
            <li key={item.guide}><strong>{item.guide}</strong> {item.recipient_name}</li>)}</ul> :
            <p className="muted">El horario publicado no confirma carga ni llegada de paquetes.</p>}
        </div>
        <div className="actions">
          <button type="button" className="secondary" onClick={() => window.print()}><FileText size={16} /> Imprimir manifiesto</button>
          {(trip.status === 'programada' || trip.status === 'en_carga' || trip.status === 'en_transito') &&
            (trip.status === 'programada' ? [['load', 'Confirmar paquetes cargados'], ['depart', 'Registrar salida real']] :
              trip.status === 'en_carga' ? [['depart', 'Registrar salida real']] : [['arrive', 'Registrar llegada real']]).map(([operation, label]) =>
              <button key={operation} type="button" className="primary" disabled={action.busy} onClick={async () => {
                const result = await action.act(() => post(`/departures/${trip.id}/${operation}`))
                if (result) refresh()
              }}>{label}</button>)}
        </div>
      </Section>}
    </div>
    <div className="workspace-list"><ShipmentDirectory title="Encomiendas y vinculación de salidas" stage="transport"
      target={(item) => '/buses?guia=' + encodeURIComponent(item.guide)} /></div>
  </>
}
