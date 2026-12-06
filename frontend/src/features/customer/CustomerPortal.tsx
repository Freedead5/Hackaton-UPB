import { useState } from 'react'
import type { FormEvent } from 'react'
import { ErrorNotice, Heading, Rows, Section, Status } from '../../components/OperationsUI'
import { ClientPickupPage } from '../pickup/RackVisits'
import type { VerifiedPickup } from '../pickup/RackVisits'
import { formatDate, getCustomerToken, post, setCustomerToken, statusLabel, useAction, useQuery } from '../../services/operations'
import type { LockerAppointment, PickupVisit } from '../../services/operations'

type OwnShipment = { guide: string; status: string; company_name: string; site_name: string | null;
  site_code: string; slot_kind: string | null; scheduled_at: string | null; expires_at: string | null }
type Milestone = { id: number; kind: string; next_state: string | null; occurred_at: string }
const endpoint = '/customer/account/shipments'

export function CustomerPortal() {
  const [signedIn, setSignedIn] = useState(Boolean(getCustomerToken()))
  const [mode, setMode] = useState<'login' | 'register' | 'lookup'>('lookup')
  const [guide, setGuide] = useState('')
  const [pickup, setPickup] = useState<VerifiedPickup>()
  const shipments = useQuery<OwnShipment[]>(signedIn ? endpoint : null)
  const history = useQuery<Milestone[]>(signedIn && guide ? `${endpoint}/${encodeURIComponent(guide)}/history` : null)
  const action = useAction()

  async function authenticate(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const body = Object.fromEntries(new FormData(event.currentTarget))
    const response = await action.act(() => post<{ access_token: string }>(`/customer/account/${mode}`, body))
    if (!response) return
    setCustomerToken(response.access_token)
    setSignedIn(true)
  }

  async function openPickup(item: OwnShipment) {
    const result = await action.act(async () => {
      const { guide, code, kind } = await post<VerifiedPickup>(`${endpoint}/${encodeURIComponent(item.guide)}/pickup-access`)
      if (kind === 'casillero') {
        const appointment = await post<LockerAppointment>('/customer/locker/appointment', { guide, code })
        return { guide, code, kind, appointment }
      }
      const visit = await post<PickupVisit>('/customer/pickup/access', { guide, code })
      return { guide, code, kind, visit }
    })
    if (result) setPickup(result)
  }

  if (pickup) return <ClientPickupPage key={pickup.guide} verified={pickup} onClose={() => { setPickup(undefined); shipments.refresh() }} />
  return <div className="stack">
    <Heading title="Clientes SmartLocker" />
    <div className="actions">
      {signedIn ? <>
        <button type="button" className="secondary" onClick={() => setMode(mode === 'lookup' ? 'login' : 'lookup')}>{mode === 'lookup' ? 'Ocultar consulta pública' : 'Consulta pública'}</button>
        <button type="button" className="secondary" onClick={() => { setCustomerToken(null); setSignedIn(false); setGuide(''); setMode('lookup') }}>Cerrar sesión</button>
      </> : <>
        <button type="button" className="secondary" onClick={() => setMode('login')}>Iniciar sesión</button>
        <button type="button" className="secondary" onClick={() => setMode('register')}>Crear cuenta</button>
        <button type="button" className="secondary" onClick={() => setMode('lookup')}>Consultar por guía</button>
      </>}
    </div>
    {signedIn && <>
      <Section title="Mis encomiendas y citas">
        <ErrorNotice message={shipments.error} />
        {shipments.data?.length === 0 && <p className="muted">Aún no vinculaste guías.</p>}
        {shipments.data?.map((item) => <article key={item.guide} className="stack portal-record">
          <Rows entries={[[ 'Guía', item.guide], ['Empresa y sede', `${item.company_name} · ${item.site_name ?? item.site_code}`],
            ['Estado', <Status value={item.status} />], ['Cita (Bolivia)', formatDate(item.scheduled_at)]]} />
          <div className="actions">
            <button type="button" className="secondary" onClick={() => setGuide(item.guide)}>Ver historial</button>
            {item.status === 'disponible' && item.slot_kind && <button type="button" className="primary" disabled={action.busy}
              onClick={() => { void openPickup(item) }}>{item.slot_kind === 'rack' ? 'Agendar o avisar mi llegada' : 'Gestionar cita de casillero'}</button>}
          </div>
        </article>)}
      </Section>
      {guide && <Section title={`Historial de ${guide}`}>
        <ErrorNotice message={history.error} />
        <Rows entries={history.data?.map((entry) => [formatDate(entry.occurred_at), statusLabel(entry.next_state ?? entry.kind)]) ?? []} />
      </Section>}
      <Section title="Vincular otra encomienda">
        <form className="stack" onSubmit={async (event) => {
          event.preventDefault()
          const form = event.currentTarget
          if (await action.act(() => post(endpoint, Object.fromEntries(new FormData(form))))) { form.reset(); shipments.refresh() }
        }}><ProofFields /><button className="secondary" disabled={action.busy}>Vincular guía</button></form>
      </Section>
    </>}
    {!signedIn && mode !== 'lookup' && <Section title={mode === 'register' ? 'Crear cuenta de cliente' : 'Acceso de clientes'}>
      <form className="stack" key={mode} onSubmit={(event) => { void authenticate(event) }}>
        <label>Usuario<input name="username" autoComplete="username" required /></label>
        <label>Contraseña<input name="password" type="password" minLength={mode === 'register' ? 12 : undefined}
          autoComplete={mode === 'register' ? 'new-password' : 'current-password'} required /></label>
        {mode === 'register' && <ProofFields />}
        <button className="primary" disabled={action.busy}>{mode === 'register' ? 'Crear cuenta y vincular guía' : 'Ingresar'}</button>
      </form>
    </Section>}
    <ErrorNotice message={action.error} />
    {mode === 'lookup' && <ClientPickupPage />}
  </div>
}

function ProofFields() {
  return <><label>Guía SmartLocker<input name="guide" required /></label>
    <label>Código privado entregado por la empresa<input name="code" type="password" autoComplete="off" pattern="[A-Fa-f0-9]{32}" required /></label></>
}
