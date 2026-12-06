export function Brand({ className = '', onDark = false }: { className?: string; onDark?: boolean }) {
  return <span className={`brand ${className}`}>
    <img className="brand-logo"
      src={onDark ? '/brand/smartlocker-logo-dark-background.svg' : '/brand/smartlocker-logo.svg'}
      alt="SmartLocker Bimodal" />
  </span>
}
