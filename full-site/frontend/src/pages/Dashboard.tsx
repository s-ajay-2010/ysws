import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Check, ChevronRight, Clock, FolderPlus, ImageIcon, Plus, Trophy, Wallet } from 'lucide-react'
import { useState, type FormEvent } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { Modal } from '../components/Modal'
import { Badge, Button, ButtonLink, Card, EmptyState, ErrorNote, Field, inputClass, PageHeader, Spinner } from '../components/ui'
import { api, hackatimeConnectUrl, type Page, type Project } from '../lib/api'
import { hours, projectStates } from '../lib/format'
import { useSession } from '../lib/session'

function SetupChecklist() {
  const { user } = useSession()
  if (!user) return null
  const steps = [
    {
      done: user.hackatime_connected,
      title: 'Connect Hackatime',
      text: 'So we can see the hours you spend on each project.',
      action: (
        <ButtonLink href={hackatimeConnectUrl('/app/dashboard')} size="sm">
          Connect
        </ButtonLink>
      ),
    },
    {
      done: !!user.slack_id,
      title: 'Link Slack to your Hack Club account',
      text: 'Reviewers reach you there. Link it at auth.hackclub.com, then sign in again.',
      action: (
        <ButtonLink href="https://auth.hackclub.com" variant="secondary" size="sm">
          Open
        </ButtonLink>
      ),
    },
    {
      done: user.is_eligible,
      title: 'Verify your Hack Club account',
      text: 'Reviewers only approve verified accounts. Verify at auth.hackclub.com, then sign in again.',
      action: (
        <ButtonLink href="https://auth.hackclub.com" variant="secondary" size="sm">
          Open
        </ButtonLink>
      ),
    },
  ]
  const left = steps.filter((s) => !s.done)
  if (!left.length) return null
  return (
    <Card className="mb-8 bg-gradient-to-br from-orange-50 to-white ring-orange-200">
      <h2 className="font-semibold">Finish setting up ({steps.length - left.length}/{steps.length})</h2>
      <ul className="mt-4 space-y-3">
        {steps.map((step) => (
          <li key={step.title} className="flex items-center gap-3">
            <span
              className={`grid size-6 shrink-0 place-items-center rounded-full ${step.done ? 'bg-emerald-500 text-white' : 'ring-2 ring-stone-300'}`}
            >
              {step.done && <Check className="size-4" />}
            </span>
            <div className="flex-1">
              <p className={`text-sm font-medium ${step.done ? 'text-stone-400 line-through' : ''}`}>{step.title}</p>
              {!step.done && <p className="text-sm text-stone-500">{step.text}</p>}
            </div>
            {!step.done && step.action}
          </li>
        ))}
      </ul>
    </Card>
  )
}

function NewProject({ open, onClose }: { open: boolean; onClose: () => void }) {
  const [name, setName] = useState('')
  const [description, setDescription] = useState('')
  const navigate = useNavigate()
  const client = useQueryClient()
  const create = useMutation({
    mutationFn: () => api<Project>('projects/', { method: 'POST', json: { name, description } }),
    onSuccess: (project) => {
      client.invalidateQueries({ queryKey: ['projects'] })
      navigate(`/projects/${project.id}`)
    },
  })
  const submit = (e: FormEvent) => {
    e.preventDefault()
    create.mutate()
  }
  return (
    <Modal open={open} onClose={onClose} title="New project">
      <form onSubmit={submit} className="space-y-4">
        <Field label="What’s it called?">
          <input className={inputClass} value={name} onChange={(e) => setName(e.target.value)} maxLength={120} required autoFocus placeholder="My awesome project" />
        </Field>
        <Field label="What does it do?" hint="A sentence or two. You can change this later.">
          <textarea className={`${inputClass} min-h-24`} value={description} onChange={(e) => setDescription(e.target.value)} />
        </Field>
        <ErrorNote error={create.error} />
        <div className="flex justify-end gap-2">
          <Button type="button" variant="ghost" onClick={onClose}>
            Cancel
          </Button>
          <Button type="submit" loading={create.isPending} disabled={!name.trim()}>
            Create project
          </Button>
        </div>
      </form>
    </Modal>
  )
}

function ProjectCard({ project }: { project: Project }) {
  const state = projectStates[project.state]
  return (
    <Link to={`/projects/${project.id}`} className="group block">
      <Card className="h-full overflow-hidden p-0 transition group-hover:-translate-y-0.5 group-hover:shadow-lg group-hover:ring-orange-200">
        <div className="aspect-[16/9] bg-gradient-to-br from-stone-100 to-stone-200">
          {project.cover_url ? (
            <img src={project.cover_url} alt="" className="size-full object-cover" />
          ) : (
            <div className="grid size-full place-items-center text-stone-300">
              <ImageIcon className="size-8" />
            </div>
          )}
        </div>
        <div className="p-5">
          <div className="flex items-start justify-between gap-3">
            <h3 className="font-semibold group-hover:text-orange-700">{project.name}</h3>
            <Badge tone={state.tone}>{state.label}</Badge>
          </div>
          <p className="mt-1 line-clamp-2 text-sm text-stone-500">{project.description || 'No description yet.'}</p>
          <div className="mt-4 flex items-center justify-between text-sm text-stone-500">
            <span className="flex items-center gap-1.5">
              <Clock className="size-4" /> {hours(project.total_seconds)}
            </span>
            <ChevronRight className="size-4 transition group-hover:translate-x-0.5" />
          </div>
        </div>
      </Card>
    </Link>
  )
}

export default function Dashboard() {
  const { user, program } = useSession()
  const [creating, setCreating] = useState(false)
  const projects = useQuery({ queryKey: ['projects'], queryFn: () => api<Page<Project>>('projects/') })
  // Reviewers get everyone's projects from this endpoint; show only your own.
  const list = (projects.data?.results ?? []).filter((p) => p.user === user?.id)
  const approved = list.filter((p) => p.state === 'approved')
  const shippedSeconds = approved.reduce((sum, p) => sum + (p.total_seconds ?? 0), 0)
  const firstName = (user?.display_name || '').split(' ')[0]

  return (
    <div>
      <PageHeader
        title={firstName ? `Hey ${firstName} 👋` : 'Your projects'}
        subtitle="Build something, ship it, get rewarded."
        action={
          <Button onClick={() => setCreating(true)}>
            <Plus className="size-4" /> New project
          </Button>
        }
      />
      <SetupChecklist />

      <div className="mb-10 grid gap-4 sm:grid-cols-3">
        {[
          { icon: Wallet, label: `${program.currency_name} balance`, value: `${user?.balance.toLocaleString()} ${program.currency_symbol}`, to: '/wallet' },
          { icon: Trophy, label: 'Approved projects', value: String(approved.length) },
          { icon: Clock, label: 'Approved hours', value: hours(shippedSeconds) },
        ].map((stat) => {
          const body = (
            <Card className="flex items-center gap-4 transition hover:ring-orange-200">
              <span className="grid size-11 place-items-center rounded-2xl bg-orange-50 text-orange-600">
                <stat.icon className="size-5" />
              </span>
              <div>
                <p className="text-sm text-stone-500">{stat.label}</p>
                <p className="text-2xl font-bold tabular-nums">{stat.value}</p>
              </div>
            </Card>
          )
          return stat.to ? <Link key={stat.label} to={stat.to}>{body}</Link> : <div key={stat.label}>{body}</div>
        })}
      </div>

      {projects.isPending ? (
        <Spinner label="Loading your projects…" />
      ) : projects.isError ? (
        <ErrorNote error={projects.error} />
      ) : list.length === 0 ? (
        <EmptyState icon={<FolderPlus className="size-6" />} title="No projects yet">
          Start one now, even if it’s just an idea. You can fill in the details as you build.
          <div className="mt-5">
            <Button onClick={() => setCreating(true)}>
              <Plus className="size-4" /> Start a project
            </Button>
          </div>
        </EmptyState>
      ) : (
        <div className="grid gap-5 sm:grid-cols-2 lg:grid-cols-3">
          {list.map((project) => (
            <ProjectCard key={project.id} project={project} />
          ))}
        </div>
      )}
      <NewProject open={creating} onClose={() => setCreating(false)} />
    </div>
  )
}
