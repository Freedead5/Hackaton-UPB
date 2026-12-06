import { useState } from 'react'
import { Link } from 'react-router-dom'
import { PackageSearch, Search } from 'lucide-react'
import { ErrorNotice, Section, Status } from './OperationsUI'
import { useQuery } from '../services/operations'
import type { InventoryStage, Shipment } from '../services/operations'

export function ShipmentDirectory({ title, stage, target }: {
  title: string; stage?: InventoryStage; target: (shipment: Shipment) => string;
}) {
  const [input, setInput] = useState('')
  const [criteria, setCriteria] = useState({ query: '', page: 0, all: false })
  const { query, page, all } = criteria
  const pageSize = 10
  const params = new URLSearchParams({ q: query, offset: String(page * pageSize), limit: String(pageSize + 1) })
  if (stage && !all && !query) params.set('stage', stage)
  const result = useQuery<Shipment[]>('/shipments?' + params.toString(), 6000)
  const records = result.data?.slice(0, pageSize)

  return <Section title={title} icon={<PackageSearch />}>
    <form className="inline-form" onSubmit={(event) => {
      event.preventDefault()
      setCriteria({ ...criteria, query: input.trim().replace(/^SMARTLOCKER:GUIA:/i, ''), page: 0 })
    }}>
      <label>Buscar guía o nombre<input value={input} maxLength={120} onChange={(event) => setInput(event.target.value)} /></label>
      <button className="secondary"><Search size={16} /> Buscar</button>
      {stage && !query && <button type="button" className="secondary" aria-pressed={all} onClick={() => {
        setCriteria({ ...criteria, page: 0, all: !all })
      }}>{all ? 'Ver guías de este panel' : 'Ver todas las guías'}</button>}
      {query && <button type="button" className="secondary" onClick={() => {
        setInput('')
        setCriteria({ ...criteria, query: '', page: 0 })
      }}>Limpiar búsqueda</button>}
    </form>
    <ErrorNotice message={result.error} />
    {records?.length ? <div className="table-wrap"><table>
      <thead><tr><th>Guía</th><th>Destinatario</th><th>Estado</th><th>Bus / posición</th><th>Acción</th></tr></thead>
      <tbody>{records.map((item) => <tr key={item.guide}>
        <td><strong>{item.guide}</strong></td><td>{item.recipient_name ?? '—'}</td><td><Status value={item.status} /></td>
        <td>{item.slot_code ?? item.bus_code ?? 'Sin asignación'}</td>
        <td><Link className="button secondary" to={target(item)} aria-label={`Abrir guía ${item.guide}`}>Abrir</Link></td>
      </tr>)}</tbody>
    </table></div> : <p className="muted">{result.data ? 'No se encontraron encomiendas.' : !result.error && 'Cargando encomiendas…'}</p>}
    {(page > 0 || (result.data?.length ?? 0) > pageSize) && <div className="split">
      <span>Página {page + 1}</span><div className="actions">
        <button type="button" className="secondary" disabled={!page} onClick={() => setCriteria({ ...criteria, page: page - 1 })}>Anterior</button>
        <button type="button" className="secondary" disabled={(result.data?.length ?? 0) <= pageSize}
          onClick={() => setCriteria({ ...criteria, page: page + 1 })}>Siguiente</button>
      </div>
    </div>}
  </Section>
}
