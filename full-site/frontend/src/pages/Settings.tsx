import { useMutation } from '@tanstack/react-query'
import { CheckCircle2, LogOut, Timer } from 'lucide-react'
import { useState, type FormEvent } from 'react'
import { Avatar } from '../components/Layout'
import { Modal } from '../components/Modal'
import { useToast } from '../components/Toast'
import { Button, ButtonLink, Card, ErrorNote, Field, inputClass, PageHeader } from '../components/ui'
import { api, hackatimeConnectUrl } from '../lib/api'
import { useRefreshSession, useSession } from '../lib/session'

export default function SettingsPage() {
  const { user } = useSession()
  const refresh = useRefreshSession()
  const toast = useToast()
  const [name, setName] = useState(user?.display_name ?? '')
  const [disconnecting, setDisconnecting] = useState(false)

  const saveName = useMutation({
    mutationFn: () => api('me', { method: 'PATCH', json: { display_name: name } }),
    onSuccess: () => {
      refresh()
      toast('Name updated.')
    },
  })
  const disconnect = useMutation({
    mutationFn: () => api('hackatime/disconnect', { method: 'POST' }),
    onSuccess: () => {
      setDisconnecting(false)
      refresh()
      toast('Hackatime disconnected.')
    },
  })
  const signOut = useMutation({
    mutationFn: () => api('/api/v1/auth/logout', { method: 'POST' }),
    onSettled: () => {
      window.location.href = '/app/'
    },
  })
  if (!user) return null

  const submit = (e: FormEvent) => {
    e.preventDefault()
    saveName.mutate()
  }

  return (
    <div className="max-w-2xl">
      <PageHeader title="Settings" />
      <div className="space-y-6">
        <Card>
          <div className="mb-6 flex items-center gap-4">
            <Avatar name={user.display_name} url={user.avatar_url} size="size-14" />
            <div>
              <p className="font-semibold">{user.display_name || 'No name yet'}</p>
              <p className="text-sm text-stone-500">{user.email}</p>
            </div>
          </div>
          <form onSubmit={submit} className="space-y-4">
            <Field label="Display name" hint="Shown to reviewers and on your orders.">
              <input className={inputClass} value={name} onChange={(e) => setName(e.target.value)} maxLength={150} required />
            </Field>
            <ErrorNote error={saveName.error} />
            <Button type="submit" loading={saveName.isPending} disabled={!name.trim() || name === user.display_name}>
              Save
            </Button>
          </form>
        </Card>

        <Card>
          <div className="flex items-start gap-4">
            <span className="grid size-11 shrink-0 place-items-center rounded-2xl bg-orange-50 text-orange-600">
              <Timer className="size-5" />
            </span>
            <div className="flex-1">
              <p className="font-semibold">Hackatime</p>
              {user.hackatime_connected ? (
                <p className="mt-1 flex items-center gap-1.5 text-sm text-emerald-700">
                  <CheckCircle2 className="size-4" /> Connected. Your coding time counts towards your projects.
                </p>
              ) : (
                <p className="mt-1 text-sm text-stone-500">Connect it so the hours you code count towards your projects.</p>
              )}
            </div>
            {user.hackatime_connected ? (
              <Button variant="secondary" size="sm" onClick={() => setDisconnecting(true)}>
                Disconnect
              </Button>
            ) : (
              <ButtonLink href={hackatimeConnectUrl('/app/settings')} size="sm">
                Connect
              </ButtonLink>
            )}
          </div>
        </Card>

        <Card>
          <p className="font-semibold">Hack Club account</p>
          <p className="mt-1 text-sm text-stone-500">
            Your email, Slack link and verification come from Hack Club Auth. Change them at{' '}
            <a className="text-orange-700 underline" href="https://auth.hackclub.com">
              auth.hackclub.com
            </a>
            , then sign in again.
          </p>
          <dl className="mt-4 grid grid-cols-2 gap-3 text-sm">
            <div>
              <dt className="text-stone-500">Slack</dt>
              <dd className="font-medium">{user.slack_id ? 'Linked' : 'Not linked'}</dd>
            </div>
            <div>
              <dt className="text-stone-500">Verification</dt>
              <dd className="font-medium capitalize">{user.verification_status || 'Unknown'}</dd>
            </div>
          </dl>
        </Card>

        <Button variant="danger" onClick={() => signOut.mutate()} loading={signOut.isPending}>
          <LogOut className="size-4" /> Sign out
        </Button>
      </div>

      <Modal open={disconnecting} onClose={() => setDisconnecting(false)} title="Disconnect Hackatime?">
        <p className="text-stone-600">New time won’t be counted until you connect again. Projects you already shipped aren’t affected.</p>
        <div className="mt-4">
          <ErrorNote error={disconnect.error} />
        </div>
        <div className="mt-6 flex justify-end gap-2">
          <Button variant="ghost" onClick={() => setDisconnecting(false)}>
            Cancel
          </Button>
          <Button variant="danger" onClick={() => disconnect.mutate()} loading={disconnect.isPending}>
            Disconnect
          </Button>
        </div>
      </Modal>
    </div>
  )
}
