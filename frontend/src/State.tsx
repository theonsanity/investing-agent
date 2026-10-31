import type { Loaded } from './useLoad'

/** Loading and error lines in the page's own voice; renders children once data exists. */
export function State<T>({ of, what, children }: {
  of: Loaded<T>; what: string; children: (data: T) => React.ReactNode
}) {
  if (of.error) return <p className="state error">Could not load {what}: {of.error}</p>
  if (!of.data) return <p className="state loading">Loading {what}…</p>
  return <>{children(of.data)}</>
}
