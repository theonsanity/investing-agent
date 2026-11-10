import type { SecondOpinion } from '../api'
import { pct } from '../format'

const upside = (d: string) => Number(d) >= 0 ? `${pct(d)} below` : `${pct(String(-Number(d)))} above`

/** What SWS and the analysts each say about the price, for a tooltip. */
export function opinionText(o: SecondOpinion): string {
  const lines = []
  if (o.sws?.discount_pct != null) lines.push(`SWS: ${upside(o.sws.discount_pct)} its fair value (export ${o.sws.pulled_on}${o.sws.stale ? ', stale' : ''})`)
  if (o.analyst_discount_pct != null) lines.push(`Analysts: ${upside(o.analyst_discount_pct)} their mean target`)
  if (o.disagree) lines.push('⚠ They disagree by 25 points or more: check why before acting.')
  return lines.join('\n')
}

/** The SWS snowflake total next to the app's own score, flagged when they differ a lot. */
export function SwsCell({ row, appTotal }: { row: SecondOpinion; appTotal: number }) {
  const s = row.sws
  if (!s) return <span className="muted" title="No SWS export row for this company yet (upload one on Inputs)">–</span>
  const gap = Math.abs(s.total - appTotal) >= 6
  const flake = `value ${s.snowflake.value} · future ${s.snowflake.future} · past ${s.snowflake.past} · health ${s.snowflake.health} · dividends ${s.snowflake.dividends}`
  return (
    <span title={`SWS snowflake: ${flake}${gap ? '\n⚠ 6 points or more away from the app\'s score' : ''}\n${opinionText(row)}`}
      className={s.stale ? 'muted' : undefined}>
      {s.total}/30{gap ? ' ⚠' : ''}
    </span>
  )
}
