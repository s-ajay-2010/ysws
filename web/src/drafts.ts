import { useCallback, useEffect, useRef, useState } from 'react'
import { getDraft, putDraft, type Account } from './api'
import { draftMeta, forgetLocalDraft, loadDraft, saveDraft, setDraftMeta, withDefaults, type Blueprint } from './blueprint'

const SAVE_AFTER_MS = 1200

function ownerOf(account: Account): string {
  return account.slack_id || account.email || account.name
}

/**
 * The draft blueprint, kept in this browser and on the server so it follows
 * the account between devices.
 *
 * On load the newer copy wins (this browser's edit time against the server's
 * save time). Edits save locally at once and to the server a moment after
 * typing stops. Coming back to the tab pulls a newer copy saved elsewhere,
 * unless this tab has edits of its own still waiting to save. The latest save
 * wins; there's no merging.
 */
export function useDraft(account: Account | null, defaults: Blueprint | null) {
  const [bp, setBp] = useState<Blueprint | null>(null)
  const [synced, setSynced] = useState<'saved' | 'saving' | 'offline'>('saved')
  const ready = useRef(false) // loaded: from here on, changes are the person's edits
  const adopting = useRef(false) // the next change came from the server: don't send it back
  const dirty = useRef(false)
  const timer = useRef<number | undefined>(undefined)
  const owner = account ? ownerOf(account) : ''

  // Load: this browser's copy (if it's this account's) against the server's.
  useEffect(() => {
    if (!account || !defaults || ready.current) return
    const meta = draftMeta()
    const local = meta && meta.owner !== owner ? null : loadDraft(defaults)
    if (meta && meta.owner !== owner) forgetLocalDraft() // someone else's, from before
    const editedAt = meta?.owner === owner ? meta.editedAt : 0
    let cancelled = false
    getDraft()
      .then((server) => {
        if (cancelled) return
        const serverAt = server ? Date.parse(server.updated_at) : 0
        if (server && (!local || serverAt >= editedAt)) {
          adopting.current = true
          setBp(withDefaults(server.blueprint, defaults))
          setDraftMeta({ owner, editedAt: serverAt, syncedAt: serverAt })
        } else {
          setBp(local ?? structuredClone(defaults))
          setDraftMeta({ owner, editedAt, syncedAt: serverAt })
          if (local) dirty.current = true // newer here: send it up
        }
        ready.current = true
      })
      .catch(() => {
        if (cancelled) return
        setBp(local ?? structuredClone(defaults))
        setSynced('offline')
        ready.current = true
      })
    return () => {
      cancelled = true
    }
  }, [account, defaults, owner])

  const push = useCallback(
    (value: Blueprint, keepalive = false) => {
      setSynced('saving')
      putDraft(value, keepalive)
        .then((saved) => {
          const at = Date.parse(saved.updated_at)
          const meta = draftMeta()
          setDraftMeta({ owner, editedAt: meta?.editedAt ?? at, syncedAt: at })
          dirty.current = false
          setSynced('saved')
        })
        .catch(() => setSynced('offline'))
    },
    [owner],
  )

  // Every change: save here now, and on the server once typing stops.
  useEffect(() => {
    if (!bp || !ready.current) return
    saveDraft(bp)
    if (adopting.current) {
      adopting.current = false
      return
    }
    dirty.current = true
    const meta = draftMeta()
    setDraftMeta({ owner, editedAt: Date.now(), syncedAt: meta?.syncedAt ?? 0 })
    window.clearTimeout(timer.current)
    timer.current = window.setTimeout(() => push(bp), SAVE_AFTER_MS)
    return () => window.clearTimeout(timer.current)
  }, [bp, owner, push])

  // Back to this tab: take a newer copy saved on another device.
  useEffect(() => {
    if (!account || !defaults) return
    const pull = () => {
      if (document.visibilityState !== 'visible' || !ready.current || dirty.current) return
      getDraft()
        .then((server) => {
          const meta = draftMeta()
          const serverAt = server ? Date.parse(server.updated_at) : 0
          if (!server || serverAt <= (meta?.syncedAt ?? 0) || dirty.current) return
          adopting.current = true
          setBp(withDefaults(server.blueprint, defaults))
          setDraftMeta({ owner, editedAt: serverAt, syncedAt: serverAt })
        })
        .catch(() => undefined)
    }
    document.addEventListener('visibilitychange', pull)
    window.addEventListener('focus', pull)
    return () => {
      document.removeEventListener('visibilitychange', pull)
      window.removeEventListener('focus', pull)
    }
  }, [account, defaults, owner])

  // Leaving with an unsaved edit: send it now rather than lose it.
  useEffect(() => {
    const flush = () => {
      if (dirty.current && bp) push(bp, true)
    }
    window.addEventListener('pagehide', flush)
    return () => window.removeEventListener('pagehide', flush)
  }, [bp, push])

  return { bp, setBp, synced }
}
