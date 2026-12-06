import { useEffect, useState } from 'react'
import type { FormEvent } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { Box, Grid2X2, Layers, LockKeyhole, PackageOpen, RefreshCw, Send, Warehouse, X } from 'lucide-react'
import { Credential, ErrorNotice, Heading, History, Rows, SlotGrid, Status } from '../../components/OperationsUI'
import { ShipmentDirectory } from '../../components/ShipmentDirectory'
import { CustomerPickupCode, RackVisitInbox } from '../pickup/RackVisits'
import { del, dimensions, formatDate, money, paymentMode, patch, post, shipmentLink, sizeLabel, statusLabel, useAction, useQuery } from '../../services/operations'
import type { Layout, Position, QR, Selection, Shipment, ShipmentResult, User } from '../../services/operations'

type Summary = { total: number; disponible: number; ocupada: number; reservada: number; pendiente_liberacion: number; inhabilitada: number }
type View = 'general' | 'rack' | 'casillero'
const states = ['disponible', 'reservada', 'ocupada', 'pendiente_liberacion', 'inhabilitada'] as const

export function WarehousePage({ initial = 'general', user }: { initial?: View; user: User }) {
  const [parameters] = useSearchParams()
  const [view, setView] = useState<View>(initial)
  const [active, select] = useState<string | null>(parameters.get('posicion'))
  const [size, setSize] = useState('')
  const [state, setState] = useState('')
  const [mode, setMode] = useState('')
  const [minAge, setAge] = useState('')
  const result = useQuery<Layout>('/warehouse/layout', 5000)
  const summary = useQuery<Summary>('/warehouse/summary', 5000)
  const detail = useQuery<Selection>(active && '/warehouse/positions/' + active, 5000)
  const queue = useQuery<Shipment[]>('/warehouse/queue', 5000)
  const company = useQuery<{ name: string; website_url: string | null }>('/company/current')
  const sites = useQuery<Site[]>('/sites')
  const commercial = useQuery<CommercialSummary>('/commercial/summary', 10000)
  const counts = summary.data
  const assigned = (counts?.ocupada ?? 0) + (counts?.reservada ?? 0) + (counts?.pendiente_liberacion ?? 0)
  const ratio = counts?.total ? (assigned / counts.total) * 100 : 0
  const lockerCountSummary = result.data
    ? ['pequeno', 'mediano', 'grande'].map((size, index) =>
      `${result.data?.lockers.filter((slot) => slot.size === size).length ?? 0} ${['S', 'M', 'L'][index]}`,
    ).join(' · ')
    : 'Cargando puertas'
  const filters = (slot: Position) => (size && slot.size !== size) || (state && slot.state !== state)
    || (mode && slot.mode !== mode) || (minAge && (!slot.stored_at || Date.now() - Date.parse(slot.stored_at) < Number(minAge) * 3_600_000))
  const highlight = (slot: Position) => select(slot.code)
  const refresh = () => { result.refresh(); summary.refresh(); detail.refresh(); queue.refresh() }

  return <>
    <Heading title="Almacén" subtitle="Trazabilidad de racks existentes y ocupación de casilleros inteligentes." icon={<Warehouse />} />
    <B2BOverview user={user} company={company.data} sites={sites.data ?? []} commercial={commercial.data}
      refresh={() => { sites.refresh(); commercial.refresh() }} />
    {user.role === 'admin' && <RegisterRack sites={(sites.data ?? []).filter((site) => site.active && site.company_id === user.company_id)} refresh={refresh} />}
    <div className="workspace-list"><RackVisitInbox /></div>
    <div className="warehouse-toolbar">
      <div className="tabs">{([['general', 'Vista general', Grid2X2], ['rack', 'Racks', Layers], ['casillero', 'Casilleros', LockKeyhole]] as const).map(([key, label, Icon]) =>
        <button type="button" key={key} className={view === key ? 'primary' : 'secondary'} onClick={() => setView(key)}><Icon size={17} />{label}</button>)}</div>
      <div className="occupancy panel"><span>Ocupación general</span><progress value={assigned} max={counts?.total || 72} /><strong>{assigned} / {counts?.total ?? '—'} ({ratio.toFixed(1)} %)</strong></div>
      <div className="summary-cells">{states.map((entry) => <div className="panel" key={entry}><Status value={entry} label={entry === 'disponible' ? 'Disponible' : undefined} /><strong>{counts?.[entry] ?? '—'}</strong></div>)}</div>
    </div>
    <div className="warehouse-layout">
      <div className="warehouse-main">
        <div className="warehouse-filters panel">
          <label>Tamaño<select value={size} onChange={(event) => setSize(event.target.value)}><option value="">Todos</option>{['pequeno', 'mediano', 'grande'].map((item) => <option key={item} value={item}>{sizeLabel(item)}</option>)}</select></label>
          <label>Estado<select value={state} onChange={(event) => setState(event.target.value)}><option value="">Todos</option>{states.map((item) => <option key={item} value={item}>{statusLabel(item)}</option>)}</select></label>
          <label>Pago<select value={mode} onChange={(event) => setMode(event.target.value)}><option value="">Todos</option><option value="prepago">Prepago</option><option value="por_pagar">Por pagar</option></select></label>
          <label>Antigüedad<select value={minAge} onChange={(event) => setAge(event.target.value)}><option value="">Todas</option><option value="24">24 horas o más</option><option value="72">72 horas o más</option></select></label>
          <button type="button" className="secondary" onClick={refresh} aria-label="Actualizar almacén"><RefreshCw size={16} /></button>
        </div>
        <ErrorNotice message={result.error || summary.error} />
        <div className="warehouse-scene">
          {view !== 'casillero' && <div className="rack-wall">{result.data?.racks.map((rack) => <article className="steel-rack" key={rack.code}>
            <header><strong>{rack.label.toUpperCase()} ({rack.code})</strong><span>{rack.exterior_width} × {rack.exterior_height} × {rack.exterior_depth} cm</span></header>
            {[...new Set(rack.positions.map((position) => position.level))].sort((a, b) => (b ?? 0) - (a ?? 0)).map((level) =>
              <SlotGrid key={level} positions={rack.positions.filter((position) => position.level === level)} active={active} onSelect={highlight} dim={(item) => Boolean(filters(item))} />)}
          </article>)}</div>}
          {view !== 'rack' && <article className="lockers-bank">
            <header><LockKeyhole size={18} /><strong>Casilleros inteligentes</strong><span>{lockerCountSummary} · dimensiones interiores 50 × 20/40/60 × 60 cm</span></header>
            {[...new Set(result.data?.lockers.map((position) => position.layout_row))].sort((a, b) => a - b).map((row) =>
              <SlotGrid key={row} positions={result.data?.lockers.filter((item) => item.layout_row === row) ?? []} active={active} onSelect={highlight} dim={(item) => Boolean(filters(item))} />)}
          </article>}
        </div>
        <div className="legend">{states.map((entry) => <Status key={entry} value={entry} label={entry === 'disponible' ? 'Disponible' : undefined} />)}</div>
        {queue.data?.length ? <div className="panel queue-panel"><strong>Cola de almacenamiento · {queue.data.length}</strong>
          <ul>{queue.data.map((item) => <li key={item.guide}><Link to={'/recepcion?guia=' + encodeURIComponent(item.guide)}>
            {item.guide}</Link> · {dimensions(item)}</li>)}</ul></div> : null}
      </div>
      <aside className="warehouse-inspector panel">
        {active ? <><div className="panel-title split"><span><Box size={20} /> Posición {active}</span><button className="icon-button" type="button" aria-label="Cerrar detalle" onClick={() => select(null)}><X size={19} /></button></div>
          <ErrorNotice message={detail.error} />
          {detail.data && <PositionDetail key={active} detail={detail.data} refresh={refresh} />}
        </> : <div className="empty-state"><PackageOpen size={31} /><p>Selecciona una posición para ver sus datos y movimientos.</p></div>}
      </aside>
    </div>
    <div className="workspace-list"><ShipmentDirectory title="Encomiendas del almacén" stage="warehouse"
      target={(item) => item.slot_code && item.status !== 'entregada'
        ? '/almacen?posicion=' + encodeURIComponent(item.slot_code) : shipmentLink(item.guide)} /></div>
  </>
}

type Site = {
  code: string; label: string; company_id: string; site_type: string; opening_time: string; closing_time: string
  sunday_opening_time: string; sunday_closing_time: string
  holiday_opening_time: string; holiday_closing_time: string
  pickup_window_hours: number; active: boolean; website_url: string | null
}
type Holiday = { site_code: string; holiday: string; label: string }

function RegisterRack({ sites, refresh }: { sites: Site[]; refresh: () => void }) {
  const action = useAction()
  const [saved, setSaved] = useState('')
  return <details className="panel portal-record"><summary>Codificar un rack existente</summary>
    <form className="stack" onSubmit={async (event) => {
      event.preventDefault()
      const form = event.currentTarget
      const data = Object.fromEntries(new FormData(form))
      const result = await action.act(() => post<{ code: string; positions: number }>('/racks', {
        ...data, code: String(data.code).toUpperCase(), accepts_fragile: data.accepts_fragile === 'on',
      }))
      if (result) { form.reset(); refresh(); setSaved(`${result.code} guardado con ${result.positions} posiciones.`) }
    }}>
      <div className="fields two">
        <label>Sede<select name="site_code" required><option value="">Seleccionar sede</option>{sites.map((site) => <option key={site.code} value={site.code}>{site.label}</option>)}</select></label>
        <label>Código único del rack<input name="code" maxLength={12} required /></label>
        <label>Nombre<input name="label" required /></label>
        <label>Niveles<input name="levels" type="number" min="1" max="9" defaultValue="3" required /></label>
        <label>Posiciones por nivel<input name="positions_per_level" type="number" min="1" max="20" defaultValue="4" required /></label>
        {(['width', 'height', 'depth', 'weight'] as const).map((key, i) => <label key={key}>
          {['Ancho útil (cm)', 'Alto útil (cm)', 'Fondo útil (cm)', 'Peso máximo (kg)'][i]} por posición
          <input name={key} type="number" min="1" max={key === 'weight' ? undefined : 300} required /></label>)}
      </div>
      <label className="check-line"><input name="accepts_fragile" type="checkbox" /> Admite piezas frágiles</label>
      <button className="primary" disabled={action.busy}>Guardar rack y posiciones</button>
    </form>
    {saved && <p className="banner success" role="status">{saved}</p>}
    <ErrorNotice message={action.error} />
  </details>
}
type CommercialSummary = {
  eligible_requests: number; confirmed_reservations: number; no_capacity_requests: number
  expired_reservations: number; completed_pickups_today: number; completed_pickups: number
  mean_stay_hours: number; monthly_fee: number; contracted_capacity: number
  locker_capacity: number; occupied_lockers: number; occupancy_rate: number
  door_control: string
}

function B2BOverview({ user, company, sites, commercial, refresh }: {
  user: User; company?: { name: string; website_url: string | null }; sites: Site[]
  commercial?: CommercialSummary; refresh: () => void
}) {
  const [siteCode, setSiteCode] = useState(user.site_code)
  const site = sites.find((item) => item.code === siteCode)
  const ownsSite = site?.company_id === user.company_id
  const [hours, setHours] = useState({
    opening: '07:00', closing: '20:00', sundayOpening: '07:00', sundayClosing: '16:00',
    holidayOpening: '07:00', holidayClosing: '16:00', pickup: 24,
  })
  const [holidayDraft, setHolidayDraft] = useState({ holiday: '', label: '' })
  const [bank, setBank] = useState({ module: 'NEW-BANK', label: 'Nueva ampliación', small: 0, medium: 0, large: 0 })
  const [contract, setContract] = useState({ capacity: 24, monthly: '850', setup: '28500', pickup: '0' })
  const action = useAction()
  const [window] = useState(() => {
    const start = new Date(Date.now() + 5 * 60_000)
    return { start: start.toISOString(), end: new Date(start.getTime() + 24 * 60 * 60_000).toISOString() }
  })
  const availability = useQuery<{
    available_by_size: Record<string, number>; opening_time: string; closing_time: string
    sunday_opening_time: string; sunday_closing_time: string
    holiday_opening_time: string; holiday_closing_time: string
    pickup_window_hours: number; no_capacity_reason: string | null
  }>(site ? `/sites/${encodeURIComponent(site.code)}/availability?start_at=${encodeURIComponent(window.start)}&end_at=${encodeURIComponent(window.end)}` : null, 15000)
  const holidays = useQuery<Holiday[]>(site ? `/sites/${encodeURIComponent(site.code)}/holidays` : null)

  useEffect(() => {
    if (site) setHours({
      opening: site.opening_time.slice(0, 5), closing: site.closing_time.slice(0, 5),
      sundayOpening: site.sunday_opening_time.slice(0, 5),
      sundayClosing: site.sunday_closing_time.slice(0, 5),
      holidayOpening: site.holiday_opening_time.slice(0, 5),
      holidayClosing: site.holiday_closing_time.slice(0, 5),
      pickup: site.pickup_window_hours,
    })
  }, [site])

  async function saveHours(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (!site) return
    const result = await action.act(() => patch<Site>(`/sites/${encodeURIComponent(site.code)}`, {
      opening_time: hours.opening, closing_time: hours.closing,
      sunday_opening_time: hours.sundayOpening, sunday_closing_time: hours.sundayClosing,
      holiday_opening_time: hours.holidayOpening, holiday_closing_time: hours.holidayClosing,
      pickup_window_hours: hours.pickup,
    }))
    if (result) { refresh(); availability.refresh() }
  }

  async function addHoliday(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (!site) return
    const result = await action.act(() => post<Holiday>(
      `/sites/${encodeURIComponent(site.code)}/holidays`, holidayDraft,
    ))
    if (result) {
      setHolidayDraft({ holiday: '', label: '' })
      holidays.refresh()
    }
  }

  async function removeHoliday(holiday: string) {
    if (!site) return
    const result = await action.act(() => del<{ removed: boolean }>(
      `/sites/${encodeURIComponent(site.code)}/holidays/${encodeURIComponent(holiday)}`,
    ))
    if (result) holidays.refresh()
  }

  async function expand(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (!site) return
    const result = await action.act(() => post(`/sites/${encodeURIComponent(site.code)}/banks/expand`, {
      module_code: bank.module, label: bank.label, small_doors: bank.small,
      medium_doors: bank.medium, large_doors: bank.large,
    }))
    if (result) { setBank({ ...bank, module: 'NEW-BANK-2' }); refresh() }
  }

  async function saveContract(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (!site) return
    const result = await action.act(() => post('/commercial/contracts', {
      company_id: user.company_id, site_code: site.code, modality: 'dedicated_monthly',
      contracted_capacity: contract.capacity, monthly_fee: contract.monthly,
      setup_fee: contract.setup, pickup_fee: contract.pickup,
    }))
    if (result) refresh()
  }

  return <section className="panel stack">
    <div className="split"><div><h2>{company?.name ?? 'Empresa'}</h2>
      <p className="muted">{site?.label ?? user.site_code} · L–S {site?.opening_time?.slice(0, 5) ?? '—'}–{site?.closing_time?.slice(0, 5) ?? '—'} · D {site?.sunday_opening_time?.slice(0, 5) ?? '—'}–{site?.sunday_closing_time?.slice(0, 5) ?? '—'} · Festivos {site?.holiday_opening_time?.slice(0, 5) ?? '—'}–{site?.holiday_closing_time?.slice(0, 5) ?? '—'} · Retiro: {site?.pickup_window_hours ?? 24} h</p>
      {company?.website_url && <a href={company.website_url} target="_blank" rel="noreferrer">Web de la empresa</a>}</div>
      <span className="badge">{commercial?.door_control === 'simulado' ? 'Control de puertas simulado' : 'Control de puertas operativo'}</span>
    </div>
    <div className="summary-cells">
      {[
        ['Solicitudes elegibles', commercial?.eligible_requests],
        ['Reservas confirmadas', commercial?.confirmed_reservations],
        ['Sin cupo', commercial?.no_capacity_requests],
        ['Ocupación', commercial ? `${Math.round(commercial.occupancy_rate * 100)}%` : '—'],
        ['Permanencia media', commercial ? `${Number(commercial.mean_stay_hours).toFixed(1)} h` : '—'],
        ['Retiros hoy', commercial?.completed_pickups_today],
        ['Vencimientos', commercial?.expired_reservations],
        ['Cuota mensual', commercial ? money(commercial.monthly_fee) : '—'],
      ].map(([label, value]) => <div className="panel" key={label}><span>{label}</span><strong>{value ?? '—'}</strong></div>)}
    </div>
    <div>
      <h3>Disponibilidad para las próximas 24 horas</h3>
      {availability.data && <div className="actions">
        {Object.entries(availability.data.available_by_size).map(([size, quantity]) =>
          <span className="badge" key={size}>{sizeLabel(size)}: {quantity}</span>)}
        <span className="muted">L–S {availability.data.opening_time.slice(0, 5)}–{availability.data.closing_time.slice(0, 5)} · D {availability.data.sunday_opening_time.slice(0, 5)}–{availability.data.sunday_closing_time.slice(0, 5)} · Festivos {availability.data.holiday_opening_time.slice(0, 5)}–{availability.data.holiday_closing_time.slice(0, 5)} · retiro hasta {availability.data.pickup_window_hours} h</span>
      </div>}
      {availability.data?.no_capacity_reason && <p className="banner info">Sin cupo de casillero compatible en esta franja; ofrece otra franja o retiro asistido.</p>}
      <ErrorNotice message={availability.error} />
    </div>
    {sites.length > 1 && <label>Sede de trabajo<select value={siteCode ?? ''} onChange={(event) => setSiteCode(event.target.value)}>
      {sites.filter((item) => item.active).map((item) => <option value={item.code} key={item.code}>{item.label}</option>)}
    </select></label>}
    {site && <div className="fields two">
      {user.role === 'admin' && ownsSite && <>
        <form className="fields two" onSubmit={(event) => { void saveHours(event) }}>
          <h3>Configurar sede y retiro</h3>
          <label>Abre<input type="time" required value={hours.opening} onChange={(event) => setHours({ ...hours, opening: event.target.value })} /></label>
          <label>Cierra<input type="time" required value={hours.closing} onChange={(event) => setHours({ ...hours, closing: event.target.value })} /></label>
          <label>Domingos · abre<input type="time" required value={hours.sundayOpening} onChange={(event) => setHours({ ...hours, sundayOpening: event.target.value })} /></label>
          <label>Domingos · cierra<input type="time" required value={hours.sundayClosing} onChange={(event) => setHours({ ...hours, sundayClosing: event.target.value })} /></label>
          <label>Feriados registrados · abre<input type="time" required value={hours.holidayOpening} onChange={(event) => setHours({ ...hours, holidayOpening: event.target.value })} /></label>
          <label>Feriados registrados · cierra<input type="time" required value={hours.holidayClosing} onChange={(event) => setHours({ ...hours, holidayClosing: event.target.value })} /></label>
          <label>Ventana de retiro (horas)<input type="number" min="1" max="168" value={hours.pickup} onChange={(event) => setHours({ ...hours, pickup: Number(event.target.value) })} /></label>
          <button className="secondary" disabled={action.busy}>Guardar horario de acceso</button>
        </form>
        <form className="fields two" onSubmit={(event) => { void addHoliday(event) }}>
          <h3>Feriados de la sede</h3>
          <label>Fecha<input type="date" required value={holidayDraft.holiday}
            onChange={(event) => setHolidayDraft({ ...holidayDraft, holiday: event.target.value })} /></label>
          <label>Nombre<input required maxLength={120} value={holidayDraft.label}
            onChange={(event) => setHolidayDraft({ ...holidayDraft, label: event.target.value })} /></label>
          <button className="secondary" disabled={action.busy}>Agregar feriado</button>
          {holidays.data?.map((item) => <div className="split" key={item.holiday}>
            <span>{item.holiday.slice(0, 10)} · {item.label}</span>
            <button type="button" className="secondary" disabled={action.busy}
              onClick={() => { void removeHoliday(item.holiday.slice(0, 10)) }}>Quitar</button>
          </div>)}
          <ErrorNotice message={holidays.error} />
        </form>
        <form className="fields two" onSubmit={(event) => { void expand(event) }}>
          <h3>Ampliar banco (sin borrar historial)</h3>
          <label>Código del módulo<input required maxLength={20} value={bank.module} onChange={(event) => setBank({ ...bank, module: event.target.value.toUpperCase() })} /></label>
          <label>Nombre<input required value={bank.label} onChange={(event) => setBank({ ...bank, label: event.target.value })} /></label>
          {([['small', 'Puertas pequeñas'], ['medium', 'Puertas medianas'], ['large', 'Puertas grandes']] as const).map(([key, title]) =>
            <label key={key}>{title}<input type="number" min="0" max="100" value={bank[key]} onChange={(event) => setBank({ ...bank, [key]: Number(event.target.value) })} /></label>)}
          <button className="secondary" disabled={action.busy}>Agregar puertas</button>
        </form>
        <form className="fields two" onSubmit={(event) => { void saveContract(event) }}>
          <h3>Acuerdo comercial mensual</h3>
          <label>Capacidad contratada<input type="number" min="1" value={contract.capacity} onChange={(event) => setContract({ ...contract, capacity: Number(event.target.value) })} /></label>
          <label>Cuota mensual (Bs)<input type="number" min="0" step=".01" value={contract.monthly} onChange={(event) => setContract({ ...contract, monthly: event.target.value })} /></label>
          <label>Puesta en marcha opcional (Bs)<input type="number" min="0" step=".01" value={contract.setup} onChange={(event) => setContract({ ...contract, setup: event.target.value })} /></label>
          <label>Recargo retiro compartido (Bs)<input type="number" min="0" step=".01" value={contract.pickup} onChange={(event) => setContract({ ...contract, pickup: event.target.value })} /></label>
          <button className="secondary" disabled={action.busy}>Guardar acuerdo</button>
        </form>
      </>}
    </div>}
    <ErrorNotice message={action.error} />
  </section>
}

function PositionDetail({ detail, refresh }: { detail: Selection; refresh: () => void }) {
  const { position, shipment } = detail
  const [move, setMove] = useState(false)
  const reservationEnd = shipment?.locker_pickup_at
    ? Date.parse(shipment.locker_pickup_at) + shipment.pickup_window_hours * 3_600_000 : null
  const expired = reservationEnd !== null && reservationEnd <= Date.now()
  const [destination, setDestination] = useState('')
  const [credential, setCredential] = useState<QR>()
  const [message, setMessage] = useState('')
  const action = useAction()
  return <div className="panel-body stack">
    <Rows entries={[
      ['Estado', <Status value={position.state} label={position.state === 'disponible' ? 'Disponible' : undefined} />], ['Tipo', position.kind === 'rack' ? 'Rack' : 'Casillero inteligente'],
      ['Tamaño', sizeLabel(position.size)],
      ['Interior', dimensions(position)],
      ['Abertura útil', `${position.opening_width} × ${position.opening_height} × ${position.opening_depth} cm`],
      ['Peso máximo', position.weight + ' kg'],
    ]} />
    {shipment && <>
      <h3>Información de la encomienda</h3>
      <Rows entries={[
        ['Guía', shipment.guide], ['Destinatario', shipment.recipient_name], ['Medidas', dimensions(shipment)],
        ['Peso real', shipment.weight + ' kg'], ['Pago', paymentMode(shipment.mode) + ' · ' + money(shipment.total)],
        ['Ingreso', formatDate(shipment.stored_at)], ['Disponible desde', formatDate(shipment.available_at)],
      ]} />
      {reservationEnd !== null && <p className={expired ? 'banner info' : 'muted'}>{expired
        ? 'Reserva vencida. Confirma el traslado físico a un rack para liberar el casillero.'
        : 'Reserva hasta ' + formatDate(new Date(reservationEnd).toISOString())}</p>}
      <h3>Historial de movimientos</h3><History events={detail.history} />
      <div className="actions">
        <Link className="button secondary" to={shipmentLink(shipment.guide)}>Gestionar guía</Link>
        <button type="button" className="secondary" onClick={() => setMove(!move)}>Reubicar</button>
        {shipment.status === 'disponible' && shipment.slot_kind === 'casillero' && !expired &&
          <button type="button" className="secondary" disabled={action.busy} onClick={async () => {
            const result = await action.act(() => post<{ credential: QR }>('/pickup/issue-qr', { guide: shipment.guide }))
            if (result) setCredential(result.credential)
          }}>Emitir QR de retiro</button>}
        {shipment.status === 'disponible' && <button type="button" className="secondary" disabled={action.busy} onClick={async () => {
          const result = await action.act(() => post('/warehouse/notify', { guide: shipment.guide, channel: 'whatsapp' }))
          if (result) setMessage('Aviso de disponibilidad simulado.')
        }}><Send size={16} /> Notificar</button>}
      </div>
      {shipment.status === 'disponible' && shipment.slot_kind === 'rack' && <CustomerPickupCode guide={shipment.guide} />}
      {shipment.status === 'disponible' && shipment.slot_kind === 'casillero' &&
        <CustomerPickupCode guide={shipment.guide} kind="locker" />}
      {move && <form className="inline-form" onSubmit={async (event) => {
        event.preventDefault()
        const reason = new FormData(event.currentTarget).get('reason')
        const result = await action.act(() => post<ShipmentResult>('/warehouse/reassign', { guide: shipment.guide, code: destination.trim().toUpperCase(), confirmed: true, reason }))
        if (result) { setCredential(result.credential ?? undefined); setMove(false); refresh() }
      }}><label>Nueva posición<input required value={destination} onChange={(event) => setDestination(event.target.value)} placeholder="R1-N2-A" /></label>
        <label>Motivo del traslado<input name="reason" required maxLength={300} /></label>
        <button className="secondary" disabled={action.busy}>Confirmar traslado</button></form>}
      <details><summary>Registrar incidencia o verificar ubicación física</summary>
        <form className="stack" onSubmit={async (event) => {
          event.preventDefault()
          const form = event.currentTarget
          if (await action.act(() => post('/warehouse/incidents', { ...Object.fromEntries(new FormData(form)), guide: shipment.guide }))) {
            form.reset(); setMessage('Incidencia registrada.'); refresh()
          }
        }}>
          <label>Tipo<select name="reason"><option value="falla_puerta">Falla de puerta</option><option value="discrepancia_ubicacion">Discrepancia de ubicación</option><option value="otro">Otra incidencia</option></select></label>
          <label>Detalle<input name="notes" minLength={3} maxLength={300} required /></label>
          <button className="secondary" disabled={action.busy}>Guardar incidencia</button>
        </form>
        {position.state !== 'reservada' && <form className="stack portal-record" onSubmit={async (event) => {
          event.preventDefault()
          const guide = new FormData(event.currentTarget).get('observed_guide')?.toString().trim().toUpperCase()
          const result = await action.act(() => post<{ matched: boolean }>('/warehouse/location-counts', { code: position.code, observed_guide: guide || null }))
          if (result) { setMessage(result.matched ? 'Conteo correcto.' : 'Discrepancia registrada.'); refresh() }
        }}><label>Guía observada en esta posición<input name="observed_guide" placeholder="Deja vacío si está desocupada" /></label>
          <button className="secondary" disabled={action.busy}>Guardar verificación física</button></form>}
      </details>
      {shipment.status === 'pendiente_deposito' && <button type="button" className="primary full" disabled={action.busy} onClick={async () => {
        const result = await action.act(() => post('/warehouse/release', { guide: shipment.guide, empty: true }))
        if (result) refresh()
      }}>Liberar reserva vacía</button>}
    </>}
    {message && <p role="status" className="banner success">{message}</p>}
    <ErrorNotice message={action.error} />
    {credential && <Credential credential={credential} onClose={() => setCredential(undefined)} />}
  </div>
}
