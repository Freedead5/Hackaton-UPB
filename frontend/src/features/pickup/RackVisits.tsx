import { useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { CalendarClock, MapPin } from 'lucide-react'
import { ErrorNotice, Heading, Rows, Section } from '../../components/OperationsUI'
import { formatDate, invalidateOperations, post, useAction, useQuery } from '../../services/operations'
import type { OperatorVisit, PickupVisit } from '../../services/operations'

export function CustomerPickupCode({ guide }: { guide: string }) {
  const action = useAction()
  const [access, setAccess] = useState<{ guide: string; code: string }>()
  const [copied, setCopied] = useState(false)
  const path = '/clientes?guia=' + encodeURIComponent(guide)
  return <div className="stack">
    <button className="secondary" type="button" disabled={action.busy} onClick={async () => {
      const result = await action.act(() => post<{ guide: string; code: string }>('/pickup/visits/access-code', { guide }))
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

export function ClientPickupPage() {
  const [params] = useSearchParams()
  const [guide, setGuide] = useState(params.get('guia') ?? '')
  const [code, setCode] = useState('')
  const [access, setAccess] = useState<{ guide: string; code: string }>()
  const [visit, setVisit] = useState<PickupVisit>()
  const [time, setTime] = useState('')
  const [message, setMessage] = useState('')
  const action = useAction()

  return <div className="stack">
    <Heading title="Portal de retiro" icon={<MapPin />} subtitle="Programa tu visita o avisa que llegaste para que ventanilla prepare tu encomienda." />
    <Link className="button secondary" to="/autoservicio">Tengo un QR de casillero</Link>
    {!access || !visit ? <Section title="Consultar mi encomienda">
      <form className="stack" onSubmit={async (event) => {
        event.preventDefault()
        const credentials = { guide: guide.trim().toUpperCase(), code: code.trim() }
        const result = await action.act(() => post<PickupVisit>('/customer/pickup/access', credentials))
        if (result) { setAccess(credentials); setVisit(result); setCode('') }
      }}>
        <label>Número de guía<input value={guide} onChange={(event) => setGuide(event.target.value)} maxLength={60} required /></label>
        <label>Código privado de retiro<input type="password" autoComplete="off" value={code} onChange={(event) => setCode(event.target.value)} maxLength={32} minLength={32} required /></label>
        <p className="muted">Solicita el código privado al operador de la empresa.</p>
        <button className="primary" disabled={action.busy}>Consultar</button>
      </form>
    </Section> : <Section title="Retiro en ventanilla">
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
      <button className="secondary" type="button" onClick={() => {
        setAccess(undefined); setVisit(undefined); setMessage(''); setTime(''); action.setError('')
      }}>Consultar otra guía</button>
    </Section>}
    {message && <p className="banner success" role="status">{message}</p>}
    <ErrorNotice message={action.error} />
  </div>
}
