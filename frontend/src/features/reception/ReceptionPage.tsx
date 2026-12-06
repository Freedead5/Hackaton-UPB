import { useState } from 'react'
import type { FormEvent } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { Box, ClipboardCheck, Download, LocateFixed, Search, Send } from 'lucide-react'
import { Credential, ErrorNotice, Heading, QRImage, Rows, ScanImage, Section, SlotGrid, Status } from '../../components/OperationsUI'
import { ShipmentDirectory } from '../../components/ShipmentDirectory'
import { CustomerPickupCode } from '../pickup/RackVisits'
import { dimensions, formatDate, invalidateOperations, money, paymentMode, post, shipmentPath, useAction, useQuery } from '../../services/operations'
import type { City, Layout, QR, Recommendation, Shipment, ShipmentResult } from '../../services/operations'

export function ReceptionPage() {
  const [search, setSearch] = useSearchParams()
  const guide = search.get('guia') ?? ''
  const [input, setInput] = useState(guide)
  const action = useAction()
  const cities = useQuery<City[]>('/destinations')
  const layout = useQuery<Layout>('/warehouse/layout', 6000)
  const query = useQuery<Shipment>(guide ? shipmentPath(guide) : null, 6000)
  const parcel = query.data
  const city = (code: string) => cities.data?.find((item) => item.code === code)?.name ?? code

  async function scan(value: string) {
    if (!value.trim()) return
    const result = await action.act(() => post<Shipment>('/reception/scan', { value }))
    if (!result) return
    setInput(result.guide)
    setSearch({ guia: result.guide })
    if (guide === result.guide) query.refresh()
  }

  return <>
    <Heading icon={<Download />} title="Recepción de encomiendas" subtitle="Verifica la llegada y asigna cada guía a una posición compatible." />
    <div className="panel reception-toolbar">
      <ScanImage onScan={(value) => { void scan(value) }} />
      <form className="inline-form" onSubmit={(event) => { event.preventDefault(); void scan(input) }}>
        <label>Buscar por número de guía<input value={input} onChange={(event) => setInput(event.target.value)} placeholder="Ej. SCZ-261205-0001" /></label>
        <button className="secondary" disabled={action.busy}><Search size={18} /> Buscar</button>
      </form>
      <div className="arrival-meta">
        <div><span>Transporte recibido</span><strong>{parcel?.bus_code ?? '—'}</strong></div>
        <div><span>Placa</span><strong>{parcel?.plate ?? '—'}</strong></div>
        <div><span>Origen</span><strong>{parcel ? city(parcel.origin) : '—'}</strong></div>
        <div><span>Llegada</span><strong>{formatDate(parcel?.arrived_at)}</strong></div>
      </div>
    </div>
    <ErrorNotice message={action.error || query.error} />
    {parcel ? <VerificationPanel key={parcel.guide} initial={parcel} city={city(parcel.destination)}
      layout={layout.data} />
      : <Section title="Asignación inteligente" icon={<LocateFixed />}>
        <p className="muted">Abre una encomienda de la bandeja o escanea su QR para ver el estado y asignar una posición.</p>
      </Section>}
    <div className="workspace-list"><ShipmentDirectory title="Bandeja de recepción" stage="reception"
      target={(item) => '/recepcion?guia=' + encodeURIComponent(item.guide)} /></div>
  </>
}

function VerificationPanel({ initial, city, layout }: { initial: Shipment; city: string; layout?: Layout }) {
  const parcel = initial
  const [selected, setSelected] = useState<string | null>(null)
  const [credential, setCredential] = useState<QR>()
  const [pickupAt, setPickupAt] = useState('')
  const [depositReason, setDepositReason] = useState('')
  const action = useAction()
  const awaitingRelease = parcel.transport_mode === 'aereo' && !parcel.cargo_released_at
  const canAssign = parcel.destination === 'SCZ' && ['recibida_destino', 'espera_espacio'].includes(parcel.status)
  const recommendationQuery = useQuery<Recommendation>(canAssign
    ? '/reception/recommend-position/' + encodeURIComponent(parcel.guide) : null, 6000)
  const recommendation = recommendationQuery.data
  const choice = [recommendation?.recommended, ...(recommendation?.alternatives ?? [])].find((item) => item?.code === selected) ?? recommendation?.recommended
  const canVerify = (parcel.status === 'en_transito' && Boolean(parcel.received_at))
    || ['recibida_destino', 'revision', 'espera_espacio'].includes(parcel.status)
  const isReserved = parcel.status === 'pendiente_deposito'
  const stored = ['disponible', 'retiro_en_proceso'].includes(parcel.status)
  const slotCode = (isReserved || stored) ? parcel.slot_code : choice?.code
  const rack = layout?.racks.find((item) => item.positions.some((position) => position.code === slotCode))
  const positions = rack?.positions.filter((position) => position.level === rack.positions.find((slot) => slot.code === slotCode)?.level)
    ?? layout?.lockers ?? []

  async function verify(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const data = new FormData(event.currentTarget)
    setSelected(null)
    const next = await action.act(() => post<Shipment>('/reception/verify', {
      guide: parcel.guide, width: Number(data.get('width')), height: Number(data.get('height')),
      depth: Number(data.get('depth')), weight: Number(data.get('weight')),
      fragile: data.has('fragile'), authorized: data.has('authorized'), special_conditions: data.has('special_conditions'),
      requires_review: data.has('requires_review'), damaged: data.get('condition') === 'danada',
      can_rotate: data.has('can_rotate'), observations: data.get('observations'),
    }))
    if (next) invalidateOperations()
  }

  async function store() {
    if (!isReserved) {
      const next = await action.act(() => post<Shipment>('/reception/reserve', { guide: parcel.guide, code: choice?.code ?? null }))
      if (next) invalidateOperations()
      return
    }
    const result = await action.act(() => post<ShipmentResult>('/reception/confirm-storage', {
      guide: parcel.guide, present: true, closed: true, reason: depositReason.trim() || null,
      locker_pickup_at: parcel.slot_kind === 'casillero' && pickupAt ? pickupAt + ':00-04:00' : null,
    }))
    if (!result) return
    invalidateOperations()
    if (result.credential) setCredential(result.credential)
  }

  return <div className="fields two reception-grid">
    <div className="stack">
      {isReserved && parcel.slot_kind === 'casillero' && <Section title="Reserva de casillero">
        <label>Inicio del retiro (hora de Bolivia)<input type="datetime-local" value={pickupAt} onChange={(event) => setPickupAt(event.target.value)} /></label>
        <p className="muted">La reserva dura 24 h. Si dejas el horario vacío, empieza al confirmar el depósito.</p>
      </Section>}
      <Section title="Información de la encomienda" icon={<Box />}>
        <div className="receipt-info"><QRImage id={parcel.id} /><Rows entries={[
          ['Guía', parcel.guide], ['Remitente', parcel.sender_name], ['Destinatario', parcel.recipient_name],
          ['Destino', city], ['Pago', paymentMode(parcel.mode) + ' · ' + money(parcel.total)],
          ['Piezas', parcel.pieces], ['Estado', <Status value={parcel.status} />],
        ]} /></div>
      </Section>
      <Section title="Verificación de la encomienda" icon={<ClipboardCheck />}>
        {parcel.destination !== 'SCZ' && <p className="banner info">Destino sin almacén en el piloto de Santa Cruz de la Sierra.</p>}
        {awaitingRelease && <p className="banner info">Carga aérea pendiente de liberación.</p>}
        {awaitingRelease && parcel.arrived_at && <button type="button" className="primary" disabled={action.busy} onClick={async () => {
          const result = await action.act(() => post('/reception/release-cargo', { guide: parcel.guide }))
          if (result) invalidateOperations()
        }}>Confirmar liberación de carga</button>}
        {parcel.cargo_released_at && <p>Carga liberada el {formatDate(parcel.cargo_released_at)}</p>}
        {parcel.status === 'en_transito' && parcel.arrived_at && !parcel.received_at && !awaitingRelease &&
          <button type="button" className="secondary" disabled={action.busy} onClick={async () => {
            if (await action.act(() => post('/reception/receive-piece', { guide: parcel.guide }))) invalidateOperations()
          }}>Confirmar recepción física de la pieza</button>}
        {parcel.received_at && <p className="muted">Recepción física {formatDate(parcel.received_at)}</p>}
        <form onSubmit={verify}>
          <fieldset disabled={!canVerify || awaitingRelease || action.busy}>
            <div className="fields four">
              {([['width', 'Ancho'], ['height', 'Alto'], ['depth', 'Fondo'], ['weight', 'Peso kg']] as const).map(([key, label]) => <label key={key}>{label}<input name={key} type="number" min=".01" step="any" defaultValue={parcel[key]} required /></label>)}
            </div>
            <label>Estado exterior del embalaje<select name="condition" defaultValue="bien"><option value="bien">En buen estado</option><option value="danada">Presenta daños</option></select></label>
            <div className="checks">
              <label><input type="checkbox" name="fragile" defaultChecked={parcel.fragile} /> Es frágil</label>
              <label><input type="checkbox" name="special_conditions" defaultChecked={parcel.special_conditions} /> Condiciones especiales</label>
              <label><input type="checkbox" name="requires_review" defaultChecked={parcel.requires_review} /> Requiere revisión</label>
              <label><input type="checkbox" name="authorized" defaultChecked={parcel.authorized} /> Autorizar autoservicio</label>
              <label><input type="checkbox" name="can_rotate" defaultChecked={parcel.can_rotate} /> Permitir rotación</label>
            </div>
            <label>Observaciones<input name="observations" defaultValue={parcel.observations ?? ''} maxLength={500} /></label>
            <button className="secondary"><ClipboardCheck size={16} /> Verificar encomienda</button>
          </fieldset>
        </form>
      </Section>
    </div>
    <Section title="Asignación inteligente" icon={<LocateFixed />}>
      {slotCode ? <div className="banner success"><strong>{(choice?.kind ?? parcel.slot_kind) === 'casillero' ? 'Casillero' : 'Posición'} {slotCode}</strong>
        <span>{stored ? 'Depósito confirmado' : isReserved ? 'Reserva confirmada. El depósito sigue pendiente.' : choice?.reason}</span></div> :
        <p className="banner info">{parcel.status === 'revision' ? 'La encomienda está en revisión.' :
          ['entregada', 'cancelada'].includes(parcel.status) ? 'La encomienda ya no necesita una posición.' :
            parcel.status === 'espera_espacio' && recommendation ? 'En cola de espera: todavía no hay espacio compatible.' :
            canAssign ? recommendation ? 'Sin espacio compatible. Puedes enviar la encomienda a la cola.' : 'Consultando posiciones compatibles…' :
            canVerify ? 'Verifica la encomienda para obtener una recomendación.' : 'Confirma el arribo y la recepción de la pieza para verificarla.'}</p>}
      {!canVerify && !isReserved && !stored && ['pendiente_transporte', 'asignada_bus', 'en_carga', 'en_transito'].includes(parcel.status)
        && <Link className="button secondary" to={'/buses?guia=' + encodeURIComponent(parcel.guide)}>Gestionar transporte</Link>}
      {slotCode && <div className="assignment-detail">
        <Rows entries={[...(choice ? [
          ['Orientación', choice.orientation.join(' × ') + ' cm'], ['Aprovechamiento', Math.round(choice.utilization * 100) + '%'],
        ] as [string, string][] : []), ['Medidas verificadas', dimensions(parcel)], ['Peso', parcel.weight + ' kg']]} />
        {layout && <div><h3>{rack?.label ?? 'Casilleros (zona QR)'}</h3><SlotGrid positions={positions} active={slotCode} /></div>}
      </div>}
      {recommendation?.alternatives.length ? <label>Posiciones compatibles<select value={selected ?? ''} onChange={(event) => setSelected(event.target.value || null)}>
        <option value="">Recomendación automática</option>{[recommendation.recommended, ...recommendation.alternatives].map((item) => item && <option value={item.code} key={item.code}>{item.code} · {item.kind}</option>)}
      </select></label> : null}
      <ErrorNotice message={action.error || recommendationQuery.error} />
      {isReserved && <label>Motivo del depósito<input value={depositReason} maxLength={300} onChange={(event) => setDepositReason(event.target.value)} placeholder="Recepción regular" /></label>}
      {((recommendation && (choice || parcel.status !== 'espera_espacio')) || isReserved) && <button className="primary full" type="button" disabled={action.busy} onClick={() => { void store() }}>
        <Send size={17} /> {isReserved ? 'Confirmar almacenamiento y notificar' : choice ? 'Reservar posición' : 'Enviar a cola de espera'}
      </button>}
      {parcel.status === 'disponible' && parcel.slot_kind === 'rack' && <CustomerPickupCode key={parcel.guide} guide={parcel.guide} />}
      {parcel.status === 'disponible' && parcel.slot_kind === 'casillero' &&
        <CustomerPickupCode key={parcel.guide} guide={parcel.guide} kind="locker" />}
      {credential && <Credential credential={credential} onClose={() => setCredential(undefined)} />}
      {stored && <div className="actions"><Link className="button secondary" to={'/almacen?posicion=' + encodeURIComponent(parcel.slot_code ?? '')}>Ver posición en almacén</Link>
        <Link className="button secondary" to={'/retiro?guia=' + encodeURIComponent(parcel.guide)}>Abrir retiro</Link></div>}
    </Section>
  </div>
}
