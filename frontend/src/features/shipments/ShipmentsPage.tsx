import { Brand } from '../../components/Brand'
import { useEffect, useState } from 'react'
import type { FormEvent } from 'react'
import { Link } from 'react-router-dom'
import { Barcode, Box, BusFront, CreditCard, FileText, Package, Printer, Send, UserRound } from 'lucide-react'
import { ErrorNotice, Heading, QRImage, Rows, Section, Status } from '../../components/OperationsUI'
import { TransportIdentity } from '../../components/TransportIdentity'
import { ShipmentDirectory } from '../../components/ShipmentDirectory'
import { cityOptions, transportLabels, dimensions, formatDate, invalidateOperations, money, paymentMode, post, shipmentLink, useAction, useQuery } from '../../services/operations'
import type {
  City, CorporateAccount, Person, Quote, Shipment, TransportMode, TransportOperator, Trip,
} from '../../services/operations'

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
  const company = useQuery<{ id: string }>('/company/current')
  const accounts = useQuery<CorporateAccount[]>('/corporate-accounts')
  const transportMode: TransportMode = 'terrestre'
  const carriers = useQuery<TransportOperator[]>(`/transport-operators?mode=${transportMode}`)
  const [sender, setSender] = useState(blanks)
  const [recipient, setRecipient] = useState(blanks)
  const [draft, setDraft] = useState<Draft>(empty)
  const [origin, setOrigin] = useState('LPZ')
  const [destination, setDestination] = useState('SCZ')
  const [trip, setTrip] = useState('')
  const [mode, setMode] = useState<'prepago' | 'por_pagar' | 'cuenta_corporativa'>('prepago')
  const [carrierCompanyId, setCarrierCompanyId] = useState('')
  const [serviceType, setServiceType] = useState<'encomienda' | 'carga'>('encomienda')
  const [isMoving, setIsMoving] = useState(false)
  const [canRotate, setCanRotate] = useState(false)
  const [carrierReference, setCarrierReference] = useState('')
  const [saved, setSaved] = useState<Shipment>()
  const [notice, setNotice] = useState('')
  const [routes, setRoutes] = useState<{ key: string; trips: Trip[]; quotes?: Quote[]; error?: string }>()
  const action = useAction()
  const packageDimensions = [Number(draft.width_cm), Number(draft.height_cm), Number(draft.depth_cm)]
  const lockerLimits = [[48, 18, 58, 10], [48, 38, 58, 15], [48, 58, 58, 25]]
  const orientations = canRotate ? [
    packageDimensions, [packageDimensions[0], packageDimensions[2], packageDimensions[1]],
    [packageDimensions[1], packageDimensions[0], packageDimensions[2]],
    [packageDimensions[1], packageDimensions[2], packageDimensions[0]],
    [packageDimensions[2], packageDimensions[0], packageDimensions[1]],
    [packageDimensions[2], packageDimensions[1], packageDimensions[0]],
  ] : [packageDimensions]
  const lockerCompatible = Number(draft.weight_kg) > 0 && lockerLimits.some(([width, height, depth, weight]) =>
    Number(draft.weight_kg) <= weight && orientations.some((axes) =>
      axes[0] <= width && axes[1] <= height && axes[2] <= depth))
  const cargo = serviceType === 'carga' || Number(draft.weight_kg) >= 30 || isMoving
    || (packageDimensions.every((dimension) => dimension > 0) && !lockerCompatible)
  const queryKey = JSON.stringify({
    origin, destination, transport_mode: transportMode, carrier_company_id: carrierCompanyId,
    width_cm: Number(draft.width_cm), height_cm: Number(draft.height_cm),
    depth_cm: Number(draft.depth_cm), weight_kg: Number(draft.weight_kg),
    service_type: cargo ? 'carga' : serviceType, is_moving: isMoving, can_rotate: canRotate,
  })
  const routeResult = routes?.key === queryKey ? routes : undefined
  const quote = routeResult?.quotes?.find((item) => item.transport_mode === transportMode)
  const recommended = routeResult?.trips[0]
  const selectedTrip = routeResult?.trips.find((route) => String(route.id) === trip)
  const cityName = (code: string) => cities.data?.find((city) => city.code === code)?.name ?? code

  useEffect(() => {
    if (!carriers.data) return
    if (!carriers.data.some((item) => item.id === carrierCompanyId)) {
      const current = carriers.data.find((item) => item.id === company.data?.id)
      setCarrierCompanyId((current ?? carriers.data[0])?.id ?? '')
    }
  }, [carriers.data, carrierCompanyId, company.data?.id])

  useEffect(() => {
    const data = JSON.parse(queryKey)
    if (data.origin === data.destination || physical.some(([key]) => !data[key])) return
    if (!data.carrier_company_id) return
    let active = true
    const wait = window.setTimeout(() => {
      Promise.all([
        post<{ recommended: Trip | null; alternatives: Trip[] }>('/departures/recommend', data),
        post<Quote>('/quotes', { ...data, transport_mode: transportMode }),
      ] as const).then(([{ recommended, alternatives }, ...quotes]) => {
        if (active) setRoutes({ key: queryKey, trips: recommended ? [recommended, ...alternatives] : [], quotes })
      }).catch((error: Error) => { if (active) setRoutes({ key: queryKey, trips: [], error: error.message }) })
    }, 220)
    return () => { active = false; window.clearTimeout(wait) }
  }, [queryKey])

  async function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (!quote) return
    setNotice('')
    const data = new FormData(event.currentTarget)
    const shipment = await action.act(() => post<Shipment>('/shipments', {
      ...JSON.parse(queryKey), sender, recipient, mode, expected_quote: quote.total,
      service_type: cargo ? 'carga' : serviceType,
      is_moving: isMoving,
      carrier_reference: carrierReference.trim() || null,
      corporate_account_code: mode === 'cuenta_corporativa' ? data.get('corporate_account_code') : null,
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
    <Heading title="Registro de encomiendas y carga" subtitle="Clasifica el servicio y vincula la guía a una salida existente, disponible y autorizada." />
    <div className="shipment-layout">
      <form className="shipment-form" onSubmit={save}>
        <div className="fields two"><PersonFields title="Datos del remitente" person={sender} setPerson={setSender} /><PersonFields title="Datos del destinatario" person={recipient} setPerson={setRecipient} /></div>
        <div className="fields two">
          <Section title="Datos de la encomienda o carga" icon={<Box />}>
            <div className="package-form">
              <div><div className="fields dimensions">{physical.map(([key, label]) => <label key={key}>{label} <em>*</em>
                <input type="number" required min=".01" max={key === 'weight_kg' ? undefined : 5000} step="any" value={draft[key]} onChange={(event) => setDraft({ ...draft, [key]: event.target.value })} />
              </label>)}<label>Piezas<input name="pieces" type="number" required min="1" max="100" defaultValue={1} /></label></div>
              <label>Descripción del contenido <em>*</em><textarea name="description" required maxLength={500} rows={2} /></label></div>
              <div className="box-preview"><div className="box-model"><span /></div><p>{draft.width_cm || '—'} × {draft.height_cm || '—'} × {draft.depth_cm || '—'} cm</p><small>{draft.weight_kg || '—'} kg</small></div>
            </div>
            <div className="checks">
              <label><input type="checkbox" name="fragile" /> Contenido frágil</label>
              <label><input type="checkbox" name="special_conditions" /> Condiciones especiales</label>
              <label><input type="checkbox" name="authorized" /> Autorizar retiro mediante autoservicio</label>
              <label><input type="checkbox" name="can_rotate" checked={canRotate}
                onChange={(event) => setCanRotate(event.target.checked)} /> Permitir rotación durante el almacenamiento</label>
              <label>Tipo de servicio<select value={serviceType} onChange={(event) => setServiceType(event.target.value as 'encomienda' | 'carga')}>
                <option value="encomienda">Encomienda · sobres y paquetes livianos/medianos</option>
                <option value="carga">Carga · mudanza, bulto grande o pesado</option>
              </select></label>
              <label><input type="checkbox" name="is_moving" checked={isMoving} onChange={(event) => setIsMoving(event.target.checked)} /> Es mudanza (siempre manejo asistido)</label>
              {cargo && <p className="banner info">Carga: desde 30 kg, mudanzas o bultos incompatibles con locker. No usa casillero; se asigna a un rack existente y se retira por ventanilla con asistencia. La capacidad del rack depende de la posición configurada.</p>}
            </div>
          </Section>
          <Section title="Destino y asignación de transporte" icon={<BusFront />}>
            <div className="fields two">
              <label>Origen<select value={origin} onChange={(event) => { setOrigin(event.target.value); setTrip('') }}><optgroup label="Capitales">{cityOptions(cities.data).map((city) => <option key={city.code} value={city.code}>{city.name}</option>)}</optgroup><optgroup label="Provincias de Santa Cruz">{cityOptions(cities.data, true).map((city) => <option key={city.code} value={city.code}>{city.name}</option>)}</optgroup></select></label>
              <label>Destino <em>*</em><select value={destination} onChange={(event) => { setDestination(event.target.value); setTrip('') }}><optgroup label="Capitales">{cityOptions(cities.data).map((city) => <option key={city.code} value={city.code}>{city.name}</option>)}</optgroup><optgroup label="Provincias de Santa Cruz">{cityOptions(cities.data, true).map((city) => <option key={city.code} value={city.code}>{city.name}</option>)}</optgroup></select></label>
            </div>
            <p className="badge">Modalidad terrestre</p>
            <label>Empresa transportadora<select value={carrierCompanyId} onChange={(event) => {
              setCarrierCompanyId(event.target.value); setTrip('')
            }} required>
              <option value="">Selecciona una empresa</option>{carriers.data?.map((item) =>
                <option value={item.id} key={item.id}>{item.name}</option>)}
            </select></label>
            <TransportIdentity mode={transportMode} operator={carriers.data?.find((item) => item.id === carrierCompanyId)} />
            <label>Guía o referencia externa de la transportadora<input maxLength={100} value={carrierReference}
              onChange={(event) => setCarrierReference(event.target.value)} placeholder="Opcional · se buscará dentro de esta empresa" /></label>
            <ErrorNotice message={carriers.error || accounts.error} />
            <p className="banner info">{destination === 'SCZ' ? 'Retiro en el almacén piloto de Santa Cruz de la Sierra, Terminal Bimodal.' : 'Este destino se puede registrar para transporte. El almacén piloto atiende Santa Cruz de la Sierra.'}</p>
            {origin === 'LPZ' && destination === 'SCZ' && <p className="muted">
              El horario publicado no confirma disponibilidad de carga. Confirma la programación y la capacidad con el operador.
            </p>}
            <ErrorNotice message={cities.error || routeResult?.error || ''} />
            {recommended ? <div className="transport-recommendation">
              <div className="banner success">Próxima salida compatible</div>
              <h3><BusFront size={20} /> {recommended.carrier_name} · {recommended.external_reference ?? recommended.bus_code}</h3>
              <Rows entries={[[ 'Salida (Bolivia)', formatDate(recommended.scheduled_at)], ['Capacidad disponible', recommended.spaces + ' espacios'], ['Destino', cityName(recommended.destination)], ['Fuente', recommended.source_kind === 'demo' ? 'DEMO · FICTICIO' : recommended.source_kind === 'registered' ? 'Registro interno' : 'Histórico'], ['Actualizado', formatDate(recommended.source_updated_at ?? recommended.last_updated_at)]]} />
              <label>Elegir otra salida<select value={selectedTrip?.id ?? ''} onChange={(event) => setTrip(event.target.value)}>
                <option value="">Recomendación automática</option>{routeResult?.trips.map((route) => <option key={route.id} value={route.id}>Bus {route.bus_code} · {formatDate(route.scheduled_at)}</option>)}
              </select></label>
            </div> : <p className="banner info">{routeResult ? 'Sin salida compatible. El envío quedará pendiente de transporte.' : 'Indica el peso y las dimensiones para consultar salidas.'}</p>}
          </Section>
        </div>
        <div className="fields two">
          <Section title="Modalidad de pago" icon={<CreditCard />}>
            <div className="checks pay-options">
              <label><input type="radio" name="mode" checked={mode === 'prepago'} onChange={() => setMode('prepago')} /> Pago en origen</label>
              <label><input type="radio" name="mode" checked={mode === 'por_pagar'} onChange={() => setMode('por_pagar')} /> Pago en destino</label>
              <label><input type="radio" name="mode" checked={mode === 'cuenta_corporativa'} onChange={() => setMode('cuenta_corporativa')} /> Cuenta corporativa</label>
            </div>
            {mode === 'cuenta_corporativa' && <label>Cuenta empresarial<select name="corporate_account_code" required defaultValue="">
              <option value="">Selecciona una cuenta activa</option>{accounts.data?.filter((item) => item.active).map((item) =>
                <option value={item.code} key={item.code}>{item.name}</option>)}
            </select></label>}
            <div className="fields two">
              <label>Importe del transporte (Bs)<input readOnly value={quote?.total ?? ''} placeholder="Completa la ruta y el peso" /></label>
              {mode === 'prepago' && <label>Método<select name="payment_method"><option value="efectivo">Efectivo</option><option value="transferencia">Transferencia manual</option></select></label>}
            </div>
            {quote && <Rows entries={[
              ...((routeResult?.quotes ?? []).map((item) => [transportLabels[item.transport_mode] + ' · ' + item.source, money(item.total)] as [string, string])),
              ['Operador de referencia', quote.operator],
              ['Peso real', quote.weight_kg + ' kg'],
              ['Peso facturable', quote.billable_kg + ' kg'],
              ...(quote.volumetric_kg ? [['Peso volumétrico', quote.volumetric_kg + ' kg'] as [string, string]] : []),
              ['Cálculo', money(quote.base_amount) + ' base + ' + money(quote.per_kg) + '/kg'],
              ['Mínimo', money(quote.minimum)],
            ]} />}
            {mode === 'prepago' && <label className="check-line"><input type="checkbox" name="confirm_payment" /> Confirmo que el pago se recibió en origen</label>}
            {mode === 'cuenta_corporativa' && <p className="muted">El saldo queda asociado al acuerdo corporativo del operador. La aptitud para retiro autónomo depende de la cuenta autorizada.</p>}
          </Section>
          <Section title="Generación de guía" icon={<Barcode />}>
            <label>Número de guía<input readOnly value={saved?.guide ?? 'Se asignará al guardar'} /></label>
            <p className="banner info">Formato DESTINO-AAMMDD-CORRELATIVO</p>
            <button className="primary full" disabled={action.busy || !quote}><Package size={19} /> Guardar y generar QR</button>
          </Section>
        </div>
        <ErrorNotice message={action.error} />
      </form>
      <Section title="Comprobante de envío" icon={<FileText />} className="receipt-panel">
        <div className="receipt print-target">
          <Brand className="receipt-logo" />
          <h3>COMPROBANTE DE ENVÍO</h3>
          <div className="receipt-guide"><span>Número de guía</span><strong>{saved?.guide ?? 'Por generar'}</strong></div>
          <Rows entries={[
            ['Destino', cityName(saved?.destination ?? destination)],
            ['Transporte', transportLabels[saved?.transport_mode ?? transportMode]],
            ['Tipo de servicio', saved?.service_type ?? (cargo ? 'carga' : serviceType)],
            ['Transportadora', saved?.carrier_name ?? carriers.data?.find((item) => item.id === carrierCompanyId)?.name ?? '—'],
            ['Referencia de guía externa', (saved?.carrier_reference ?? carrierReference) || '—'],
            ['Salida', saved ? saved.bus_code ?? 'Pendiente' : (selectedTrip ?? recommended)?.bus_code ?? 'Sin asignar'],
            ['Placa', saved?.plate ?? (selectedTrip ?? recommended)?.plate],
            ['Remitente', saved?.sender_name ?? (sender.full_name || '—')],
            ['Destinatario', saved?.recipient_name ?? (recipient.full_name || '—')],
            ['Modalidad de pago', paymentMode(saved?.mode ?? mode)],
            ['Importe', saved ? money(saved.total) : quote ? money(quote.total) : '—'],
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
            <Link className="button secondary" to={'/buses?guia=' + encodeURIComponent(saved.guide)}>Ver en Transportes</Link>
            <Link className="button secondary" to={'/recepcion?guia=' + encodeURIComponent(saved.guide)}>Ver en Recepción</Link>
            <Link className="button secondary" to={'/clientes?guia=' + encodeURIComponent(saved.guide)}>Consultar en portal de retiro</Link>
          </div>
        </>}
        {notice && <p role="status" className="banner success">{notice}</p>}
      </Section>
    </div>
    <div className="workspace-list"><ShipmentDirectory title="Envíos registrados" target={(item) => shipmentLink(item.guide)} /></div>
  </>
}
