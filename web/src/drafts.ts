import { useCallback, useEffect, useRef, useState } from 'react'
import { ApiError, deleteDraft, getDraft, putDraft, type Account, type ServerDraft } from './api'
import {
  draftBase,
  draftMeta,
  forgetLocalDraft,
  loadDraft,
  saveDraft,
  setDraftBase,
  setDraftMeta,
  withDefaults,
  type Blueprint,
  type DraftMeta,
} from './blueprint'
import { merge3 } from './merge'

const SAVE_AFTER_MS = 1200
const MAX_RETRIES = 3

function ownerOf(account: Account): string {
  return account.slack_id || account.email || account.name
}

/** What the person is told after a merge (null: nothing worth saying). */
export type MergeNotice = { conflicts: string[] } | null

/**
 * The draft blueprint, kept in this browser and on the server so it follows
 * the account between devices, with edits from two devices merged.
 *
 * Every save says which server copy it builds on. If another device saved in
 * between, the server answers with its copy, and this browser merges the two
 * against the copy they both started from (see merge.ts): changes from both
 * sides are kept; a field changed on both keeps this device's value and is
 * reported. The merge is saved again on top of the server's copy.
 */
export function useDraft(account: Account | null, defaults: Blueprint | null) {
  const [bp, setBpState] = useState<Blueprint | null>(null)
  const [synced, setSynced] = useState<'saved' | 'saving' | 'offline'>('saved')
  const [notice, setNotice] = useState<MergeNotice>(null)
  const latest = useRef<Blueprint | null>(null) // the newest value, for merges mid-typing
  const ready = useRef(false)
  const adopting = useRef(false) // the next change came from the server: don't send it back
  const dirty = useRef(false)
  const timer = useRef<number | undefined>(undefined)
  const owner = account ? ownerOf(account) : ''

  const meta = useCallback((): DraftMeta => {
    const m = draftMeta()
    return m && m.owner === owner ? m : { owner, editedAt: 0, syncedAt: 0, syncedIso: null }
  }, [owner])

  const remember = useCallback(
    (server: ServerDraft | null, editedAt?: number) => {
      const at = server ? Date.parse(server.updated_at) : 0
      setDraftBase(server ? server.blueprint : null)
      setDraftMeta({ owner, editedAt: editedAt ?? meta().editedAt, syncedAt: at, syncedIso: server?.updated_at ?? null })
    },
    [owner, meta],
  )

  const show = useCallback((value: Blueprint, fromServer: boolean) => {
    adopting.current = fromServer
    latest.current = value
    setBpState(value)
  }, [])

  /** Merge this device's copy with a newer server copy; returns the result. */
  const mergeWith = useCallback(
    (server: ServerDraft): Blueprint => {
      if (!defaults) throw new Error('no defaults')
      const local = latest.current ?? defaults
      const { value, conflicts } = merge3(draftBase(), local, server.blueprint)
      const merged = withDefaults(value as Partial<Blueprint>, defaults)
      remember(server, Date.now())
      setNotice({ conflicts })
      show(merged, true)
      return merged
    },
    [defaults, remember, show],
  )

  const push = useCallback(
    async (value: Blueprint, keepalive = false) => {
      setSynced('saving')
      let next = value
      for (let attempt = 0; attempt <= MAX_RETRIES; attempt++) {
        try {
          const saved = await putDraft(next, meta().syncedIso, keepalive)
          remember({ ...saved, blueprint: next })
          if (latest.current === next) dirty.current = false
          setSynced('saved')
          return
        } catch (err) {
          const server = err instanceof ApiError && err.status === 409 ? (err.body.draft as ServerDraft | null) : null
          if (!server || keepalive) break
          next = mergeWith(server) // another device saved in between: merge, then save on top
        }
      }
      setSynced('offline')
    },
    [meta, remember, mergeWith],
  )

  // Signed out: stop. Nothing more is sent, and the next sign-in loads afresh.
  useEffect(() => {
    if (account) return
    window.clearTimeout(timer.current)
    ready.current = false
    dirty.current = false
    latest.current = null
    setBpState(null)
  }, [account])

  // Load: this browser's copy (if it's this account's) against the server's.
  useEffect(() => {
    if (!account || !defaults || ready.current) return
    const stored = draftMeta()
    if (stored && stored.owner !== owner) forgetLocalDraft() // someone else's, from before
    const m = meta()
    const local = stored?.owner === owner ? loadDraft(defaults) : null
    let cancelled = false
    getDraft()
      .then((server) => {
        if (cancelled) return
        ready.current = true
        const localEdited = !!local && m.editedAt > m.syncedAt
        const serverMoved = !!server && server.updated_at !== m.syncedIso
        if (server && (!local || !localEdited)) {
          remember(server, Date.parse(server.updated_at))
          show(withDefaults(server.blueprint, defaults), true)
        } else if (server && localEdited && serverMoved) {
          latest.current = local
          const merged = mergeWith(server)
          dirty.current = true
          void push(merged)
        } else {
          show(local ?? structuredClone(defaults), true)
          if (localEdited) {
            dirty.current = true
            void push(local!)
          }
        }
      })
      .catch(() => {
        if (cancelled) return
        ready.current = true
        show(local ?? structuredClone(defaults), true)
        setSynced('offline')
      })
    return () => {
      cancelled = true
    }
  }, [account, defaults, owner, meta, remember, show, mergeWith, push])

  // The latest helpers, for effects that must run on edits only (not when a
  // settings reload hands the hook new callbacks).
  const pushRef = useRef(push)
  const metaRef = useRef(meta)
  pushRef.current = push
  metaRef.current = meta

  // Every edit: save here now, and on the server once typing stops.
  const signedIn = !!account
  useEffect(() => {
    if (!bp || !ready.current || !signedIn) return
    saveDraft(bp)
    if (adopting.current) {
      adopting.current = false
      return
    }
    dirty.current = true
    setDraftMeta({ ...metaRef.current(), editedAt: Date.now() })
    window.clearTimeout(timer.current)
    timer.current = window.setTimeout(() => void pushRef.current(bp), SAVE_AFTER_MS)
    return () => window.clearTimeout(timer.current)
  }, [bp, signedIn])

  // Back to this tab: take a newer copy from another device (merging if this
  // tab has edits of its own waiting).
  useEffect(() => {
    if (!account || !defaults) return
    const pull = () => {
      if (document.visibilityState !== 'visible' || !ready.current) return
      getDraft()
        .then((server) => {
          if (!server || server.updated_at === meta().syncedIso) return
          if (dirty.current) {
            const merged = mergeWith(server)
            void push(merged)
          } else {
            remember(server, Date.parse(server.updated_at))
            show(withDefaults(server.blueprint, defaults), true)
          }
        })
        .catch(() => undefined)
    }
    document.addEventListener('visibilitychange', pull)
    window.addEventListener('focus', pull)
    return () => {
      document.removeEventListener('visibilitychange', pull)
      window.removeEventListener('focus', pull)
    }
  }, [account, defaults, meta, mergeWith, push, remember, show])

  // Leaving with an unsaved edit: send it now rather than lose it.
  useEffect(() => {
    const flush = () => {
      if (ready.current && dirty.current && latest.current) void push(latest.current, true)
    }
    window.addEventListener('pagehide', flush)
    return () => window.removeEventListener('pagehide', flush)
  }, [push])

  /** A person's edit. */
  const setBp = useCallback((next: Blueprint | ((prev: Blueprint | null) => Blueprint | null)) => {
    setBpState((prev) => {
      const value = typeof next === 'function' ? next(prev) : next
      latest.current = value
      return value
    })
  }, [])

  /** Start the draft over from `value` everywhere (New backend, Start over,
   *  opening an old backend): no merging with what was there. */
  const replace = useCallback(
    (value: Blueprint) => {
      window.clearTimeout(timer.current)
      dirty.current = false
      deleteDraft()
        .catch(() => undefined)
        .finally(() => {
          remember(null, Date.now())
          setBp(value)
        })
    },
    [remember, setBp],
  )

  const clearNotice = useCallback(() => setNotice(null), [])

  return { bp, setBp, replace, synced, notice, clearNotice }
}
