import { useState } from 'react'
import { Bell, Clock3, MapPin, RefreshCw, Send, TriangleAlert } from 'lucide-react'
import { Link } from 'react-router-dom'
import { ErrorNotice, Heading, Rows, Section, Status } from '../../components/OperationsUI'
import { RackVisitInbox } from '../pickup/RackVisits'
import { formatDate, invalidateOperations, money, paymentMode, post, useAction, useQuery } from '../../services/operations'
import type { Alert, Notice, User } from '../../services/operations'

const tabs = ['Todas', 'Pendientes', 'Más de 3 días', 'Notificadas', 'Resueltas'] as const
type Tab = typeof tabs[number]
const matches = (alert: Alert, tab: Tab) => {
  if (tab === 'Pendientes') return !alert.resolved_at && !alert.last_notification
  if (tab === 'Notificadas') return Boolean(alert.last_notification)
  if (tab === 'Resueltas') return Boolean(alert.resolved_at)
  if (tab === 'Más de 3 días') return alert.kind === 'retiro_72h' && !alert.resolved_at && Number(alert.age_hours) > 72
  return true
}
const age = (alert: Alert) => alert.age_hours == null ? '—' : `${Math.floor(Number(alert.age_hours) / 24)} días (${Math.floor(Number(alert.age_hours))} h)`
const kindLabel: Record<string, string> = { retiro_72h: 'Más de 72 horas', cita_casillero_vencida: 'Cita de casillero vencida',
  incidencia_falla_puerta: 'Falla de puerta', incidencia_discrepancia_ubicacion: 'Discrepancia de ubicación', incidencia_otro: 'Incidencia' }

export function AlertsPage({ user }: { user: User }) {
  const result = useQuery<Alert[]>('/alerts', 9000)
  const [tab, setTab] = useState<Tab>('Pendientes')
  const [filter, setFilter] = useState('')
  const [payment, setPayment] = useState('')
  const [limit, setLimit] = useState('0')
  const [picked, setPicked] = useState<number>()
  const [channel, setChannel] = useState('sms')
  const [notice, setNotice] = useState('')
  const action = useAction()
  const alerts = result.data ?? []
  const rows = alerts.filter((item) => matches(item, tab)
    && (!payment || payment === item.mode)
    && (!Number(limit) || Date.now() - Date.parse(item.created_at) <= Number(limit) * 86_400_000)
    && [item.guide, item.recipient, item.slot_code].some((value) => value?.toLowerCase().includes(filter.toLowerCase())))
  const item = rows.find((entry) => entry.id === picked) ?? rows[0]
  const history = useQuery<Notice[]>(item ? '/notifications/history?guide=' + encodeURIComponent(item.guide) : null)

  return <>
    <Heading title="Alertas y notificaciones" icon={<TriangleAlert />} subtitle="Seguimiento de encomiendas con permanencia prolongada en el almacén." />
    {user.role !== 'envios' && <div className="workspace-list"><RackVisitInbox /></div>}
    <div className="route-grid alerts-layout">
      <div className="stack">
        <p className="banner warning"><TriangleAlert size={19} /> Alerta automática después de <strong>72 horas</strong> desde que la encomienda quedó disponible para retiro.</p>
        <div className="tabs">{tabs.map((label) => <button key={label} type="button" className={tab === label ? 'primary' : 'secondary'} onClick={() => setTab(label)}>
          {label} ({alerts.filter((entry) => matches(entry, label)).length})
        </button>)}</div>
        <div className="panel filter-row">
          <select aria-label="Rango de fecha" value={limit} onChange={(event) => setLimit(event.target.value)}><option value="0">Todas las fechas</option><option value="7">Últimos 7 días</option><option value="30">Últimos 30 días</option></select>
          <select aria-label="Modalidad de pago" value={payment} onChange={(event) => setPayment(event.target.value)}><option value="">Cualquier pago</option><option value="prepago">Prepago</option><option value="por_pagar">Por pagar</option></select>
          <input aria-label="Buscar alertas" placeholder="Buscar por guía, destinatario o ubicación" value={filter} onChange={(event) => setFilter(event.target.value)} />
          {user.role === 'admin' && <button type="button" className="secondary" disabled={action.busy} onClick={async () => {
            const checked = await action.act(() => post<{ created: Alert[] }>('/alerts/check'))
            if (checked) { setNotice(`Revisión completada. Alertas nuevas: ${checked.created.length}.`); invalidateOperations() }
          }}><RefreshCw size={16} /> Revisar antigüedad</button>}
        </div>
        <ErrorNotice message={action.error || result.error} />
        {notice && <p role="status" className="banner success">{notice}</p>}
        <div className="panel table-wrap"><table><thead><tr>{['N.º de guía', 'Tipo de alerta', 'Ubicación', 'Destinatario', 'Celular', 'Pago', 'Permanencia', 'Última notificación', 'Estado'].map((key) => <th key={key}>{key}</th>)}</tr></thead>
          <tbody>{rows.map((entry) => <tr key={entry.id} className={item?.id === entry.id ? 'selected' : ''}>
            <td><button type="button" className="table-guide" onClick={() => { setPicked(entry.id); setNotice('') }}>{entry.guide}</button></td>
            <td>{kindLabel[entry.kind] ?? entry.kind}</td><td>{entry.slot_code ?? '—'}</td><td>{entry.recipient ?? '—'}</td><td>{entry.phone ?? '—'}</td>
            <td>{paymentMode(entry.mode)}</td><td><strong>{age(entry)}</strong></td><td>{formatDate(entry.last_notification)}</td>
            <td>{entry.resolved_at ? <Status value="resuelta" /> : entry.last_notification ? <Status value="notificada" /> :
              <span className={'status ' + (entry.kind !== 'retiro_72h' || Number(entry.age_hours) >= 120 ? 'red' : 'amber')}>{entry.kind !== 'retiro_72h' ? 'Por atender' : Number(entry.age_hours) >= 120 ? 'Crítica' : 'Advertencia'}</span>}</td>
          </tr>)}</tbody></table>{rows.length === 0 && <p className="empty-state">Sin alertas para estos filtros.</p>}</div>
        <p className="muted">Mostrando {rows.length} de {alerts.length} alertas</p>
      </div>
      <Section title="Detalle de alerta" icon={<Bell />}>
        {item ? <><h3>{item.guide}</h3><Rows entries={[
          ['Tipo', kindLabel[item.kind] ?? item.kind],
          ['Ubicación', item.slot_code], ['Destinatario', item.recipient], ['Celular', item.phone],
          ['Pago', paymentMode(item.mode) + ' · ' + money(item.total)], ['Disponible desde', formatDate(item.available_at)],
          ['Tiempo de permanencia', age(item)],
        ]} />
          {item.kind === 'retiro_72h' && <><h3>Vista previa de notificación</h3><p className="banner success">Tu encomienda {item.guide} lleva más de 72 horas disponible para retiro.</p></>}
          {!item.resolved_at && item.kind === 'retiro_72h' && user.role !== 'envios' && <form className="inline-form" onSubmit={async (event) => {
            event.preventDefault()
            const sent = await action.act(() => post<Notice>(`/alerts/${item.id}/notify`, { channel }))
            if (sent) { setNotice('Aviso registrado como envío simulado.'); invalidateOperations(); history.refresh() }
          }}>
            <label>Canal<select value={channel} onChange={(event) => setChannel(event.target.value)}><option value="sms">SMS simulado</option><option value="whatsapp">WhatsApp simulado</option></select></label>
            <button className="primary" disabled={action.busy}><Send size={16} /> Notificar destinatario</button>
          </form>}
          {!item.resolved_at && item.kind.startsWith('incidencia_') && user.role !== 'envios' && <button className="secondary" type="button" disabled={action.busy} onClick={async () => {
            if (await action.act(() => post(`/alerts/${item.id}/resolve-incident`))) { setNotice('Incidencia resuelta.'); invalidateOperations() }
          }}>Resolver incidencia</button>}
          {item.kind !== 'retiro_72h' && item.slot_code && <Link className="button secondary" to={'/almacen?posicion=' + encodeURIComponent(item.slot_code)}>Ver posición y movimientos</Link>}
          <h3><Clock3 size={17} /> Historial de notificaciones</h3>
          {history.data?.length ? <ol className="timeline">{history.data.map((entry) => <li key={entry.id}>
            <span>{formatDate(entry.sent_at ?? entry.created_at)} · {entry.channel}</span><Status value={entry.status} />
          </li>)}</ol> : <p className="muted">Sin notificaciones.</p>}
          <Link className="button secondary" to={`/recepcion?guia=${encodeURIComponent(item.guide)}`}><MapPin size={16} /> Consultar encomienda</Link>
        </> : <p className="muted">Selecciona una alerta para consultar sus datos.</p>}
      </Section>
    </div>
  </>
}
