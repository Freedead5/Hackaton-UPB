import { useState } from 'react'
import type { FormEvent } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { Barcode, CheckCircle2, CreditCard, Hand, LockKeyhole, PackageCheck, ScanLine, Search, UserRound } from 'lucide-react'
import { ErrorNotice, Heading, QRImage, Rows, ScanImage, Section, SlotGrid, Status } from '../../components/OperationsUI'
import { ShipmentDirectory } from '../../components/ShipmentDirectory'
import { CustomerPickupCode, RackVisitInbox } from './RackVisits'
import { dimensions, invalidateOperations, money, paymentMode, post, shipmentPath, useAction, useQuery } from '../../services/operations'
import type { Event, Layout, Shipment } from '../../services/operations'

type Authorization = { guide: string; slot_code: string; opened?: boolean; error?: string; in_progress?: boolean }

export function PickupPage({ kiosk = false }: { kiosk?: boolean }) {
  const [parameters] = useSearchParams()
  const guide = parameters.get('guia') ?? ''
  const [tab, setTab] = useState<'autonomous' | 'assisted'>(guide ? 'assisted' : 'autonomous')
  return <>
    <Heading title="Retiro de encomiendas" icon={<PackageCheck />} subtitle="Entrega por casillero de autoservicio o mediante ventanilla." />
    {!kiosk && <div className="tabs pickup-tabs">
      <button type="button" className={tab === 'autonomous' ? 'primary' : 'secondary'} onClick={() => setTab('autonomous')}><LockKeyhole size={19} /> Retiro autónomo mediante casillero</button>
      <button type="button" className={tab === 'assisted' ? 'primary' : 'secondary'} onClick={() => setTab('assisted')}><UserRound size={19} /> Retiro mediante ventanilla</button>
    </div>}
    {kiosk ? <Autonomous kiosk /> : <div className="fields two pickup-grid">
      {tab === 'autonomous' ? <><Autonomous key="qr" /><Assisted key="staff" guide={guide} /></> :
        <><Assisted key="staff" guide={guide} /><Autonomous key="qr" /></>}
    </div>}
    {!kiosk && <div className="workspace-list stack"><RackVisitInbox />
      <ShipmentDirectory title="Encomiendas para retiro" stage="pickup" target={(item) => '/retiro?guia=' + encodeURIComponent(item.guide)} /></div>}
  </>
}

function Autonomous({ kiosk = false }: { kiosk?: boolean }) {
  const [input, setInput] = useState('')
  const [credential, setCredential] = useState('')
  const [auth, setAuth] = useState<Authorization>()
  const [phase, setPhase] = useState(0)
  const action = useAction()
  const layout = useQuery<Layout>(kiosk ? null : '/warehouse/layout', 5000)

  async function validate(token: string) {
    if (!token.trim()) return
    setInput(token)
    setPhase(0)
    setAuth(undefined)
    const result = await action.act(() => post<Authorization>('/pickup/validate-qr', { token: token.trim() }))
    if (!result) return
    setCredential(token.trim())
    setAuth(result)
    setPhase(result.in_progress ? 2 : 1)
  }
  async function open() {
    const result = await action.act(() => post<Authorization>('/pickup/authorize-opening', { token: credential }))
    if (!result) return
    if (result.error || !result.opened) {
      action.setError(result.error ?? 'No se confirmó la apertura.')
      return
    }
    setPhase(2)
    layout.refresh()
  }
  async function finish() {
    const result = await action.act(() => post<{ guide: string }>('/pickup/confirm', { token: credential, removed: true, closed: true }))
    if (!result) return
    setPhase(3)
    setInput('')
    setCredential('')
    layout.refresh()
  }

  return <Section title="Escaneo y validación de retiro" icon={<ScanLine />}>
    <ol className="pickup-steps">{['Escaneo', 'Validación', 'Apertura', 'Retiro y cierre'].map((entry, index) =>
      <li key={entry} className={index <= phase ? 'complete' : ''}><span>{index < phase ? <CheckCircle2 size={16} /> : index + 1}</span>{entry}</li>)}</ol>
    <form className="inline-form" onSubmit={(event) => { event.preventDefault(); void validate(input) }}>
      <label>Código del QR de retiro<input type="password" value={input} disabled={phase === 2} placeholder="Escanea o pega el código" onChange={(event) => setInput(event.target.value)} required /></label>
      <button className="secondary" disabled={action.busy || phase === 2}><Barcode size={18} /> Validar</button>
    </form>
    {phase !== 2 && <ScanImage label="Escanear imagen de retiro" onScan={(value) => { void validate(value) }} />}
    <ErrorNotice message={action.error} />
    {auth && phase !== 3 && <p className="banner success"><strong>Casillero {auth.slot_code}</strong> · Guía {auth.guide}</p>}
    {phase === 3 && <p role="status" className="banner success">Retiro confirmado. El casillero quedó libre.</p>}
    {!kiosk && layout.data && <div className="pickup-lockers"><h3>Banco de casilleros</h3>
      {[1, 2].map((row) => <SlotGrid key={row} className="compact" positions={layout.data!.lockers.filter((slot) => slot.layout_row === row)} active={auth?.slot_code} />)}
    </div>}
    <div className="actions">
      <button type="button" className="primary" disabled={phase !== 1 || action.busy} onClick={() => { void open() }}><LockKeyhole size={17} /> Simular apertura del casillero</button>
      <button type="button" className="secondary" disabled={phase !== 2 || action.busy} onClick={() => { void finish() }}><CheckCircle2 size={17} /> Confirmar retiro y cierre</button>
    </div>
  </Section>
}

function Assisted({ guide }: { guide: string }) {
  const [input, setInput] = useState(guide)
  const [parcel, setParcel] = useState<Shipment>()
  const [message, setMessage] = useState('')
  const action = useAction()
  const lookup = useQuery<Shipment>(input ? shipmentPath(input) : null)
  const current = parcel?.guide === input ? parcel : lookup.data
  const layout = useQuery<Layout>(current ? '/warehouse/layout' : null, 5000)
  const history = useQuery<Event[]>(current ? `/shipments/${current.id}/history` : null, 5000)
  const steps = ['llegada_destinatario', 'atencion_iniciada', 'ubicacion_localizada']
  const audit = history.data ?? []
  const lastFailure = audit.map((event) => event.kind).lastIndexOf('visita_sin_retiro')
  const visitEvents = audit.slice(lastFailure + 1)
  const milestone = steps.findIndex((kind) => !visitEvents.some((event) => event.kind === kind))
  const rack = layout.data?.racks.find((item) => item.positions.some((slot) => slot.code === current?.slot_code))

  function lookupGuide(value: string) {
    setMessage('')
    setParcel(undefined)
    setInput(value.trim().toUpperCase().replace(/^SMARTLOCKER:GUIA:/, ''))
    lookup.refresh()
  }
  async function finish(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (!current) return
    const data = new FormData(event.currentTarget)
    const result = await action.act(() => post<{ shipment: Shipment }>('/pickup/assisted', {
      guide: current.guide, identity_number: data.get('identity_number'), complement: data.get('complement'), confirmed: data.has('confirmed'),
    }))
    if (result) { setParcel(result.shipment); invalidateOperations(); layout.refresh(); setMessage('Entrega confirmada. La posición quedó libre.') }
  }
  return <Section title="Retiro mediante ventanilla" icon={<UserRound />}>
    <form className="inline-form" onSubmit={(event) => { event.preventDefault(); lookupGuide(String(new FormData(event.currentTarget).get('guide'))) }}>
      <label>Buscar guía<input name="guide" defaultValue={guide} placeholder="Número de guía" required /></label><button className="secondary"><Search size={17} /> Buscar</button>
    </form>
    <ScanImage label="Escanear guía" onScan={lookupGuide} />
    <ErrorNotice message={action.error || lookup.error} />
    {message && <p role="status" className="banner success">{message}</p>}
    {current && <>
      <div className="receipt-info"><Rows entries={[
        ['Guía', current.guide], ['Destinatario', current.recipient_name], ['Ubicación', current.slot_code],
        ['Medidas', dimensions(current)], ['Modalidad', paymentMode(current.mode)],
        ['Importe pendiente', money(current.balance)], ['Estado', <Status value={current.status} />],
      ]} /><QRImage id={current.id} /></div>
      {rack && <div className="pickup-rack"><h3>{rack.label}</h3>{[...new Set(rack.positions.map((slot) => slot.level))]
        .sort((a, b) => (b ?? 0) - (a ?? 0)).map((level) => <SlotGrid key={level} positions={rack.positions.filter((slot) => slot.level === level)} active={current.slot_code} />)}</div>}
      {current.status === 'disponible' && current.slot_kind === 'rack' && <CustomerPickupCode key={current.guide} guide={current.guide} />}
      {!['entregada', 'cancelada'].includes(current.status) && history.data && milestone >= 0 && <button type="button"
        className="secondary" disabled={action.busy} onClick={async () => {
          const result = await action.act(() => post('/pickup/assisted-event/' + steps[milestone], { guide: current.guide }))
          if (result) history.refresh()
        }}>{['Registrar llegada del destinatario', 'Iniciar atención', 'Confirmar localización'][milestone]}</button>}
      {current.status === 'disponible' && current.slot_kind === 'casillero' &&
        <Link className="button secondary" to={'/almacen?posicion=' + encodeURIComponent(current.slot_code ?? '')}>Solicitar traslado a rack para retiro asistido</Link>}
      {!['entregada', 'cancelada'].includes(current.status) && history.data && milestone !== 0 && <details>
        <summary>Registrar salida sin retiro</summary>
        <form className="stack" onSubmit={async (event) => {
          event.preventDefault()
          const form = event.currentTarget
          if (await action.act(() => post('/pickup/visit-failures', { guide: current.guide, ...Object.fromEntries(new FormData(form)) }))) {
            form.reset(); history.refresh(); invalidateOperations(); setMessage('Salida sin retiro registrada.')
          }
        }}>
          <label>Motivo<select name="reason">
            <option value="pieza_no_disponible">Pieza aún no disponible</option><option value="sin_localizar">Pieza sin localizar</option>
            <option value="pago_pendiente">Pago pendiente</option><option value="falla_puerta">Falla de puerta</option><option value="otro">Otro</option>
          </select></label>
          <label>Observación<input name="notes" maxLength={300} /></label>
          <button className="secondary" disabled={action.busy}>Cerrar visita sin entrega</button>
        </form>
      </details>}
      {current.status === 'disponible' && Number(current.balance) > 0 && <form className="inline-form" onSubmit={async (event) => {
        event.preventDefault()
        const data = new FormData(event.currentTarget)
        const result = await action.act(() => post<Shipment>('/pickup/register-payment', {
          guide: current.guide, amount: Number(data.get('amount')), method: data.get('method'), request_id: crypto.randomUUID(),
        }))
        if (result) setParcel(result)
      }}>
        <label>Importe a cobrar<input name="amount" type="number" min=".01" step=".01" max={Number(current.balance)} defaultValue={current.balance} required /></label>
        <label>Método<select name="method"><option value="efectivo">Efectivo</option><option value="transferencia">Transferencia</option></select></label>
        <button className="secondary" disabled={action.busy}><CreditCard size={16} /> Registrar pago</button>
      </form>}
      {current.status === 'disponible' && current.slot_kind === 'rack' && <form onSubmit={finish}>
        <div className="fields two">
          <label>Cédula del destinatario<input name="identity_number" required maxLength={32} /></label>
          <label>Complemento<input name="complement" maxLength={12} /></label>
        </div>
        <label className="check-line"><input type="checkbox" name="confirmed" required /> Confirmo la entrega física de la encomienda</label>
        <button className="primary full" disabled={action.busy || Number(current.balance) > 0}><Hand size={17} /> Confirmar entrega</button>
      </form>}
    </>}
  </Section>
}
