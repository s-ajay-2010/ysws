import { useQuery, useQueryClient } from '@tanstack/react-query'
import { createContext, useContext, useEffect, type ReactNode } from 'react'
import { api, ApiError, setCsrfToken, type Session } from './api'
import { useToast } from '../components/Toast'

const SessionContext = createContext<Session | null>(null)

async function fetchSession(): Promise<Session> {
  try {
    return await api<Session>('session')
  } catch (error) {
    // A banned or disabled account is signed out by the server on this very
    // request; the next call comes back as a visitor.
    if (error instanceof ApiError && error.status === 403) return api<Session>('session')
    throw error
  }
}

export function SessionProvider({ children }: { children: ReactNode }) {
  const toast = useToast()
  const query = useQuery({ queryKey: ['session'], queryFn: fetchSession, staleTime: 30_000 })

  useEffect(() => {
    if (!query.data) return
    setCsrfToken(query.data.csrf_token)
    document.title = query.data.program.name
    for (const message of query.data.messages) {
      toast(message.text, message.level === 'error' ? 'error' : 'success')
    }
  }, [query.data, toast])

  if (query.isPending) {
    return (
      <div className="grid min-h-screen place-items-center text-stone-400">
        <span className="size-8 animate-spin rounded-full border-4 border-stone-200 border-t-orange-500" />
      </div>
    )
  }
  if (query.isError) {
    return (
      <div className="grid min-h-screen place-items-center p-6 text-center">
        <div>
          <p className="text-lg font-semibold">We couldn’t reach the server.</p>
          <p className="mt-1 text-stone-500">Check your connection, then try again.</p>
          <button
            className="mt-4 rounded-full bg-stone-900 px-5 py-2 text-white"
            onClick={() => query.refetch()}
          >
            Retry
          </button>
        </div>
      </div>
    )
  }
  return <SessionContext.Provider value={query.data}>{children}</SessionContext.Provider>
}

export function useSession(): Session {
  const session = useContext(SessionContext)
  if (!session) throw new Error('useSession outside SessionProvider')
  return session
}

/** Re-read the session (balance, Hackatime state) after something changed it. */
export function useRefreshSession() {
  const client = useQueryClient()
  return () => client.invalidateQueries({ queryKey: ['session'] })
}
