import { useCallback, useEffect, useState } from 'react'

export type User = {
  id: number; username: string; name: string; role: 'admin' | 'envios' | 'recepcion' | 'ventanilla'
  company_id: string | null; site_code: string | null
}
export type City = { code: string; name: string; province: boolean }
export type TransportMode = 'terrestre' | 'aereo'
export const transportLabels: Record<TransportMode, string> = { terrestre: 'Terrestre', aereo: 'Aéreo' }
export type TransportOperator = {
  id: string; name: string; website_url: string | null; logo_path?: string | null; transport_modes: TransportMode[]
  schedule_docs_url: string | null; schedule_access_status: 'access_pending' | 'public_import' | 'api_enabled'
}
export type CorporateAccount = { code: string; name: string; active: boolean; locker_eligible: boolean }
export const cityOptions = (cities: City[] = [], province = false) => cities.filter((city) => city.province === province)
export type Quote = {
  transport_mode: TransportMode; service_type: 'encomienda' | 'carga'; is_moving: boolean
  operator: string; source: string; total: string
  weight_kg: string; volumetric_kg: string | null; billable_kg: string
  base_amount: string; per_kg: string; minimum: string
  valid_from: string; valid_until: string | null
}
export type Person = { full_name: string; identity_number: string; complement: string; phone: string; email?: string | null }
export type Shipment = {
  transport_mode: TransportMode; transport_quote: Quote | null; cargo_released_at: string | null; locker_pickup_at: string | null
  pickup_window_hours: number
  carrier_company_id: string | null; carrier_name: string | null; carrier_reference: string | null
  service_type: 'encomienda' | 'carga'; is_moving: boolean; corporate_account_code: string | null
  id: number; guide: string; status: string; origin: string; destination: string; description: string
  width: number; height: number; depth: number; weight: number; pieces: number; volume_cm3: number
  sender_name: string | null; recipient_name: string | null; recipient_id: number | null
  mode: 'prepago' | 'por_pagar' | 'cuenta_corporativa'; total: number; balance: number; paid: number; payment_status: string
  departure_id: number | null; bus_code: string | null; plate: string | null; scheduled_at: string | null
  slot_code: string | null; slot_kind: string | null; available_at: string | null
  stored_at: string | null; arrived_at: string | null; received_at: string | null; registered_at: string; observations: string | null
  fragile: boolean; special_conditions: boolean; requires_review: boolean; authorized: boolean; can_rotate: boolean
}
export type Trip = {
  transport_mode: TransportMode
  id: number; bus_id: number; company_id: string; carrier_name: string; source_kind: string; source_stale: boolean
  source_updated_at: string | null; last_updated_at: string
  bus_code: string; plate: string; plate_confirmed: boolean; capacity_confirmed: boolean
  origin: string; destination: string
  scheduled_at: string; estimated_arrival_at: string; status: string; spaces: number
  parcel_count: number; parcel_limit: number; weight_used: number; volume_used: number
  max_weight_kg: number; max_volume_cm3: number; enabled: boolean
  source_url: string | null; external_reference: string | null; operator_website_url: string | null
  carrier_logo_path: string | null
}
export type Bus = {
  transport_mode: TransportMode; id: number; code: string; plate: string; enabled: boolean
  website_url: string | null
}
export type PositionState = 'disponible' | 'reservada' | 'ocupada' | 'pendiente_liberacion' | 'inhabilitada'
export type Position = {
  code: string; kind: 'rack' | 'casillero'; rack_code: string | null; level: number | null
  layout_row: number; layout_column: number; relative_width: number | string
  size: string; state: PositionState; width: number; height: number; depth: number; weight: number
  opening_width: number; opening_height: number; opening_depth: number
  guide: string | null; mode: string | null; stored_at: string | null; accepts_fragile: boolean
}
export type Rack = { code: string; label: string; exterior_width: number; exterior_height: number; exterior_depth: number; positions: Position[] }
export type Layout = { racks: Rack[]; lockers: Position[] }
export type Choice = { code: string; kind: string; utilization: number; orientation: number[]; reason: string }
export type Recommendation = { recommended: Choice | null; alternatives: Choice[]; rejected: { code: string; reason: string }[] }
export type QR = { token: string; expires_at: string; image: string }
export type Event = {
  id: number; occurred_at: string; kind: string; operator: string | null
  slot_code: string | null; previous_slot: string | null; notes: string | null
}
export type Alert = {
  id: number; kind: string; guide: string; slot_code: string | null; recipient: string | null; phone: string | null
  age_hours: number | string; available_at: string; mode: string; total: number; last_notification: string | null
  resolved_at: string | null; created_at: string
}
export type Notice = { id: number; message: string; channel: string; status: string; attempts: number; created_at: string; sent_at: string | null }
export type Selection = { position: Position; shipment: Shipment | null; history: Event[] }
export type ShipmentResult = { shipment: Shipment; credential: QR | null }
export type InventoryStage = 'transport' | 'reception' | 'warehouse' | 'pickup'
export type PickupVisit = {
  guide: string; reference: string | null; scheduled_at: string | null;
  arrived_at: string | null; acknowledged_at: string | null;
}
export type LockerAppointment = {
  guide: string; slot_code: string; status: string; scheduled_at: string | null; expires_at: string | null
  window_hours: number; site_code?: string
  credential?: QR | null
}
export type OperatorVisit = Omit<PickupVisit, 'reference'> & { id: number; slot_code: string }

export const BASE_URL = (import.meta.env.MODE === 'netlify' ? '/api/v1' : import.meta.env.VITE_API_URL ?? '/api/v1').replace(/\/+$/, '')
const tokenKey = 'smartlocker.session'
const customerTokenKey = 'smartlocker.customer.session'

export const getCustomerToken = () => sessionStorage.getItem(customerTokenKey)
export function setCustomerToken(value: string | null) {
  if (value) sessionStorage.setItem(customerTokenKey, value)
  else sessionStorage.removeItem(customerTokenKey)
}

export function setToken(value: string | null) {
  if (value) sessionStorage.setItem(tokenKey, value)
  else sessionStorage.removeItem(tokenKey)
}
export const getToken = () => sessionStorage.getItem(tokenKey)

async function response(path: string, method = 'GET', body?: object) {
  const token = path.startsWith('/customer/account/') ? getCustomerToken() : getToken()
  const headers: Record<string, string> = {}
  if (token) headers.Authorization = 'Bearer ' + token
  if (body) headers['Content-Type'] = 'application/json'
  const result = await fetch(BASE_URL + path, { method, headers, body: body ? JSON.stringify(body) : undefined })
  if (!result.ok) {
    const data = await result.json().catch(() => null)
    const reason = data?.detail
    throw new Error(typeof reason === 'string' ? reason : Array.isArray(reason)
      ? reason.map((item) => `${item.loc?.at(-1) ?? 'Campo'}: ${item.msg}`).join(' · ')
      : 'No se pudo completar la operación.')
  }
  return result
}

export const get = async <T,>(path: string): Promise<T> => (await response(path)).json()
export const post = async <T,>(path: string, body?: object): Promise<T> => (await response(path, 'POST', body)).json()
export const patch = async <T,>(path: string, body: object): Promise<T> => (await response(path, 'PATCH', body)).json()
export const del = async <T,>(path: string): Promise<T> => (await response(path, 'DELETE')).json()
export const getBlob = async (path: string) => (await response(path)).blob()
export const shipmentPath = (guide: string) => '/shipments/guide/' + encodeURIComponent(guide)
export const shipmentLink = (guide: string) => '/envios/' + encodeURIComponent(guide)

export function invalidateOperations() {
  window.dispatchEvent(new Event('smartlocker:operations-changed'))
}

export function useQuery<T>(path: string | null, refreshMs?: number) {
  const [record, setRecord] = useState<{ path: string; value: T }>()
  const [failure, setFailure] = useState<{ path: string; message: string }>()
  const [update, refresh] = useState(0)
  useEffect(() => {
    if (!path) return
    let active = true
    const load = () => get<T>(path).then((value) => {
      if (active) {
        setRecord({ path, value })
        setFailure(undefined)
      }
    }).catch((error: Error) => {
      if (active) setFailure({ path, message: error.message })
    })
    void load()
    const timer = refreshMs ? window.setInterval(load, refreshMs) : undefined
    if (refreshMs) window.addEventListener('smartlocker:operations-changed', load)
    return () => {
      active = false
      window.clearInterval(timer)
      window.removeEventListener('smartlocker:operations-changed', load)
    }
  }, [path, refreshMs, update])
  return {
    data: record?.path === path ? record.value : undefined,
    error: failure?.path === path ? failure.message : '',
    refresh: useCallback(() => refresh((current) => current + 1), []),
  }
}

export function useAction() {
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  async function act<T>(operation: () => Promise<T>) {
    setBusy(true)
    setError('')
    try { return await operation() }
    catch (failure) { setError(failure instanceof Error ? failure.message : 'No se pudo completar la operación.') }
    finally { setBusy(false) }
  }
  return { act, busy, error, setError }
}

export const formatDate = (date: string | null | undefined) => date
  ? new Intl.DateTimeFormat('es-BO', { dateStyle: 'short', timeStyle: 'short', timeZone: 'America/La_Paz' }).format(new Date(date))
  : '—'
export const money = (value: number | string) => 'Bs ' + Number(value).toLocaleString('es-BO', { minimumFractionDigits: 2, maximumFractionDigits: 2 })
export const dimensions = (parcel: { width: number; height: number; depth: number }) => `${parcel.width} × ${parcel.height} × ${parcel.depth} cm`
export const paymentMode = (mode: string | null) => mode === 'prepago' ? 'Pago en origen' :
  mode === 'por_pagar' ? 'Pago en destino' : mode === 'cuenta_corporativa' ? 'Cuenta corporativa' : '—'
const sizeLabels: Record<string, string> = {
  pequeno: 'S · pequeño', mediano: 'M · mediano', grande: 'L · grande',
}
export const sizeLabel = (size: string) => sizeLabels[size] ?? size.charAt(0).toUpperCase() + size.slice(1)
export const statusLabel = (status: string) => ({
  pendiente_liberacion: 'Pendiente de liberación',
  disponible: 'Listo para retiro', ocupada: 'Ocupada', disponible_retiro: 'Listo para retiro',
  reservada: 'Reservada', inhabilitada: 'Inhabilitada', pendiente_deposito: 'Depósito pendiente',
  cita_casillero_vencida: 'Cita de casillero vencida',
  espera_espacio: 'En espera de espacio', recibida_destino: 'Recibida en destino',
  revision: 'En revisión', entregada: 'Retirada', asignada_bus: 'Salida asignada',
  en_transito: 'En tránsito', en_carga: 'En carga', pendiente_transporte: 'Pendiente de transporte',
  retiro_en_proceso: 'Retiro en proceso', programada: 'Viaje programado', llegada: 'Llegó a destino',
  cancelada: 'Cancelada', simulada: 'Envío simulado', pagado: 'Pagado', pagado_parcialmente: 'Pago parcial',
  expired: 'Cita vencida', returned_to_rack: 'Devuelta al rack',
}[status] ?? status.replaceAll('_', ' '))
