import { useState } from 'react'
import { BarChart3 } from 'lucide-react'
import { Link } from 'react-router-dom'
import { ErrorNotice, Heading, Rows, Section, Status } from '../../components/OperationsUI'
import { money, shipmentLink, useQuery } from '../../services/operations'
import type { Bus, City, User } from '../../services/operations'

type Hours = { hour: number; buses: number; parcels: number; waiting: number }
type Timings = { pickup_mode: string; delivered: number; wait_sample: number; delivery_sample: number;
  wait_p50: number | null; wait_p90: number | null; delivery_p50: number | null; delivery_p90: number | null;
  delivery_mean: number | null }
type Dashboard = { start: string; end: string; target_minutes: number;
  overview: { sample: number; queue: number; pending_payments: number; visits_observed: number; first_success: number;
    availability_observed: number; availability_on_target: number; unload_minutes: number | null; unload_sample: number;
    search_minutes: number | null; search_sample: number; cycle_minutes: number | null; cycle_sample: number; incidents: number };
  timings: Timings[]; hourly: Hours[];
  shipments: { guide: string; status: string; origin: string; destination: string; site_code: string;
    bus_code: string | null; slot_code: string | null; balance: number }[];
  stock: Record<string, { available: number; occupied: number; total: number; pending_release: number }>;
  evidence?: { location_matches: number; location_counts: number; no_space_events: number };
  rejections?: { size: string; attempts: number }[];
  appointments?: { sample: number; fulfilled: number; expired: number; blocked_hours: number } }

const sizes: Record<string, string> = { pequeno: 'SL-S', mediano: 'SL-M', grande: 'SL-L' }
const mode = (value: string) => value === 'autonomo' ? 'Casillero' : 'Ventanilla'
const decimal = (value: number | null, unit = '') => value === null ? 'Sin datos' : `${Number(value).toFixed(1)}${unit}`
const ratio = (value: number, total: number) => total ? `${(100 * value / total).toFixed(1)} % (${value}/${total})` : 'Sin datos (0 observaciones)'

export function DashboardPage({ user }: { user: User }) {
  const [filters, setFilters] = useState('')
  const [view, setView] = useState('operativo')
  const query = useQuery<Dashboard>('/dashboard' + filters, 15000)
  const sites = useQuery<{ code: string; label: string }[]>('/sites')
  const cities = useQuery<City[]>('/destinations')
  const buses = useQuery<Bus[]>('/buses')
  const dashboard = query.data
  return <div className="stack">
    <Heading title="Tablero de operación" icon={<BarChart3 />} />
    <Section title="Filtros">
      <form className="stack" onSubmit={(event) => {
        event.preventDefault()
        const params = new URLSearchParams()
        new FormData(event.currentTarget).forEach((value, name) => { if (value) params.set(name, String(value)) })
        setFilters('?' + params.toString())
      }}>
        <div className="fields two">
          <label>Sede<select name="site"><option value="">Sedes asignadas</option>{sites.data?.filter((site) => user.role === 'admin' || site.code === user.site_code)
            .map((site) => <option key={site.code} value={site.code}>{site.label}</option>)}</select></label>
          <label>Bus<select name="bus"><option value="">Todos</option>{buses.data?.map((bus) => <option key={bus.id} value={bus.code}>{bus.code}</option>)}</select></label>
          <label>Desde (Bolivia)<input name="start" type="date" /></label><label>Hasta (Bolivia)<input name="end" type="date" /></label>
          {(['origin', 'destination'] as const).map((field) => <label key={field}>{field === 'origin' ? 'Origen' : 'Destino'}
            <select name={field}><option value="">Todos</option>{cities.data?.map((city) => <option key={city.code} value={city.code}>{city.name}</option>)}</select></label>)}
          <label>Turno<select name="shift"><option value="todos">Todos</option><option value="manana">Mañana</option><option value="tarde">Tarde</option></select></label>
          {user.role === 'admin' && <label>Objetivo desde arribo (min)<input name="target_minutes" type="number" defaultValue="60" min="1" max="1440" /></label>}
        </div>
        <button className="primary">Aplicar filtros</button>
      </form>
    </Section>
    <ErrorNotice message={query.error || sites.error} />
    {dashboard && <>
      <p className="muted">{dashboard.start} a {dashboard.end} · {dashboard.overview.sample} guías en el período · hora de Bolivia</p>
      {user.role === 'admin' && <div className="actions">
        <button type="button" className={view === 'operativo' ? 'primary' : 'secondary'} onClick={() => setView('operativo')}>Operativo</button>
        <button type="button" className={view === 'gerencial' ? 'primary' : 'secondary'} onClick={() => setView('gerencial')}>Gerencial</button>
      </div>}
      {view === 'operativo' ? <>
        <div className="fields two">
          <Section title="Retiros en primera visita"><strong>{ratio(dashboard.overview.first_success, dashboard.overview.visits_observed)}</strong></Section>
          <Section title="Tiempo de retiro por modalidad">{dashboard.timings.length ? <Rows entries={dashboard.timings.map((row) =>
            [mode(row.pickup_mode), `${decimal(row.delivery_mean, ' min')} · n=${row.delivery_sample}`])} /> : 'Sin datos'}</Section>
          <Section title="Esperando ubicación"><strong>{dashboard.overview.queue}</strong> <Link to="/almacen">Abrir cola de almacén</Link></Section>
          <Section title="Espacios disponibles por tamaño"><p className="muted">Inventario actual de la sede</p><Rows entries={Object.entries(dashboard.stock).map(([size, stock]) =>
            [sizes[size] ?? size, stock.total ? `${stock.available}/${stock.total}` : 'Sin datos'])} /></Section>
        </div>
        <div className="actions"><Link className="button secondary" to="/">Bandeja de guías</Link><Link className="button secondary" to="/almacen">Mapa y posiciones</Link>
          <Link className="button secondary" to="/retiro">Retiros y pagos ({dashboard.overview.pending_payments})</Link>
          <Link className="button secondary" to="/alertas">Alertas e incidencias</Link></div>
        <Hourly rows={dashboard.hourly} />
        <Section title="Bandeja de guías filtradas">
          <p className="muted">{dashboard.shipments.length} de {dashboard.overview.sample} guías · actividad más reciente</p>
          <div className="table-wrap"><table><thead><tr>{['Guía', 'Estado', 'Ruta', 'Bus', 'Posición', 'Saldo'].map((label) => <th key={label}>{label}</th>)}</tr></thead>
            <tbody>{dashboard.shipments.map((row) => <tr key={row.guide}>
              <td><Link to={shipmentLink(row.guide)}>{row.guide}</Link></td><td><Status value={row.status} /></td>
              <td>{row.origin} → {row.destination}</td><td>{row.bus_code ?? '—'}</td><td>{row.slot_code ?? '—'}</td><td>{money(row.balance)}</td>
            </tr>)}</tbody></table></div>
        </Section>
      </> : <>
        <div className="fields two">
          <Section title="Calidad y tiempos de operación"><Rows entries={[
            ['Primera visita exitosa', ratio(dashboard.overview.first_success, dashboard.overview.visits_observed)],
            [`Disponible en ≤ ${dashboard.target_minutes} min desde arribo`, ratio(dashboard.overview.availability_on_target, dashboard.overview.availability_observed)],
            ['Recepción de pieza a disponibilidad', `${decimal(dashboard.overview.unload_minutes, ' min')} · n=${dashboard.overview.unload_sample}`],
            ['Inicio de atención a hallazgo', `${decimal(dashboard.overview.search_minutes, ' min')} · n=${dashboard.overview.search_sample}`],
            ['Inicio de atención a entrega', `${decimal(dashboard.overview.cycle_minutes, ' min')} · n=${dashboard.overview.cycle_sample}`],
            ['Exactitud en conteo físico', ratio(dashboard.evidence?.location_matches ?? 0, dashboard.evidence?.location_counts ?? 0)],
            ['Ingresos a cola por falta de espacio', dashboard.evidence?.no_space_events ?? 'Sin datos'],
            ...((dashboard.rejections ?? []).map((row): [string, number] => [`Sin espacio · ${sizes[row.size] ?? row.size}`, row.attempts])),
            ['Incidencias registradas', dashboard.overview.incidents],
          ]} /></Section>
          <Section title="Citas y ocupación"><Rows entries={[
            ['Citas cumplidas', ratio(dashboard.appointments?.fulfilled ?? 0, dashboard.appointments?.sample ?? 0)],
            ['Citas vencidas', ratio(dashboard.appointments?.expired ?? 0, dashboard.appointments?.sample ?? 0)],
            ['Horas de bloqueo tras vencimiento', dashboard.appointments?.sample ? decimal(dashboard.appointments.blocked_hours, ' h') : 'Sin datos'],
            ...Object.entries(dashboard.stock).map(([size, stock]): [string, string] => [`Ocupación actual ${sizes[size] ?? size}`,
              `${ratio(stock.occupied, stock.total)} · ${stock.pending_release} pendientes de liberar`]),
          ]} /></Section>
        </div>
        <Section title="Mediana y P90 por modalidad"><div className="table-wrap"><table><thead><tr>
          {['Modalidad', 'Espera mediana', 'Espera P90', 'Entrega mediana', 'Entrega P90'].map((label) => <th key={label}>{label}</th>)}
        </tr></thead><tbody>{dashboard.timings.map((row) => <tr key={row.pickup_mode}>
          <td>{mode(row.pickup_mode)}</td><td>{decimal(row.wait_p50, ' min')} · n={row.wait_sample}</td><td>{decimal(row.wait_p90, ' min')} · n={row.wait_sample}</td>
          <td>{decimal(row.delivery_p50, ' min')} · n={row.delivery_sample}</td><td>{decimal(row.delivery_p90, ' min')} · n={row.delivery_sample}</td>
        </tr>)}</tbody></table></div>{!dashboard.timings.length && <p className="muted">Sin datos</p>}</Section>
        <Costs />
      </>}
    </>}
  </div>
}

const series = [['buses', 'Buses que llegaron'], ['parcels', 'Piezas recibidas'], ['waiting', 'Clientes aún en espera por hora de llegada']] as const
function Hourly({ rows }: { rows: Hours[] }) {
  const maximum = Math.max(1, ...rows.flatMap((row) => series.map(([key]) => row[key])))
  return <Section title="Actividad por hora (Bolivia)">
    <ul className="chart-key">{series.map(([key, label]) => <li className={key} key={key}>{label}</li>)}</ul>
    <div className="hourly-scroll"><div className="hourly-chart" role="img" aria-label="Gráfico horario. Valores exactos en la tabla siguiente.">
      {rows.map((row) => <div key={row.hour} className="hourly-group"><div className="hourly-bars">
        {series.map(([key, label]) => <i key={key} className={key} style={{ height: `${100 * row[key] / maximum}%` }} title={`${label}: ${row[key]}`} />)}
      </div><small>{String(row.hour).padStart(2, '0')}</small></div>)}
    </div></div>
    <details><summary>Ver cifras por hora</summary><div className="table-wrap"><table><thead><tr><th>Hora</th>
      {series.map(([key, label]) => <th key={key}>{label}</th>)}</tr></thead><tbody>
      {rows.map((row) => <tr key={row.hour}><th>{String(row.hour).padStart(2, '0')}:00</th>{series.map(([key]) => <td key={key}>{row[key]}</td>)}</tr>)}
      </tbody></table></div></details>
  </Section>
}

function Costs() {
  const [inputs, setInputs] = useState({ installation: 28500, subscription: 850, baseline: 0, mixed: 0, count: 0, hours: 0 })
  const ready = inputs.count > 0 && inputs.baseline > 0 && inputs.mixed >= 0
  const mixedTotal = inputs.mixed + inputs.subscription
  const benefit = ready ? inputs.baseline - mixedTotal : null
  const fields = [['installation', 'Instalación de referencia (Bs)'], ['subscription', 'Cuota mensual de referencia (Bs)'],
    ['baseline', 'Costo mensual de racks codificados (Bs)'], ['mixed', 'Costo mensual de racks + lockers sin cuota (Bs)'],
    ['count', 'Encomiendas entregadas al mes'], ['hours', 'Horas liberadas al mes']] as const
  return <Section title="Escenario de costos y recuperación">
    <p className="muted">Supuestos editables sujetos a validación. Compara ambos escenarios para el mismo volumen mensual.</p>
    <div className="fields two">{fields.map(([field, label]) => <label key={field}>{label}<input type="number" min="0" step={field === 'count' ? '1' : '0.01'}
      value={inputs[field]} onChange={(event) => setInputs({ ...inputs, [field]: Math.max(0, Number(event.target.value)) })} /></label>)}</div>
    <Rows entries={[
      ['Costo por entrega con racks', ready ? money(inputs.baseline / inputs.count) : 'Sin datos'],
      ['Costo por entrega con racks y casilleros', ready ? money(mixedTotal / inputs.count) : 'Sin datos'],
      ['Beneficio neto mensual', benefit === null ? 'Sin datos' : money(benefit)],
      ['Horas liberadas (sin conversión monetaria)', `${inputs.hours} h`],
      ...(benefit !== null && benefit > 0 ? [['Recuperación estimada', decimal(inputs.installation / benefit, ' meses')]] as [string, string][] : []),
    ]} />
  </Section>
}
