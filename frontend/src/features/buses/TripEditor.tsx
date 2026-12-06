import { useState } from 'react'
import { ErrorNotice, Section } from '../../components/OperationsUI'
import { invalidateOperations, patch, post, useAction, useQuery } from '../../services/operations'
import type { Bus, Trip } from '../../services/operations'

const localInput = (instant: string) => new Date(Date.parse(instant) - 4 * 3_600_000).toISOString().slice(0, 16)

export function TripEditor({ trip, cities, saved }: { trip?: Trip; cities: { code: string; name: string }[]; saved: (trip: Trip) => void }) {
  const buses = useQuery<Bus[]>(trip ? null : '/buses')
  const action = useAction()
  const [message, setMessage] = useState('')
  const enabled = buses.data?.filter((bus) => bus.enabled) ?? []
  return <Section title={trip ? 'Editar viaje programado' : 'Registrar viaje de mi empresa'}>
    {!trip && <details className="portal-record">
      <summary>Registrar un bus</summary>
      <form className="stack" onSubmit={async (event) => {
        event.preventDefault()
        const form = event.currentTarget
        const data = new FormData(form)
        const bus = await action.act(() => post<Bus>('/buses', { code: data.get('code'), plate: data.get('plate'),
          max_weight_kg: Number(data.get('weight')), max_volume_cm3: Number(data.get('volume')) * 1_000_000 }))
        if (bus) { form.reset(); buses.refresh(); setMessage(`Bus ${bus.code} registrado.`) }
      }}>
        <div className="fields two">
          <label>Número de bus<input name="code" required /></label><label>Placa<input name="plate" required /></label>
          <label>Capacidad (kg)<input name="weight" type="number" min="0.01" step="0.01" required /></label>
          <label>Volumen de carga (m³)<input name="volume" type="number" min="0.01" step="0.01" required /></label>
        </div>
        <button className="secondary" disabled={action.busy}>Guardar bus</button>
      </form>
    </details>}
    <form className="stack" onSubmit={async (event) => {
      event.preventDefault()
      const form = event.currentTarget
      const data = new FormData(form)
      const changes = { scheduled_at: `${data.get('departure')}:00-04:00`, estimated_arrival_at: `${data.get('arrival')}:00-04:00`,
        parcel_limit: Number(data.get('limit')) }
      const result = await action.act(() => trip ? patch<Trip>(`/departures/${trip.id}`, changes) : post<Trip>('/departures', {
        ...changes, bus_id: Number(data.get('bus_id')), origin: data.get('origin'), destination: data.get('destination'),
        external_reference: data.get('reference') || null,
      }))
      if (result) { if (!trip) form.reset(); setMessage('Viaje guardado.'); saved(result); invalidateOperations() }
    }}>
      <div className="fields two">
        {!trip && <><label>Bus<select name="bus_id" required defaultValue=""><option value="">Seleccionar bus</option>
          {enabled.map((bus) => <option key={bus.id} value={bus.id}>{bus.code} · {bus.plate}</option>)}</select></label>
          <label>Referencia interna<input name="reference" maxLength={100} /></label>
          {(['origin', 'destination'] as const).map((field) => <label key={field}>{field === 'origin' ? 'Origen' : 'Destino'}
            <select name={field} required defaultValue=""><option value="">Seleccionar ciudad</option>
              {cities.map((city) => <option key={city.code} value={city.code}>{city.name}</option>)}</select></label>)}</>}
        <label>Salida (Bolivia)<input type="datetime-local" name="departure" required defaultValue={trip && localInput(trip.scheduled_at)} /></label>
        <label>Llegada estimada (Bolivia)<input type="datetime-local" name="arrival" required defaultValue={trip && localInput(trip.estimated_arrival_at)} /></label>
        <label>Capacidad en encomiendas<input name="limit" type="number" min="1" max="1000" defaultValue={trip?.parcel_limit ?? 40} required /></label>
      </div>
      <button className="primary" disabled={action.busy || (!trip && !enabled.length)}>Guardar viaje</button>
    </form>
    {message && <p className="banner success" role="status">{message}</p>}
    <ErrorNotice message={action.error || buses.error} />
  </Section>
}
