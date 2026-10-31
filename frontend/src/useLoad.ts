import { useCallback, useEffect, useState } from 'react'

export type Loaded<T> = { data?: T; error?: string; loading: boolean; reload: () => void }

/** Runs `load` on mount (and on reload), keeping the last good data while reloading. */
export function useLoad<T>(load: () => Promise<T>): Loaded<T> {
  const [data, setData] = useState<T>()
  const [error, setError] = useState<string>()
  const [loading, setLoading] = useState(true)
  const [version, setVersion] = useState(0)

  useEffect(() => {
    let current = true
    setLoading(true)
    load()
      .then((result) => { if (current) { setData(result); setError(undefined) } })
      .catch((reason: Error) => { if (current) setError(reason.message) })
      .finally(() => { if (current) setLoading(false) })
    return () => { current = false }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [version])

  return { data, error, loading, reload: useCallback(() => setVersion((v) => v + 1), []) }
}
