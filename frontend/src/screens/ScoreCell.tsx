import type { Scored } from '../api'

export function ScoreCell({ row }: { row: Pick<Scored, 'total' | 'gate'> }) {
  return (
    <span className={row.gate === 'fail' ? 'neg' : row.gate === 'not_enough_data' ? 'muted' : undefined}>
      {row.gate === 'not_enough_data' ? '–' : `${row.total}/30`}
    </span>
  )
}
