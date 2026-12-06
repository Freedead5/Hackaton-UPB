import { useEffect, useState } from 'react'
import type { FormEvent } from 'react'
import { Link } from 'react-router-dom'
import { Barcode, Box, BusFront, CreditCard, FileText, Package, Printer, Send, UserRound } from 'lucide-react'
import { ErrorNotice, Heading, QRImage, Rows, Section, Status } from '../../components/OperationsUI'
import { ShipmentDirectory } from '../../components/ShipmentDirectory'
import { dimensions, formatDate, invalidateOperations, money, paymentMode, post, shipmentLink, useAction, useQuery } from '../../services/operations'
import type { City, Person, Shipment, Trip } from '../../services/operations'

const blanks: Person = { full_name: '', identity_number: '', complement: '', phone: '' }
type Draft = { width_cm: string; height_cm: string; depth_cm: string; weight_kg: string }
const empty: Draft = { width_cm: '', height_cm: '', depth_cm: '', weight_kg: '' }

function PersonFields({ title, person, setPerson }: { title: string; person: Person; setPerson: (person: Person) => void }) {
  return <Section title={title} icon={<UserRound />}>
    <label>Nombre completo <em>*</em><input required maxLength={120} value={person.full_name} onChange={(event) => setPerson({ ...person, full_name: event.target.value })} /></label>
    <div className="fields two">
      <label>Cédula de identidad <em>*</em><input required maxLength={32} value={person.identity_number} onChange={(event) => setPerson({ ...person, identity_number: event.target.value })} /></label>
      <label>Número de celular <em>*</em><input required type="tel" minLength={7} maxLength={20} value={person.phone} onChange={(event) => setPerson({ ...person, phone: event.target.value })} /></label>
      <label>Complemento<input maxLength={12} value={person.complement} onChange={(event) => setPerson({ ...person, complement: event.target.value })} /></label>
      <label>Correo electrónico<input type="email" maxLength={120} value={person.email ?? ''} onChange={(event) => setPerson({ ...person, email: event.target.value || null })} /></label>
    </div>
  </Section>
}

const physical: [keyof Draft, string][] = [
  ['width_cm', 'Ancho (cm)'], ['height_cm', 'Alto (cm)'], ['depth_cm', 'Fondo (cm)'], ['weight_kg', 'Peso (kg)'],
]

export function ShipmentsPage() {
  const cities = useQuery<City[]>('/destinations')
  const [sender, setSender] = useState(blanks)
  const [recipient, setRecipient] = useState(blanks)
  const [draft, setDraft] = useState<Draft>(empty)
  const [origin, setOrigin] = useState('SCZ')
  const [destination, setDestination] = useState('LPZ')
  const [trip, setTrip] = useState('')
  const [mode, setMode] = useState<'prepago' | 'por_pagar'>('prepago')
  const [amount, setAmount] = useState('45')
  const [saved, setSaved] = useState<Shipment>()
  const [notice, setNotice] = useState('')
  const [routes, setRoutes] = useState<{ key: string; trips: Trip[]; error?: string }>()
  const action = useAction()
  const queryKey = JSON.stringify({ origin, destination, width_cm: Number(draft.width_cm), height_cm: Number(draft.height_cm), depth_cm: Number(draft.depth_cm), weight_kg: Number(draft.weight_kg) })
  const routeResult = routes?.key === queryKey ? routes : undefined
  const recommended = routeResult?.trips[0]
  const selectedTrip = routeResult?.trips.find((route) => String(route.id) === trip)
  const cityName = (code: string) => cities.data?.find((city) => city.code === code)?.name ?? code

  useEffect(() => {
    const data = JSON.parse(queryKey)
    if (data.origin === data.destination || physical.some(([key]) => !data[key])) return
    let active = true
    const wait = window.setTimeout(() => {
      post<{ recommended: Trip | null; alternatives: Trip[] }>('/departures/recommend', data)
        .then(({ recommended, alternatives }) => {
          if (active) setRoutes({ key: queryKey, trips: recommended ? [recommended, ...alternatives] : [] })
        }).catch((error: Error) => { if (active) setRoutes({ key: queryKey, trips: [], error: error.message }) })
    }, 220)
    return () => { active = false; window.clearTimeout(wait) }
  }, [queryKey])

  async function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    setNotice('')
    const data = new FormData(event.currentTarget)
    const shipment = await action.act(() => post<Shipment>('/shipments', {
      ...JSON.parse(queryKey), sender, recipient, mode, amount: Number(amount),
      description: data.get('description'), pieces: Number(data.get('pieces')),
      fragile: data.has('fragile'), special_conditions: data.has('special_conditions'),
      authorized: data.has('authorized'), can_rotate: data.has('can_rotate'),
      confirm_payment: mode === 'prepago' && data.has('confirm_payment'),
      payment_method: data.get('payment_method') || 'efectivo',
      departure_id: selectedTrip?.id ?? null,
    }))
    if (shipment) {
      setSaved(shipment)
      invalidateOperations()
    }
  }

  return <>
    <Heading title="Registro de envíos" subtitle="Registra una nueva encomienda para su transporte a otra ciudad." />
    <div className="shipment-layout">
      <form className="shipment-form" onSubmit={save}>
        <div className="fields two"><PersonFields title="Datos del remitente" person={sender} setPerson={setSender} /><PersonFields title="Datos del destinatario" person={recipient} setPerson={setRecipient} /></div>
        <div className="fields two">
          <Section title="Datos de la encomienda" icon={<Box />}>
            <div className="package-form">
              <div><div className="fields dimensions">{physical.map(([key, label]) => <label key={key}>{label} <em>*</em>
                <input type="number" required min=".01" max="5000" step="any" value={draft[key]} onChange={(event) => setDraft({ ...draft, [key]: event.target.value })} />
              </label>)}<label>Piezas<input name="pieces" type="number" required min="1" max="100" defaultValue={1} /></label></div>
              <label>Descripción del contenido <em>*</em><textarea name="description" required maxLength={500} rows={2} /></label></div>
              <div className="box-preview"><div className="box-model"><span /></div><p>{draft.width_cm || '—'} × {draft.height_cm || '—'} × {draft.depth_cm || '—'} cm</p><small>{draft.weight_kg || '—'} kg</small></div>
            </div>
            <div className="checks">
              <label><input type="checkbox" name="fragile" /> Contenido frágil</label>
              <label><input type="checkbox" name="special_conditions" /> Condiciones especiales</label>
              <label><input type="checkbox" name="authorized" /> Autorizar retiro mediante autoservicio</label>
              <label><input type="checkbox" name="can_rotate" /> Permitir rotación durante el almacenamiento</label>
            </div>
          </Section>
          <Section title="Destino y asignación de transporte" icon={<BusFront />}>
            <div className="fields two">
              <label>Ciudad de origen<select value={origin} onChange={(event) => { setOrigin(event.target.value); setTrip('') }}>{cities.data?.map((city) => <option key={city.code} value={city.code}>{city.name}</option>)}</select></label>
              <label>Ciudad de destino <em>*</em><select value={destination} onChange={(event) => { setDestination(event.target.value); setTrip('') }}>{cities.data?.map((city) => <option key={city.code} value={city.code}>{city.name}</option>)}</select></label>
            </div>
            <ErrorNotice message={cities.error || routeResult?.error || ''} />
            {recommended ? <div className="transport-recommendation">
              <div className="banner success">Próxima salida compatible</div>
              <h3><BusFront size={20} /> Bus {recommended.bus_code} <span>{recommended.plate}</span></h3>
              <Rows entries={[[ 'Salida', formatDate(recommended.scheduled_at)], ['Capacidad disponible', recommended.spaces + ' espacios'], ['Destino', cityName(recommended.destination)]]} />
              <label>Elegir otra salida<select value={selectedTrip?.id ?? ''} onChange={(event) => setTrip(event.target.value)}>
                <option value="">Recomendación automática</option>{routeResult?.trips.map((route) => <option key={route.id} value={route.id}>Bus {route.bus_code} · {formatDate(route.scheduled_at)}</option>)}
              </select></label>
            </div> : <p className="banner info">{routeResult ? 'Sin salida compatible. El envío quedará pendiente de transporte.' : 'Indica el peso y las dimensiones para consultar salidas.'}</p>}
          </Section>
        </div>
        <div className="fields two">
          <Section title="Modalidad de pago" icon={<CreditCard />}>
            <div className="checks pay-options">
              <label><input type="radio" name="mode" checked={mode === 'prepago'} onChange={() => setMode('prepago')} /> Prepago</label>
              <label><input type="radio" name="mode" checked={mode === 'por_pagar'} onChange={() => setMode('por_pagar')} /> Por pagar en ventanilla</label>
            </div>
            <div className="fields two">
              <label>Importe del transporte (Bs)<input type="number" min=".01" step=".01" required value={amount} onChange={(event) => setAmount(event.target.value)} /></label>
              {mode === 'prepago' && <label>Método<select name="payment_method"><option value="efectivo">Efectivo</option><option value="transferencia">Transferencia manual</option></select></label>}
            </div>
            {mode === 'prepago' && <label className="check-line"><input type="checkbox" name="confirm_payment" /> Confirmo que el pago se recibió</label>}
          </Section>
          <Section title="Generación de guía" icon={<Barcode />}>
            <label>Número de guía<input readOnly value={saved?.guide ?? 'Se asignará al guardar'} /></label>
            <p className="banner info">Formato DESTINO-AAMMDD-CORRELATIVO</p>
            <button className="primary full" disabled={action.busy || origin === destination}><Package size={19} /> Guardar y generar QR</button>
          </Section>
        </div>
        <ErrorNotice message={action.error} />
      </form>
      <Section title="Comprobante de envío" icon={<FileText />} className="receipt-panel">
        <div className="receipt print-target">
          <img className="receipt-logo" src="/smartlocker-logo.png" alt="SmartLocker Bimodal" />
          <h3>COMPROBANTE DE ENVÍO</h3>
          <div className="receipt-guide"><span>Número de guía</span><strong>{saved?.guide ?? 'Por generar'}</strong></div>
          <Rows entries={[
            ['Destino', cityName(saved?.destination ?? destination)],
            ['Bus', saved ? saved.bus_code ?? 'Pendiente' : (selectedTrip ?? recommended)?.bus_code ?? 'Sin asignar'],
            ['Placa', saved?.plate ?? (selectedTrip ?? recommended)?.plate],
            ['Remitente', saved?.sender_name ?? (sender.full_name || '—')],
            ['Destinatario', saved?.recipient_name ?? (recipient.full_name || '—')],
            ['Modalidad de pago', paymentMode(saved?.mode ?? mode)],
            ['Importe', money(saved?.total ?? amount)],
            ...(saved ? [['Dimensiones', dimensions(saved)], ['Estado', <Status value={saved.status} />]] as [string, React.ReactNode][] : []),
          ]} />
          {saved ? <QRImage id={saved.id} /> : <div className="qr-placeholder"><Barcode /> QR al guardar</div>}
        </div>
        <div className="actions receipt-actions">
          <button type="button" className="secondary" disabled={!saved} onClick={() => window.print()}><Printer size={17} /> Imprimir</button>
          <button type="button" className="primary" disabled={!saved || action.busy} onClick={async () => {
            if (!saved) return
            const result = await action.act(() => post<{ status: string }>(`/shipments/${saved.id}/receipt-notification`, { channel: 'whatsapp' }))
            if (result) setNotice('Comprobante registrado como envío simulado.')
          }}><Send size={17} /> Enviar comprobante</button>
        </div>
        {saved && <><p className="banner success" role="status">Guía {saved.guide} registrada.</p>
          <div className="actions">
            <Link className="button secondary" to={shipmentLink(saved.guide)}>Gestionar encomienda</Link>
            <Link className="button secondary" to={'/buses?guia=' + encodeURIComponent(saved.guide)}>Ver en Buses</Link>
            <Link className="button secondary" to={'/recepcion?guia=' + encodeURIComponent(saved.guide)}>Ver en Recepción</Link>
          </div>
        </>}
        {notice && <p role="status" className="banner success">{notice}</p>}
      </Section>
    </div>
    <div className="workspace-list"><ShipmentDirectory title="Envíos registrados" target={(item) => shipmentLink(item.guide)} /></div>
  </>
}
