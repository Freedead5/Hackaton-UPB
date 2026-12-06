import { Brand } from './components/Brand'
import { lazy, useState } from 'react'
import type { FormEvent } from 'react'
import { Link, Navigate, NavLink, Route, Routes, useLocation, useNavigate } from 'react-router-dom'
import { BarChart3, Bell, Box, BusFront, CircleUserRound, Download, Hand, LogOut, Search, TriangleAlert, Warehouse } from 'lucide-react'
import { ErrorNotice } from './components/OperationsUI'
import { TransportIdentity } from './components/TransportIdentity'
import { AlertsPage } from './features/alerts/AlertsPage'
import { BusesPage } from './features/buses/BusesPage'
import { PickupPage } from './features/pickup/PickupPage'
import { ReceptionPage } from './features/reception/ReceptionPage'
import { ShipmentsPage } from './features/shipments/ShipmentsPage'
import { ShipmentDetails } from './features/shipments/ShipmentDetails'
import { getToken, post, setToken, useAction, useQuery } from './services/operations'
import type { User } from './services/operations'

const CustomerPortal = lazy(() => import('./features/customer/CustomerPortal').then((module) => ({ default: module.CustomerPortal })))
const DashboardPage = lazy(() => import('./features/dashboard/DashboardPage').then((module) => ({ default: module.DashboardPage })))
const PlatformPage = lazy(() => import('./features/platform/PlatformPage').then((module) => ({ default: module.PlatformPage })))
const WarehousePage = lazy(() => import('./features/warehouse/WarehousePage').then((module) => ({ default: module.WarehousePage })))

export function App() {
  const location = useLocation()
  const [hasToken, setHasToken] = useState(Boolean(getToken()))
  const query = useQuery<User>(hasToken ? '/auth/me' : null)
  const platform = location.pathname === '/plataforma'
  const exit = () => { setToken(null); setHasToken(false); query.refresh() }

  if (location.pathname === '/autoservicio' || location.pathname === '/clientes') {
    return <main className="kiosk-shell stack">
      <Link to="/"><Brand /></Link>
      {location.pathname === '/clientes' ? <CustomerPortal /> :
        <><Link className="button secondary" to="/clientes">Programar retiro en ventanilla</Link><PickupPage kiosk /></>}
    </main>
  }
  if (query.data && hasToken) {
    if (!query.data.company_id) return platform ? <PlatformPage onExit={exit} /> : <Navigate to="/plataforma" replace />
    if (platform) return <Navigate to="/" replace />
    return <OperationsShell user={query.data} onExit={exit} />
  }
  if (hasToken && !query.error) return <div className="login-loading" role="status">Cargando sesión…</div>
  return <Login key={platform ? 'platform' : 'business'} platform={platform} onLogin={() => { setHasToken(true); query.refresh() }} />
}

function Login({ onLogin, platform }: { onLogin: () => void; platform: boolean }) {
  const action = useAction()
  const demo = platform ? 'plataforma.demo' : 'demo'
  const [username, setUsername] = useState('')
  const [password, setPassword] = useState('')

  async function login(name: string, secret: string) {
    const result = await action.act(() => post<{ access_token: string }>('/auth/login', { username: name, password: secret }))
    if (!result) return
    setToken(result.access_token)
    onLogin()
  }

  return <main className="login-page">
    <section className="login-card panel">
      <Brand />
      <h1>{platform ? 'Administración SmartLocker' : 'Acceso de empresas'}</h1>
      <form className="stack" onSubmit={(event) => { event.preventDefault(); void login(username, password) }}>
        <label>Usuario<input autoComplete="username" required value={username} onChange={(event) => setUsername(event.target.value)} /></label>
        <label>Contraseña<input type="password" autoComplete="current-password" required value={password} onChange={(event) => setPassword(event.target.value)} /></label>
        <button className="primary full" disabled={action.busy}>Iniciar sesión</button>
      </form>
      <ErrorNotice message={action.error} />
      <div className="login-options">{import.meta.env.MODE !== 'netlify' && <button type="button" className="secondary" disabled={action.busy} onClick={() => { void login(demo, 'SmartLockerDemo!') }}>Entrar a la demo</button>}
        <Link className="button secondary" to="/clientes">Portal de clientes</Link>
        <Link className="button secondary" to={platform ? '/' : '/plataforma'}>{platform ? 'Acceso de empresas' : 'Administración SmartLocker'}</Link></div>
    </section>
  </main>
}

const links = [
  ['/', 'Envíos', Box], ['/recepcion', 'Recepción', Download], ['/almacen', 'Almacén', Warehouse],
  ['/retiro', 'Retiro', Hand], ['/buses', 'Viajes', BusFront], ['/alertas', 'Alertas', TriangleAlert],
  ['/tablero', 'Tablero', BarChart3],
] as const
const roleName = { admin: 'Gerencia', envios: 'Operador de envíos', recepcion: 'Recepción y almacén', ventanilla: 'Operador de ventanilla' }

function OperationsShell({ user, onExit }: { user: User; onExit: () => void }) {
  const navigate = useNavigate()
  const location = useLocation()
  const [guide, setGuide] = useState('')
  const inbox = useQuery<{ alerts: number; arrivals: number }>('/inbox/counts', 5000)
  const company = useQuery<{ name: string; logo_path: string | null }>('/company/current')
  const alertCount = (inbox.data?.alerts ?? 0) + (inbox.data?.arrivals ?? 0)
  function search(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (guide.trim()) navigate('/envios/' + encodeURIComponent(guide.trim().toUpperCase().replace(/^SMARTLOCKER:GUIA:/, '')))
  }
  return (
    <div className="app-layout">
      <Link to="/" className="brand-area"><Brand /></Link>
      <header className="topbar">
        {company.data && <TransportIdentity mode="terrestre" operator={company.data} />}
        <form className="global-search" onSubmit={search}><Search size={20} />
          <input aria-label="Buscar encomienda por número de guía" placeholder="Buscar encomienda por número de guía…" value={guide} onChange={(event) => setGuide(event.target.value)} />
        </form>
        <Link to="/clientes" className="button secondary">Portal de clientes</Link>
        <Link to="/alertas" className="bell-link" aria-label={`Avisos por atender: ${alertCount}`}><Bell size={23} />{alertCount > 0 && <b>{alertCount}</b>}</Link>
        <div className="account"><CircleUserRound size={29} /><span><strong>{user.name.replace(' (demo)', '')}</strong><small>{roleName[user.role]}</small></span>
          <button className="icon-button" aria-label="Cerrar sesión" title="Cerrar sesión" onClick={onExit}><LogOut size={17} /></button>
        </div>
      </header>
      <aside className="sidebar">
        <nav aria-label="Navegación principal">
          {links.map(([to, label, Icon]) => <NavLink key={to} to={to} end={to === '/'}><Icon size={21} />{label}
            {to === '/alertas' && alertCount > 0 && <b>{alertCount}</b>}</NavLink>)}
        </nav>
      </aside>
      <main className="work-area">
        <Routes>
          <Route index element={<ShipmentsPage />} />
          <Route path="/envios" element={<Navigate to="/" replace />} />
          <Route path="/envios/:guide" element={<ShipmentDetails user={user} />} />
          <Route path="/recepcion" element={<ReceptionPage key={location.search} />} />
          <Route path="/almacen" element={<WarehousePage key={location.search} user={user} />} />
          <Route path="/racks" element={<WarehousePage initial="rack" user={user} />} />
          <Route path="/retiro" element={<PickupPage key={location.search} />} />
          <Route path="/buses" element={<BusesPage key={location.search} user={user} />} />
          <Route path="/alertas" element={<AlertsPage user={user} />} />
          <Route path="/tablero" element={<DashboardPage user={user} />} />
          <Route path="*" element={<Navigate to="/" replace />} />
        </Routes>
      </main>
    </div>
  )
}
