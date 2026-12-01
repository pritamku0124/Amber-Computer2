// Display helpers: one place for money, dates and labels so every screen formats them the same way.

export function money(value: number | null | undefined, currency = 'INR'): string {
  if (value === null || value === undefined) return '—'
  return new Intl.NumberFormat('en-IN', { style: 'currency', currency, maximumFractionDigits: 2 }).format(value)
}

export function pct(value: number | null | undefined, digits = 0): string {
  if (value === null || value === undefined) return '—'
  return `${(value * 100).toFixed(digits)}%`
}

export function dateTime(value: string | null | undefined): string {
  if (!value) return '—'
  const d = new Date(value.endsWith('Z') || value.includes('+') ? value : `${value}Z`)
  return d.toLocaleString('en-IN', { dateStyle: 'medium', timeStyle: 'short' })
}

export function dateOnly(value: string | null | undefined): string {
  if (!value) return '—'
  return new Date(value).toLocaleDateString('en-IN', { dateStyle: 'medium' })
}

/** "energy_star_rating" -> "Energy star rating" */
export function label(snake: string): string {
  const s = snake.replace(/_/g, ' ')
  return s.charAt(0).toUpperCase() + s.slice(1)
}

export function ms(value: number | null | undefined): string {
  if (value === null || value === undefined) return '—'
  if (value < 1) return '<1 ms'
  return value < 1000 ? `${value} ms` : `${(value / 1000).toFixed(1)} s`
}
