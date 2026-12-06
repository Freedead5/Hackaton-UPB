export function Brand({ className = '' }: { className?: string }) {
  return <span className={`brand ${className}`}>
    <img src="/brand/smartlocker-isotipo.svg" alt="" aria-hidden="true" />
    <span><strong>SmartLocker</strong> <small>Bimodal &amp; Aéreo</small></span>
  </span>
}
