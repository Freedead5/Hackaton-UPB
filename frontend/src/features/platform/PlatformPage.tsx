import { useState } from 'react'
import type { FormEvent } from 'react'
import { LogOut, Settings } from 'lucide-react'
import { Link } from 'react-router-dom'
import { Brand } from '../../components/Brand'
import { ErrorNotice, Heading, Rows, Section } from '../../components/OperationsUI'
import { formatDate, patch, post, statusLabel, useAction, useQuery } from '../../services/operations'

type Catalog = {
  companies: { id: string; name: string; active: boolean; logo_path: string | null }[]
  sites: { code: string; label: string; company_id: string; active: boolean; opening_time: string; closing_time: string;
    sunday_opening_time: string; sunday_closing_time: string; holiday_opening_time: string; holiday_closing_time: string }[]
  operators: { id: number; username: string; role: string; company_id: string; site_code: string; enabled: boolean }[]
  modules: { code: string; warehouse_code: string; label: string }[]
  contracts: { id: number; company_id: string; site_code: string; supply_model: string | null;
    monthly_fee: string; subscription_reference: string | null; maintenance_reference: string | null }[]
  history: { id: number; company_id: string; action: string; username: string; entity: string; occurred_at: string }[]
}
type Tab = 'Empresa' | 'Sede' | 'Usuario B2B' | 'Módulo' | 'Contrato'
const tabs: Tab[] = ['Empresa', 'Sede', 'Usuario B2B', 'Módulo', 'Contrato']

export function PlatformPage({ onExit }: { onExit: () => void }) {
  const query = useQuery<Catalog>('/platform/catalog')
  const action = useAction()
  const [tab, setTab] = useState<Tab>('Empresa')
  const [editing, setEditing] = useState<string>()
  const [message, setMessage] = useState('')
  const data = query.data
  const selected = data?.companies.find((row) => row.id === editing)
  const selectedSite = data?.sites.find((row) => row.code === editing)

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const form = event.currentTarget
    const values = Object.fromEntries(new FormData(form))
    const { company_id, site_code } = values
    const endpoints = { Empresa: '/companies', Sede: `/companies/${company_id}/sites`, 'Usuario B2B': '/operators',
      Módulo: `/sites/${site_code}/modules`, Contrato: '/contracts' }
    if (tab === 'Empresa') {
      values.logo_path = values.logo_path || ''
    }
    if (tab === 'Sede') delete values.company_id
    if (tab === 'Módulo') delete values.site_code
    const payload = Object.fromEntries(Object.entries(values).filter(([, value]) => value !== ''))
    const result = await action.act(() => tab === 'Sede' && selectedSite
      ? patch(`/platform/sites/${selectedSite.code}`, { ...payload, active: values.active === 'true' })
      : post('/platform' + endpoints[tab], tab === 'Empresa'
        ? { ...payload, logo_path: values.logo_path || null, active: values.active === 'true' } : payload))
    if (result) { setEditing(undefined); form.reset(); query.refresh(); setMessage(`${tab} guardado correctamente.`) }
  }

  function companies() {
    return <label>Empresa<select name="company_id" required defaultValue=""><option value="">Seleccionar empresa</option>
      {data?.companies.map((row) => <option key={row.id} value={row.id}>{row.name}</option>)}</select></label>
  }
  function sites() {
    return <label>Sede<select name="site_code" required defaultValue=""><option value="">Seleccionar sede</option>
      {data?.sites.map((row) => <option key={row.code} value={row.code}>{row.label}</option>)}</select></label>
  }
  return <main className="platform-shell stack">
    <header className="split"><Brand /><div className="actions"><Link className="button secondary" to="/clientes">Clientes</Link>
      <button type="button" className="secondary" onClick={onExit}><LogOut size={17} /> Cerrar sesión</button></div></header>
    <Heading title="Administración SmartLocker" icon={<Settings />} />
    <ErrorNotice message={query.error || action.error} />
    {message && <p className="banner success" role="status">{message}</p>}
    <div className="fields two">
      <Section title="Configuración de plataforma">
        <div className="actions" aria-label="Tipo de registro">{tabs.map((type) => <button type="button" key={type}
          className={tab === type ? 'primary' : 'secondary'} onClick={() => { setTab(type); setEditing(undefined); setMessage('') }}>{type}</button>)}</div>
        <form className="stack portal-record" key={`${tab}-${editing ?? ''}`} onSubmit={(event) => { void submit(event) }}>
          {tab === 'Empresa' && <>
            <label>Identificador<input name="id" pattern="[a-z0-9]+(-[a-z0-9]+)*" defaultValue={selected?.id} readOnly={Boolean(selected)} required /></label>
            <label>Nombre comercial<input name="name" defaultValue={selected?.name} required /></label>
            <label>Ruta del logo local autorizado<input name="logo_path" placeholder="/brand/operators/empresa.png" defaultValue={selected?.logo_path ?? ''} /></label>
            <label>Estado<select name="active" defaultValue={selected?.active === false ? 'false' : 'true'}><option value="true">Activa</option><option value="false">Inactiva</option></select></label>
          </>}
          {tab === 'Sede' && <>
            {selectedSite ? <label>Sede<input value={selectedSite.code} readOnly /></label> : <>{companies()}
              <label>Código interno<input name="code" required /></label>
              <label>Código de ciudad<input name="city" defaultValue="SCZ" required /></label></>}
            <label>Nombre de la sede<input name="label" defaultValue={selectedSite?.label} required /></label>
            {selectedSite && <label>Estado<select name="active" defaultValue={selectedSite.active ? 'true' : 'false'}><option value="true">Activa</option><option value="false">Inactiva</option></select></label>}
            <div className="fields two">{(['opening_time', 'closing_time', 'sunday_opening_time', 'sunday_closing_time', 'holiday_opening_time', 'holiday_closing_time'] as const).map((field, i) =>
              <label key={field}>{['Apertura lunes a sábado', 'Cierre lunes a sábado', 'Apertura domingos', 'Cierre domingos', 'Apertura feriados', 'Cierre feriados'][i]}
                <input type="time" name={field} required defaultValue={selectedSite?.[field]?.slice(0,5) ?? (i % 2 === 0 ? '07:00' : i === 1 ? '20:00' : '16:00')} /></label>)}</div>
          </>}
          {tab === 'Usuario B2B' && <>{companies()}{sites()}
            <label>Usuario<input name="username" pattern="[a-z0-9._\-]+" required /></label><label>Nombre<input name="name" required /></label>
            <label>Contraseña inicial<input name="password" type="password" minLength={12} autoComplete="new-password" required /></label>
            <label>Rol<select name="role"><option value="admin">Gerencia</option><option value="envios">Envíos</option>
              <option value="recepcion">Recepción y almacén</option><option value="ventanilla">Ventanilla</option></select></label>
          </>}
          {tab === 'Módulo' && <>{sites()}
            <label>Código de módulo<input name="module_code" required /></label><label>Nombre<input name="label" required /></label>
            <div className="fields three">{['small_doors', 'medium_doors', 'large_doors'].map((field, i) => <label key={field}>{['SL-S', 'SL-M', 'SL-L'][i]}
              <input name={field} type="number" min="0" max="100" defaultValue="0" required /></label>)}</div>
          </>}
          {tab === 'Contrato' && <>{companies()}{sites()}
            <label>Suministro<select name="supply_model"><option value="venta">Venta</option><option value="alquiler">Alquiler</option></select></label>
            <label>Uso del banco<select name="modality"><option value="dedicated_monthly">Dedicado</option><option value="shared_monthly">Compartido</option></select></label>
            <label>Capacidad contratada<input name="contracted_capacity" type="number" min="1" required /></label>
            <div className="fields three">{['setup_fee', 'monthly_fee', 'pickup_fee'].map((field, i) => <label key={field}>{['Instalación (Bs)', 'Mensualidad (Bs)', 'Por retiro (Bs)'][i]}
              <input name={field} type="number" min="0" step="0.01" defaultValue="0" required /></label>)}</div>
            <label>Referencia de suscripción<input name="subscription_reference" /></label>
            <label>Referencia de mantenimiento<input name="maintenance_reference" /></label>
          </>}
          <button className="primary" disabled={action.busy}>Guardar</button>
        </form>
      </Section>
      <div className="stack">
        <Section title="Empresas y sedes"><Rows entries={data?.companies.map((row) => [row.name, <div className="stack" key={row.id}>
          <button className="secondary" type="button" onClick={() => { setTab('Empresa'); setEditing(row.id) }}>Editar empresa</button>
          {data.sites.filter((site) => site.company_id === row.id).map((site) =>
            <button className="secondary" key={site.code} type="button" onClick={() => { setTab('Sede'); setEditing(site.code) }}>{site.label}</button>)}</div>]) ?? []} /></Section>
        <Section title="Usuarios B2B"><Rows entries={data?.operators.map((row) => [row.username,
          <span key={row.id}>{row.company_id} · {row.role === 'admin' ? 'Gerencia' : row.role}{' '}
            <button type="button" className="secondary" disabled={action.busy} onClick={async () => {
              if (await action.act(() => patch(`/platform/operators/${row.id}?enabled=${!row.enabled}`, {}))) query.refresh()
            }}>{row.enabled ? 'Deshabilitar' : 'Habilitar'}</button></span>]) ?? []} /></Section>
        <Section title="Módulos instalados"><Rows entries={data?.modules.map((row) => [row.code, `${row.label} · ${row.warehouse_code}`]) ?? []} /></Section>
        <Section title="Contratos"><Rows entries={data?.contracts.map((row) => [`${row.company_id} · ${row.site_code} · #${row.id}`,
          [row.supply_model && statusLabel(row.supply_model), `Bs ${row.monthly_fee}/mes`, row.subscription_reference, row.maintenance_reference].filter(Boolean).join(' · ')]) ?? []} /></Section>
      </div>
    </div>
    <Section title="Auditoría de plataforma"><div className="table-wrap"><table><thead><tr>
      {['Fecha', 'Usuario', 'Empresa', 'Cambio', 'Registro'].map((column) => <th key={column}>{column}</th>)}
    </tr></thead><tbody>{data?.history.map((row) => <tr key={row.id}>
      <td>{formatDate(row.occurred_at)}</td><td>{row.username}</td><td>{row.company_id}</td><td>{statusLabel(row.action)}</td><td>{row.entity}</td>
    </tr>)}</tbody></table></div></Section>
  </main>
}
