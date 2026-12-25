import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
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

type Updater = Blueprint | ((prev: Blueprint | null) => Blueprint | null)

/**
 * The draft blueprint, kept in this browser and on the server so it follows
 * the account between devices, with edits from two devices merged.
 *
 * Two ways in: the person's edits (`setBp`), which are saved here at once and
 * to the server a moment after typing stops; and copies from the server
 * (`show`), which are only displayed. Every save says which server copy it
 * builds on. If another device saved in between, the server answers with its
 * copy, and this browser merges the two against the copy they both started
 * from (see merge.ts): changes from both sides are kept; a field changed on
 * both keeps this device's value and is reported. The merge is then saved.
 */
export function useDraft(account: Account | null, defaults: Blueprint | null) {
  const [bp, setBpState] = useState<Blueprint | null>(null)
  const [synced, setSynced] = useState<'saved' | 'saving' | 'offline'>('saved')
  const [notice, setNotice] = useState<MergeNotice>(null)
  const latest = useRef<Blueprint | null>(null) // the newest value, for merges mid-typing
  const ready = useRef(false) // loaded for this account
  const dirty = useRef(false) // edits not yet on the server
  const timer = useRef<number | undefined>(undefined)
  // What the stable helpers below read; refreshed every render.
  const env = useRef({ owner: '', id: 0, defaults: null as Blueprint | null })
  env.current = { owner: account ? ownerOf(account) : '', id: account?.id ?? 0, defaults }

  const sync = useMemo(() => {
    const meta = (): DraftMeta => {
      const { owner } = env.current
      const m = draftMeta()
      return m && m.owner === owner ? m : { owner, editedAt: 0, syncedAt: 0, syncedIso: null }
    }
    /** Note the server copy this browser now agrees with (the next merge's base). */
    const remember = (server: ServerDraft | null, editedAt = meta().editedAt) => {
      setDraftBase(server ? server.blueprint : null)
      setDraftMeta({
        owner: env.current.owner,
        editedAt,
        syncedAt: server ? Date.parse(server.updated_at) : 0,
        syncedIso: server?.updated_at ?? null,
      })
    }
    /** Display a value without sending it anywhere. */
    const show = (value: Blueprint) => {
      latest.current = value
      saveDraft(value)
      setBpState(value)
    }
    const adopt = (server: ServerDraft) => {
      remember(server, Date.parse(server.updated_at))
      show(withDefaults(server.blueprint, env.current.defaults!))
    }
    /** This device's copy merged with a newer server copy (shown, not yet saved). */
    const merge = (server: ServerDraft, local: Blueprint): Blueprint => {
      const { value, conflicts } = merge3(draftBase(), local, server.blueprint)
      const merged = withDefaults(value as Partial<Blueprint>, env.current.defaults!)
      remember(server, Date.now())
      setNotice({ conflicts })
      show(merged)
      dirty.current = true
      return merged
    }
    const push = async (value: Blueprint, keepalive = false) => {
      // The account this edit was made under. If the browser has since signed
      // in as someone else, the server refuses (401) and the app reloads.
      const id = env.current.id
      if (!id) return
      setSynced('saving')
      let next = value
      for (let attempt = 0; attempt <= MAX_RETRIES; attempt++) {
        try {
          const saved = await putDraft(id, next, meta().syncedIso, keepalive)
          remember({ blueprint: next, updated_at: saved.updated_at })
          if (latest.current === next) dirty.current = false
          setSynced('saved')
          return
        } catch (err) {
          const server = err instanceof ApiError && err.status === 409 ? (err.body.draft as ServerDraft | null) : null
          if (!server || keepalive) break
          next = merge(server, latest.current ?? next) // another device saved in between
        }
      }
      setSynced('offline')
    }
    /** A person's edit: saved here now, on the server once typing stops. */
    const edit = (next: Updater) => {
      const value = typeof next === 'function' ? next(latest.current) : next
      if (!value) return
      show(value)
      if (!ready.current) return
      dirty.current = true
      setDraftMeta({ ...meta(), editedAt: Date.now() })
      window.clearTimeout(timer.current)
      timer.current = window.setTimeout(() => void push(latest.current!), SAVE_AFTER_MS)
    }
    return { meta, remember, show, adopt, merge, push, edit }
  }, [])

  // Signed out, or signed in as someone else: drop everything this tab held
  // (including unsent edits) so the next account starts from its own draft.
  const who = account?.id ?? 0
  const signedIn = who !== 0
  useEffect(() => {
    window.clearTimeout(timer.current)
    ready.current = false
    dirty.current = false
    latest.current = null
    setBpState(null)
  }, [who])

  // Load: this browser's copy (if it's this account's) against the server's.
  useEffect(() => {
    if (!who || !defaults || ready.current) return
    const owner = env.current.owner
    const stored = draftMeta()
    if (stored && stored.owner !== owner) forgetLocalDraft() // someone else's, from before
    const m = sync.meta()
    const local = stored?.owner === owner ? loadDraft(defaults) : null
    let cancelled = false
    getDraft(who)
      .then((server) => {
        if (cancelled) return
        ready.current = true
        const localEdited = !!local && m.editedAt > m.syncedAt
        if (server && !localEdited) sync.adopt(server)
        else if (server && server.updated_at !== m.syncedIso) void sync.push(sync.merge(server, local!))
        else {
          sync.show(local ?? structuredClone(defaults))
          if (localEdited) {
            dirty.current = true
            void sync.push(local!)
          }
        }
      })
      .catch(() => {
        if (cancelled) return
        ready.current = true
        sync.show(local ?? structuredClone(defaults))
        setSynced('offline')
      })
    return () => {
      cancelled = true
    }
  }, [who, defaults, sync])

  // Back to this tab: take a newer copy from another device (merging if this
  // tab has edits of its own waiting). One request at a time.
  useEffect(() => {
    if (!signedIn) return
    let pulling = false
    const pull = () => {
      if (document.visibilityState !== 'visible' || !ready.current || pulling) return
      pulling = true
      getDraft(env.current.id)
        .then((server) => {
          if (!server || server.updated_at === sync.meta().syncedIso) return
          if (dirty.current) void sync.push(sync.merge(server, latest.current!))
          else sync.adopt(server)
        })
        .catch(() => undefined)
        .finally(() => {
          pulling = false
        })
    }
    document.addEventListener('visibilitychange', pull)
    return () => document.removeEventListener('visibilitychange', pull)
  }, [signedIn, sync])

  // Leaving with an unsaved edit: send it now rather than lose it.
  useEffect(() => {
    const flush = () => {
      if (ready.current && dirty.current && latest.current) void sync.push(latest.current, true)
    }
    window.addEventListener('pagehide', flush)
    return () => window.removeEventListener('pagehide', flush)
  }, [sync])

  /** Start the draft over from `value` everywhere (New backend, Start over,
   *  opening an old backend): no merging with what was there. */
  const replace = useCallback(
    (value: Blueprint) => {
      window.clearTimeout(timer.current)
      dirty.current = false
      deleteDraft(env.current.id)
        .catch(() => undefined)
        .finally(() => {
          sync.remember(null, Date.now())
          sync.edit(value)
        })
    },
    [sync],
  )
  const clearNotice = useCallback(() => setNotice(null), [])

  return { bp, setBp: sync.edit, replace, synced, notice, clearNotice }
}
