import type { Axes } from '../api'
import { AXIS_LABELS } from '../format'
const ORDER: (keyof Axes)[] = ['value', 'growth', 'past', 'health', 'dividends']

/** The five axes as a pentagon, 0 to 6 checks each, drawn in ink on the ruled ground. */
export function Snowflake({ axes, size = 260, failed = false }: { axes: Axes; size?: number; failed?: boolean }) {
  const centre = size / 2
  const radius = size / 2 - 46
  const point = (i: number, scale: number) => {
    const angle = -Math.PI / 2 + (i * 2 * Math.PI) / ORDER.length
    return [centre + Math.cos(angle) * radius * scale, centre + Math.sin(angle) * radius * scale]
  }
  const ring = (scale: number) => ORDER.map((_, i) => point(i, scale).join(',')).join(' ')
  const shape = ORDER.map((axis, i) => point(i, axes[axis] / 6).join(',')).join(' ')
  return (
    <svg width={size} height={size} viewBox={`0 0 ${size} ${size}`} role="img"
      aria-label={ORDER.map((a) => `${AXIS_LABELS[a]} ${axes[a]} of 6`).join(', ')}>
      {[1 / 3, 2 / 3, 1].map((s) => (
        <polygon key={s} points={ring(s)} fill="none" stroke="var(--rule)" strokeWidth={1} />
      ))}
      {ORDER.map((_, i) => {
        const [x, y] = point(i, 1)
        return <line key={i} x1={centre} y1={centre} x2={x} y2={y} stroke="var(--rule)" strokeWidth={1} />
      })}
      <polygon points={shape} fill={failed ? 'var(--neg)' : 'var(--ink)'} fillOpacity={0.14}
        stroke={failed ? 'var(--neg)' : 'var(--ink)'} strokeWidth={2} strokeLinejoin="round" />
      {ORDER.map((axis, i) => {
        const [x, y] = point(i, 1.22)
        return (
          <text key={axis} x={x} y={y} textAnchor="middle" dominantBaseline="middle"
            style={{ font: '600 11px var(--sans)', fill: 'var(--ink-2)' }}>
            {AXIS_LABELS[axis]} {axes[axis]}
          </text>
        )
      })}
    </svg>
  )
}
