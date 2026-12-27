import { useCallback, useEffect, useRef, useState, useSyncExternalStore } from 'react'

export interface Async<T> {
  data: T | undefined
  error: Error | undefined
  loading: boolean
}

/** Run an async loader when `deps` change. Keeps the previous data while refetching. */
export function useAsync<T>(load: () => Promise<T>, deps: unknown[]): Async<T> {
  const [state, setState] = useState<Async<T>>({ data: undefined, error: undefined, loading: true })
  useEffect(() => {
    let cancelled = false
    setState((s) => ({ ...s, loading: true, error: undefined }))
    load().then(
      (data) => !cancelled && setState({ data, error: undefined, loading: false }),
      (error: Error) => !cancelled && setState((s) => ({ ...s, error, loading: false })),
    )
    return () => {
      cancelled = true
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, deps)
  return state
}

export function useDebounced<T>(value: T, ms = 250): T {
  const [v, setV] = useState(value)
  useEffect(() => {
    const t = setTimeout(() => setV(value), ms)
    return () => clearTimeout(t)
  }, [value, ms])
  return v
}

/** Whether a CSS media query matches. Updates on resize and rotation. */
export function useMediaQuery(query: string): boolean {
  const subscribe = useCallback((onChange: () => void) => {
    const m = window.matchMedia(query)
    m.addEventListener('change', onChange)
    return () => m.removeEventListener('change', onChange)
  }, [query])
  return useSyncExternalStore(subscribe, () => window.matchMedia(query).matches)
}

/** Phone-sized screens: below Tailwind's sm breakpoint (640px). */
export const usePhone = () => useMediaQuery('(max-width: 639.98px)')
/** Touch screens can't hover, so help text says tap there. */
export const useCanHover = () => useMediaQuery('(hover: hover)')

/**
 * A callback ref and the current width of the element it's attached to (0 until it
 * mounts), for SVG charts that draw at an exact pixel width. Attach it to a wrapper
 * without padding. Kept current with a ResizeObserver (rotation, window resizes).
 */
export function useWidth(): [(el: HTMLElement | null) => void, number] {
  const [width, setWidth] = useState(0)
  const observer = useRef<ResizeObserver | null>(null)
  const ref = useCallback((el: HTMLElement | null) => {
    observer.current?.disconnect()
    observer.current = null
    if (!el) return
    setWidth(el.clientWidth)
    observer.current = new ResizeObserver(([entry]) => setWidth(Math.floor(entry.contentRect.width)))
    observer.current.observe(el)
  }, [])
  return [ref, width]
}

export const pct = (p: number, digits = 0) => `${(p * 100).toFixed(digits)}%`
export const pts = (x: number) => x.toFixed(1)
/** "vs DET" at home, "@ DET" away. */
export const versus = (g: { opponent: string | null; away?: boolean | null }) =>
  `${g.away ? '@' : 'vs'} ${g.opponent ?? '?'}`
