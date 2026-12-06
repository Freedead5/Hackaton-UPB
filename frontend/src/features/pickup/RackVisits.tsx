import { useState } from 'react'
import type { FormEvent } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { CalendarClock, MapPin } from 'lucide-react'
import { Credential, ErrorNotice, Heading, Rows, Section } from '../../components/OperationsUI'
import { formatDate, get, invalidateOperations, post, statusLabel, transportLabels, useAction, useQuery } from '../../services/operations'
import type { LockerAppointment, OperatorVisit, PickupVisit, QR } from '../../services/operations'

export function CustomerPickupCode({ guide, kind = 'rack' }: { guide: string; kind?: 'rack' | 'locker' }) {
  const action = useAction()
  const [access, setAccess] = useState<{ guide: string; code: string }>()
  const [copied, setCopied] = useState(false)
  const path = '/clientes?guia=' + encodeURIComponent(guide) + (kind === 'locker' ? '&tipo=locker' : '')
  return <div className="stack">
    <button className="secondary" type="button" disabled={action.busy} onClick={async () => {
      const endpoint = kind === 'locker' ? '/pickup/locker/access-code' : '/pickup/visits/access-code'
      const result = await action.act(() => post<{ guide: string; code: string }>(endpoint, { guide }))
      if (result) { setAccess(result); setCopied(false) }
    }}><CalendarClock size={17} /> Mostrar código para programar retiro</button>
    <ErrorNotice message={action.error} />
    {access?.guide === guide && <div className="stack">
      <label>Código privado del destinatario<input readOnly value={access.code} onFocus={(event) => event.currentTarget.select()} /></label>
      <div className="actions">
        <Link className="button secondary" to={path}>Abrir portal para esta guía</Link>
        <button className="secondary" type="button" onClick={async () => {
          try {
            await navigator.clipboard.writeText(`Guía: ${guide}\nCódigo privado: ${access.code}\nPrograma tu retiro: ${location.origin + path}`)
            setCopied(true)
          } catch {
            action.setError('Copia el código directamente desde el campo.')
          }
        }}>{copied ? 'Acceso copiado' : 'Copiar acceso para compartir'}</button>
      </div>
    </div>}
  </div>
}

export function RackVisitInbox() {
  const visits = useQuery<OperatorVisit[]>('/pickup/visits', 5000)
  const action = useAction()
  const active = visits.data ?? []
  const arrivals = active.filter((visit) => visit.arrived_at && !visit.acknowledged_at).length
  return <Section title="Citas y llegadas a ventanilla" icon={<CalendarClock />}>
    <ErrorNotice message={visits.error || action.error} />
    {arrivals > 0 && <p className="banner warning" role="status">{arrivals} {arrivals === 1 ? 'cliente en espera de preparación' : 'clientes en espera de preparación'}.</p>}
    {active.length > 0 ? <div className="table-wrap"><table>
      <thead><tr><th>Guía</th><th>Referencia</th><th>Rack</th><th>Fecha prevista</th><th>Llegada</th><th>Preparación</th></tr></thead>
      <tbody>{active.map((visit) => <tr key={visit.id}>
        <td><Link to={'/retiro?guia=' + encodeURIComponent(visit.guide)}>{visit.guide}</Link></td>
        <td>R-{String(visit.id).padStart(6, '0')}</td>
        <td><Link to={'/almacen?posicion=' + encodeURIComponent(visit.slot_code)}>{visit.slot_code}</Link></td>
        <td>{formatDate(visit.scheduled_at)}</td><td>{formatDate(visit.arrived_at)}</td>
        <td>{visit.acknowledged_at ? 'En preparación' : visit.arrived_at ?
          <button className="primary" type="button" disabled={action.busy} onClick={async () => {
            const result = await action.act(() => post('/pickup/visits/acknowledge', { guide: visit.guide }))
            if (result) invalidateOperations()
          }}>Preparar paquete</button> : 'Programada'}</td>
      </tr>)}</tbody>
    </table></div> : !visits.error && <p className="muted">{visits.data ? 'Sin citas ni llegadas activas.' : 'Consultando citas…'}</p>}
  </Section>
}

export type VerifiedPickup = { guide: string; code: string; kind: 'rack' | 'casillero';
  visit?: PickupVisit; appointment?: LockerAppointment }

export function ClientPickupPage({ verified, onClose }: { verified?: VerifiedPickup; onClose?: () => void }) {
  const [params] = useSearchParams()
  const defaultKind = params.get('tipo') === 'locker' ? 'locker' : 'rack'
  const [guide, setGuide] = useState(params.get('guia') ?? '')
  const [code, setCode] = useState('')
  const [matches, setMatches] = useState<CustomerLookup[]>([])
  const [selectedKey, setSelectedKey] = useState('')
  const selected = matches.find((item) => lookupKey(item) === selectedKey)
    ?? (matches.length === 1 ? matches[0] : undefined)
  const kind = verified ? (verified.kind === 'casillero' ? 'locker' : 'rack')
    : selected?.slot_kind === 'casillero' ? 'locker' : selected ? 'rack' : defaultKind
  const [access, setAccess] = useState<{ guide: string; code: string } | undefined>(verified)
  const [visit, setVisit] = useState<PickupVisit | undefined>(verified?.visit)
  const [appointment, setAppointment] = useState<LockerAppointment | undefined>(verified?.appointment)
  const [credential, setCredential] = useState<QR>()
  const [time, setTime] = useState('')
  const [message, setMessage] = useState('')
  const action = useAction()

  async function lookup(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const result = await action.act(() => get<{ results: CustomerLookup[] }>(
      '/customer/shipments?guide=' + encodeURIComponent(guide.trim()),
    ))
    if (!result) return
    setMatches(result.results)
    setSelectedKey(result.results.length === 1 ? lookupKey(result.results[0]) : '')
    setAccess(undefined)
    setVisit(undefined)
    setAppointment(undefined)
    setCredential(undefined)
    setMessage('')
    setCode('')
    if (!result.results.length) action.setError('No se encontró una encomienda con esa guía o referencia.')
  }

  async function authorizeActions() {
    if (!selected) return
    const credentials = { guide: selected.guide, code: code.trim() }
    if (kind === 'locker') {
      const result = await action.act(() => post<LockerAppointment>('/customer/locker/appointment', credentials))
      if (result) { setAccess(credentials); setAppointment(result); setCode('') }
    } else {
      const result = await action.act(() => post<PickupVisit>('/customer/pickup/access', credentials))
      if (result) { setAccess(credentials); setVisit(result); setCode('') }
    }
  }

  function resetLookup() {
    if (onClose) { onClose(); return }
    setMatches([])
    setSelectedKey('')
    setAccess(undefined)
    setVisit(undefined)
    setAppointment(undefined)
    setCredential(undefined)
    setMessage('')
    setTime('')
    setCode('')
    action.setError('')
  }

  return <div className="stack">
    <Heading title="Portal de retiro" icon={<MapPin />} subtitle="Programa tu visita o avisa que llegaste para que ventanilla prepare tu encomienda." />
    <Link className="button secondary" to="/autoservicio">Tengo un QR de casillero</Link>
    {!verified && !matches.length && <Section title="Consultar mi encomienda">
      <form className="stack" onSubmit={(event) => { void lookup(event) }}>
        <label>Número de guía<input value={guide} onChange={(event) => setGuide(event.target.value)} maxLength={100} required /></label>
        <p className="muted">La consulta es de solo lectura: no requiere código y no abre el casillero ni consume el QR/PIN.</p>
        <button className="primary" disabled={action.busy}>Consultar estado</button>
      </form>
    </Section>}
    {matches.length > 1 && <label>Empresa transportadora
      <select value={selectedKey} onChange={(event) => {
        setSelectedKey(event.target.value)
        setAccess(undefined)
        setVisit(undefined)
        setAppointment(undefined)
      }}>
        <option value="">Selecciona la empresa</option>
        {matches.map((item) => <option key={lookupKey(item)} value={lookupKey(item)}>
          {item.carrier_name ?? item.company_name} · guía {item.guide}
        </option>)}
      </select>
    </label>}
    {selected && <Section title="Estado de la encomienda · consulta de solo lectura">
      <Rows entries={[
        ['Empresa', selected.company_name],
        ['Transportadora', selected.carrier_name ?? '—'],
        ['Número de guía', selected.guide],
        ['Referencia de la transportadora', selected.carrier_reference ?? '—'],
        ['Estado', statusLabel(selected.status)],
        ['Modalidad', transportLabels[selected.transport_mode]],
        ['Tipo', selected.service_type === 'carga' ? 'Carga · retiro asistido' : 'Encomienda'],
        ['Almacén', selected.site_name ?? selected.site_code],
        ['Lunes a sábado', hours(selected.opening_time, selected.closing_time)],
        ['Domingos', hours(selected.sunday_opening_time, selected.sunday_closing_time)],
        ['Feriados', hours(selected.holiday_opening_time, selected.holiday_closing_time)],
      ]} />
      {kind === 'locker' && selected.appointment_status === 'expired' &&
        <p className="banner warning">La cita venció. El operador debe confirmar el retorno físico al rack antes de una nueva cita.</p>}
      <p className="muted">Esta pantalla no muestra la posición exacta ni el código de retiro. Consultar no cambia el estado de la guía.</p>
      <button className="secondary" type="button" onClick={resetLookup}>{verified ? 'Volver a mis encomiendas' : 'Consultar otra guía'}</button>
    </Section>}
    {selected && selected.status === 'disponible' && !access && <Section title="Programar o gestionar el retiro">
      <form className="stack" onSubmit={(event) => { event.preventDefault(); void authorizeActions() }}>
        <label>Código privado para habilitar acciones<input type="password" autoComplete="off" value={code}
          onChange={(event) => setCode(event.target.value)} maxLength={32} minLength={32} required /></label>
        <p className="muted">Solo se solicita para programar una cita o avisar la llegada; la consulta anterior no lo necesita.</p>
        <button className="secondary" disabled={action.busy}>Continuar con acciones de retiro</button>
      </form>
    </Section>}
    {access && kind === 'locker' && appointment ? <Section title="Cita de retiro en casillero">
      <Rows entries={[
        ['Guía', appointment.guide], ['Casillero', appointment.slot_code],
        ['Estado de la cita', appointment.status === 'requires_appointment' ? 'Sin cita · programa una hora' : appointment.status],
        ['Hora programada (Bolivia)', formatDate(appointment.scheduled_at)],
        ['QR válido hasta', formatDate(appointment.expires_at)],
        ['Ventana', '24 horas desde la hora programada'],
      ]} />
      {appointment.status === 'expired' && <p className="banner warning">La cita venció. Contacta a la empresa para que traslade el paquete al rack antes de reservar otra cita.</p>}
      {appointment.status !== 'expired' && <form className="inline-form" onSubmit={async (event) => {
        event.preventDefault()
        if (!access) return
        const result = await action.act(() => post<LockerAppointment>('/customer/locker/schedule', {
          ...access, scheduled_at: time + ':00-04:00',
        }))
        if (result) {
          setAppointment(result)
          setCredential(result.credential ?? undefined)
          setMessage('Cita registrada. La consulta no consume el QR ni libera el casillero.')
          invalidateOperations()
        }
      }}>
        <label>Fecha y hora de retiro (Bolivia)<input type="datetime-local" value={time} onChange={(event) => setTime(event.target.value)} required /></label>
        <button className="secondary" disabled={action.busy}>Programar o cambiar cita</button>
      </form>}
      {credential && <Credential credential={credential} onClose={() => setCredential(undefined)} />}
      <button className="secondary" type="button" onClick={resetLookup}>{verified ? 'Volver a mis encomiendas' : 'Consultar otra guía'}</button>
    </Section> : access && kind === 'rack' && visit ? <Section title="Retiro en ventanilla">
      <Rows entries={[
        ['Guía', visit.guide], ['Referencia para mostrar al llegar', visit.reference],
        ['Fecha prevista (hora de Bolivia)', formatDate(visit.scheduled_at)],
        ['Llegada registrada', formatDate(visit.arrived_at)],
      ]} />
      {!visit.arrived_at && <form className="inline-form" onSubmit={async (event) => {
        event.preventDefault()
        const result = await action.act(() => post<PickupVisit>('/customer/pickup/schedule', {
          ...access, scheduled_at: time + ':00-04:00',
        }))
        if (result) { setVisit(result); setMessage('Visita programada. Avisa cuando estés en la terminal.'); invalidateOperations() }
      }}>
        <label>Fecha y hora de retiro (Bolivia)<input type="datetime-local" value={time} onChange={(event) => setTime(event.target.value)} required /></label>
        <button className="secondary" disabled={action.busy}>{visit.scheduled_at ? 'Cambiar cita' : 'Programar cita'}</button>
      </form>}
      {!visit.arrived_at ? <button className="primary" type="button" disabled={action.busy} onClick={async () => {
        const result = await action.act(() => post<PickupVisit>('/customer/pickup/arrive', access))
        if (result) { setVisit(result); setMessage('Aviso de llegada enviado al panel de ventanilla.'); invalidateOperations() }
      }}><MapPin size={18} /> Ya llegué</button> : <p className="banner success">Tu llegada está registrada. Muestra la referencia en ventanilla.</p>}
      <button className="secondary" type="button" onClick={resetLookup}>{verified ? 'Volver a mis encomiendas' : 'Consultar otra guía'}</button>
    </Section> : null}
    {message && <p className="banner success" role="status">{message}</p>}
    <ErrorNotice message={action.error} />
  </div>
}

type CustomerLookup = {
  guide: string; company_id: string; company_name: string; carrier_name: string | null
  carrier_company_id: string | null
  carrier_reference: string | null; origin: string; destination: string
  transport_mode: 'terrestre' | 'aereo'; service_type: 'encomienda' | 'carga'
  status: string; site_code: string; slot_kind: 'rack' | 'casillero' | null
  appointment_status: string | null; site_name: string | null
  opening_time: string | null; closing_time: string | null; sunday_opening_time: string | null; sunday_closing_time: string | null
  holiday_opening_time: string | null; holiday_closing_time: string | null
}

const lookupKey = (item: CustomerLookup) => `${item.carrier_company_id ?? item.company_id}:${item.guide}`

const hours = (open: string | null, close: string | null) => open && close ? `${open.slice(0, 5)}–${close.slice(0, 5)}` : 'Consultar con la empresa'
