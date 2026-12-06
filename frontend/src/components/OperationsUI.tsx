import { useEffect, useState } from 'react'
import type { ChangeEvent, ReactNode } from 'react'
import { Barcode, Check, ScanLine, Upload, X } from 'lucide-react'
import jsQR from 'jsqr'
import { formatDate, getBlob, statusLabel } from '../services/operations'
import type { Event, Position, QR } from '../services/operations'

export function Section({ title, icon, children, className = '' }: { title: string; icon?: ReactNode; children: ReactNode; className?: string }) {
  return <section className={'panel ' + className}>
    <h2 className="panel-title">{icon}{title}</h2><div className="panel-body">{children}</div>
  </section>
}

export function Heading({ title, subtitle, icon }: { title: string; subtitle?: string; icon?: ReactNode }) {
  return <div className="page-heading">{icon}<div><h1>{title}</h1>{subtitle && <p>{subtitle}</p>}</div></div>
}

export function ErrorNotice({ message }: { message: string }) {
  return message ? <p className="banner error" role="alert">{message}</p> : null
}

export function Status({ value, label }: { value: string; label?: string }) {
  const tone = ['disponible', 'llegada', 'simulada', 'pagado', 'entregada', 'libre'].includes(value) ? 'green'
    : ['ocupada', 'cancelada', 'critica', 'pendiente_liberacion'].includes(value) ? 'red'
      : ['reservada', 'pendiente_deposito', 'revision', 'en_carga', 'advertencia', 'pendiente'].includes(value) ? 'amber' : 'neutral'
  return <span className={'status ' + tone}>{label ?? statusLabel(value)}</span>
}

export function Rows({ entries }: { entries: Array<[string, ReactNode]> }) {
  return <dl className="details">{entries.map(([label, value]) => <div key={label}><dt>{label}</dt><dd>{value ?? '—'}</dd></div>)}</dl>
}

export function History({ events }: { events: Event[] }) {
  return events.length === 0 ? <p className="muted">Sin movimientos registrados.</p> :
    <ol className="timeline">{events.map((event) => <li key={event.id}>
      <strong>{statusLabel(event.kind)}</strong>
      <span>{formatDate(event.occurred_at)}{event.slot_code ? ' · ' + event.slot_code : ''}</span>
      {event.operator && <span>{event.operator}</span>}{event.notes && <span>{event.notes}</span>}
    </li>)}</ol>
}

export function QRImage({ id }: { id: number }) {
  const [image, setImage] = useState<{ id: number; source: string }>()
  useEffect(() => {
    let source: string | undefined
    let active = true
    getBlob(`/shipments/${id}/qr`).then((blob) => {
      if (!active) return
      source = URL.createObjectURL(blob)
      setImage({ id, source })
    }).catch(() => undefined)
    return () => { active = false; if (source) URL.revokeObjectURL(source) }
  }, [id])
  return image?.id === id ? <img className="qr-image" src={image.source} alt="QR de identificación de la guía" /> :
    <div className="qr-placeholder"><Barcode aria-hidden="true" /> QR de identificación</div>
}

export function Credential({ credential, onClose }: { credential: QR; onClose: () => void }) {
  const [copied, setCopied] = useState(false)
  return <div className="credential-box banner success">
    <div className="split"><strong>QR seguro de retiro</strong><button type="button" className="icon-button" onClick={onClose} aria-label="Ocultar QR"><X size={17} /></button></div>
    <div className="credential-content"><img className="qr-image" src={credential.image} alt="QR de retiro de un solo uso" />
      <div><p>Válido hasta {formatDate(credential.expires_at)}.</p>
        <input value={credential.token} aria-label="Credencial de retiro" readOnly onFocus={(event) => event.currentTarget.select()} />
        <div className="actions">
          <button type="button" className="secondary" onClick={() => {
            navigator.clipboard.writeText(credential.token).then(() => setCopied(true)).catch(() => setCopied(false))
          }}>{copied ? <><Check size={16} /> Copiado</> : 'Copiar código'}</button>
          <a className="button secondary" href={credential.image} download="qr-retiro.png">Descargar QR</a>
        </div>
      </div>
    </div>
  </div>
}

export function ScanImage({ onScan, label = 'Escanear QR' }: { onScan: (value: string) => void; label?: string }) {
  const [issue, setIssue] = useState('')
  async function scan(event: ChangeEvent<HTMLInputElement>) {
    const input = event.currentTarget
    const file = input.files?.[0]
    if (!file) return
    input.value = ''
    setIssue('')
    try {
      const image = await createImageBitmap(file)
      const scale = Math.min(1, 1600 / Math.max(image.width, image.height))
      const canvas = document.createElement('canvas')
      canvas.width = Math.round(image.width * scale)
      canvas.height = Math.round(image.height * scale)
      const ctx = canvas.getContext('2d', { willReadFrequently: true })
      if (!ctx) throw new Error('No se pudo leer la imagen.')
      ctx.drawImage(image, 0, 0, canvas.width, canvas.height)
      image.close()
      const { data, width, height } = ctx.getImageData(0, 0, canvas.width, canvas.height)
      const result = jsQR(data, width, height)
      if (!result) throw new Error('No se encontró un QR legible en la imagen.')
      onScan(result.data)
    } catch (error) {
      setIssue(error instanceof Error ? error.message : 'No se pudo leer el QR.')
    }
  }
  return <div className="scanner-control">
    <label className="button secondary"><ScanLine size={17} />{label}<Upload size={14} />
      <input className="sr-only" type="file" accept="image/*" onChange={scan} />
    </label>
    <ErrorNotice message={issue} />
  </div>
}

export function SlotGrid({ positions, active, onSelect, className = '', dim }: {
  positions: Position[]; active?: string | null; onSelect?: (position: Position) => void
  className?: string; dim?: (position: Position) => boolean
}) {
  return <div className={'slot-grid ' + className}>{positions.map((position) => <button
    key={position.code} type="button" aria-label={position.code + ' · ' + (position.state === 'disponible' ? 'Disponible' : statusLabel(position.state))}
    aria-pressed={active === position.code} disabled={!onSelect} onClick={() => onSelect?.(position)}
    className={`slot ${position.state}${active === position.code ? ' selected' : ''}${dim?.(position) ? ' dim' : ''}`}
    style={{ flexGrow: Number(position.relative_width) }}>
    <strong>{position.code}</strong>
    {['ocupada', 'pendiente_liberacion'].includes(position.state) && <span className="parcel-box" aria-hidden="true" />}
  </button>)}</div>
}
