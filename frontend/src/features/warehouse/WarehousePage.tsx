import { useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { Box, Grid2X2, Layers, LockKeyhole, PackageOpen, RefreshCw, Send, Warehouse, X } from 'lucide-react'
import { Credential, ErrorNotice, Heading, History, Rows, SlotGrid, Status } from '../../components/OperationsUI'
import { ShipmentDirectory } from '../../components/ShipmentDirectory'
import { CustomerPickupCode, RackVisitInbox } from '../pickup/RackVisits'
import { dimensions, formatDate, money, paymentMode, post, shipmentLink, sizeLabel, useAction, useQuery } from '../../services/operations'
import type { Layout, Position, QR, Selection, Shipment, ShipmentResult } from '../../services/operations'

type Summary = { total: number; disponible: number; ocupada: number; reservada: number; inhabilitada: number }
type View = 'general' | 'rack' | 'casillero'
const states = ['disponible', 'reservada', 'ocupada', 'inhabilitada'] as const

export function WarehousePage({ initial = 'general' }: { initial?: View }) {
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
  const counts = summary.data
  const assigned = (counts?.ocupada ?? 0) + (counts?.reservada ?? 0)
  const ratio = counts?.total ? (assigned / counts.total) * 100 : 0
  const filters = (slot: Position) => (size && slot.size !== size) || (state && slot.state !== state)
    || (mode && slot.mode !== mode) || (minAge && (!slot.stored_at || Date.now() - Date.parse(slot.stored_at) < Number(minAge) * 3_600_000))
  const highlight = (slot: Position) => select(slot.code)
  const refresh = () => { result.refresh(); summary.refresh(); detail.refresh(); queue.refresh() }

  return <>
    <Heading title="Almacén" subtitle="Ocupación y movimientos de racks y casilleros inteligentes." icon={<Warehouse />} />
    <div className="workspace-list"><RackVisitInbox /></div>
    <div className="warehouse-toolbar">
      <div className="tabs">{([['general', 'Vista general', Grid2X2], ['rack', 'Racks', Layers], ['casillero', 'Casilleros', LockKeyhole]] as const).map(([key, label, Icon]) =>
        <button type="button" key={key} className={view === key ? 'primary' : 'secondary'} onClick={() => setView(key)}><Icon size={17} />{label}</button>)}</div>
      <div className="occupancy panel"><span>Ocupación general</span><progress value={assigned} max={counts?.total || 72} /><strong>{assigned} / {counts?.total ?? '—'} ({ratio.toFixed(1)} %)</strong></div>
      <div className="summary-cells">{states.map((entry) => <div className="panel" key={entry}><Status value={entry} /><strong>{counts?.[entry] ?? '—'}</strong></div>)}</div>
    </div>
    <div className="warehouse-layout">
      <div className="warehouse-main">
        <div className="warehouse-filters panel">
          <label>Tamaño<select value={size} onChange={(event) => setSize(event.target.value)}><option value="">Todos</option>{['pequeno', 'mediano', 'grande'].map((item) => <option key={item} value={item}>{sizeLabel(item)}</option>)}</select></label>
          <label>Estado<select value={state} onChange={(event) => setState(event.target.value)}><option value="">Todos</option>{states.map((item) => <option key={item} value={item}>{item}</option>)}</select></label>
          <label>Pago<select value={mode} onChange={(event) => setMode(event.target.value)}><option value="">Todos</option><option value="prepago">Prepago</option><option value="por_pagar">Por pagar</option></select></label>
          <label>Antigüedad<select value={minAge} onChange={(event) => setAge(event.target.value)}><option value="">Todas</option><option value="24">24 horas o más</option><option value="72">72 horas o más</option></select></label>
          <button type="button" className="secondary" onClick={refresh} aria-label="Actualizar almacén"><RefreshCw size={16} /></button>
        </div>
        <ErrorNotice message={result.error || summary.error} />
        <div className="warehouse-scene">
          {view !== 'casillero' && <div className="rack-wall">{result.data?.racks.map((rack) => <article className="steel-rack" key={rack.code}>
            <header><strong>{rack.label.toUpperCase()} ({rack.code})</strong><span>{rack.exterior_width} × {rack.exterior_height} × {rack.exterior_depth} cm</span></header>
            {[3, 2, 1].map((level) => <SlotGrid key={level} positions={rack.positions.filter((position) => position.level === level)} active={active} onSelect={highlight} dim={(item) => Boolean(filters(item))} />)}
          </article>)}</div>}
          {view !== 'rack' && <article className="lockers-bank">
            <header><LockKeyhole size={18} /><strong>Casilleros inteligentes</strong><span>12 pequeños · 8 medianos · 4 grandes</span></header>
            {[1, 2].map((row) => <SlotGrid key={row} positions={result.data?.lockers.filter((item) => item.layout_row === row) ?? []} active={active} onSelect={highlight} dim={(item) => Boolean(filters(item))} />)}
          </article>}
        </div>
        <div className="legend">{states.map((entry) => <Status key={entry} value={entry} />)}</div>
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

function PositionDetail({ detail, refresh }: { detail: Selection; refresh: () => void }) {
  const { position, shipment } = detail
  const [move, setMove] = useState(false)
  const [destination, setDestination] = useState('')
  const [credential, setCredential] = useState<QR>()
  const [message, setMessage] = useState('')
  const action = useAction()
  return <div className="panel-body stack">
    <Rows entries={[
      ['Estado', <Status value={position.state} />], ['Tipo', position.kind === 'rack' ? 'Rack' : 'Casillero inteligente'],
      ['Tamaño', sizeLabel(position.size)], ['Dimensiones útiles', dimensions(position)], ['Peso máximo', position.weight + ' kg'],
    ]} />
    {shipment && <>
      <h3>Información de la encomienda</h3>
      <Rows entries={[
        ['Guía', shipment.guide], ['Destinatario', shipment.recipient_name], ['Medidas', dimensions(shipment)],
        ['Peso real', shipment.weight + ' kg'], ['Pago', paymentMode(shipment.mode) + ' · ' + money(shipment.total)],
        ['Ingreso', formatDate(shipment.stored_at)], ['Disponible desde', formatDate(shipment.available_at)],
      ]} />
      <h3>Historial de movimientos</h3><History events={detail.history} />
      <div className="actions">
        <Link className="button secondary" to={shipmentLink(shipment.guide)}>Gestionar guía</Link>
        <button type="button" className="secondary" onClick={() => setMove(!move)}>Reubicar</button>
        {shipment.status === 'disponible' && shipment.slot_kind === 'casillero' &&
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
      {move && <form className="inline-form" onSubmit={async (event) => {
        event.preventDefault()
        const result = await action.act(() => post<ShipmentResult>('/warehouse/reassign', { guide: shipment.guide, code: destination.trim().toUpperCase(), confirmed: true }))
        if (result) { setCredential(result.credential ?? undefined); setMove(false); refresh() }
      }}><label>Nueva posición<input required value={destination} onChange={(event) => setDestination(event.target.value)} placeholder="R1-N2-A" /></label>
        <button className="secondary" disabled={action.busy}>Confirmar traslado</button></form>}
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
