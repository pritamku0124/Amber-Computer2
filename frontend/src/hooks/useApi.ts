import { useCallback, useEffect, useLayoutEffect, useRef, useState } from 'react'

/**
 * Load data from an async function; exposes loading / error / data and a reload().
 * `key` identifies WHAT is loaded (e.g. a request id): when it changes, data is fetched again.
 * State is only updated inside the promise callbacks (never synchronously in the effect), and a
 * response that arrives after the key changed is ignored, so a slow old request can't overwrite new data.
 */
export function useApi<T>(load: () => Promise<T>, key = '') {
  const [data, setData] = useState<T | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [loading, setLoading] = useState(true)
  const loadRef = useRef(load)
  // Keep the latest loader without re-running the effect on every render.
  // A layout effect runs before normal effects, so the fetch below always sees the current loader.
  useLayoutEffect(() => {
    loadRef.current = load
  })
  const generation = useRef(0)

  const fetchNow = useCallback(() => {
    const mine = ++generation.current
    return loadRef.current().then(
      (result) => {
        if (mine === generation.current) {
          setData(result)
          setError(null)
        }
      },
      (e: unknown) => {
        if (mine === generation.current) setError(e instanceof Error ? e.message : String(e))
      },
    ).finally(() => {
      if (mine === generation.current) setLoading(false)
    })
  }, [])

  useEffect(() => {
    void fetchNow()
  }, [fetchNow, key])

  const reload = useCallback(async () => {
    setLoading(true) // an event handler, not an effect: fine
    await fetchNow()
  }, [fetchNow])

  return { data, error, loading, reload }
}

/** Track an action (button click) that calls the API: busy flag + error message. */
export function useAction() {
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const run = useCallback(async <T,>(fn: () => Promise<T>): Promise<T | undefined> => {
    setBusy(true)
    setError(null)
    try {
      return await fn()
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e))
      return undefined
    } finally {
      setBusy(false)
    }
  }, [])
  return { busy, error, run, setError }
}
