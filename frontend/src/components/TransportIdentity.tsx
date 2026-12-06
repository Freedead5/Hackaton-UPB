import { useState } from 'react'
import type { TransportMode, TransportOperator } from '../services/operations'

export function TransportIdentity({ mode, operator }: {
  mode: TransportMode; operator?: Pick<TransportOperator, 'name' | 'logo_path'> | null
}) {
  const [failed, setFailed] = useState<string | null>(null)
  if (!operator) return null
  const logo = operator.logo_path && operator.logo_path !== failed ? operator.logo_path : null
  return <div className="transport-identity">
    {logo && <img src={logo} alt="" onError={() => setFailed(logo)} />}
    <span><strong>{operator.name}</strong><small>{mode === 'aereo' ? 'Operación aérea' : 'Operación terrestre'}</small></span>
  </div>
}
