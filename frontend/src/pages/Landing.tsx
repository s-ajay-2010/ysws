import { useQuery } from '@tanstack/react-query'
import { ArrowRight, Clock, Gift, Hammer, Rocket, ShoppingBag, Sparkles } from 'lucide-react'
import { api, loginUrl, type Page, type ShopItem } from '../lib/api'
import { describeRules } from '../lib/rules'
import { useSession } from '../lib/session'
import { ButtonLink, Card } from '../components/ui'

export default function Landing() {
  const { program, rules, user } = useSession()
  const items = useQuery({
    queryKey: ['shop-items'],
    queryFn: () => api<Page<ShopItem>>('shop/items/'),
  })
  const ruleLines = describeRules(rules)
  const cta = user ? (
    <ButtonLink to="/dashboard" size="lg">
      Go to your projects <ArrowRight className="size-4" />
    </ButtonLink>
  ) : (
    <ButtonLink href={loginUrl()} size="lg">
      Sign in with Hack Club <ArrowRight className="size-4" />
    </ButtonLink>
  )

  const steps = [
    { icon: Clock, title: 'Track your time', text: 'Install Hackatime and code as usual. It logs your hours automatically.' },
    { icon: Hammer, title: 'Build something', text: 'Make a project you’re proud of. Guides are fine, but make it your own.' },
    { icon: Rocket, title: 'Ship it', text: 'Add a public repo, a demo link and a README, then press ship.' },
    {
      icon: Gift,
      title: `Earn ${program.currency_name}`,
      text: `Approved projects pay ${rules.currency_per_hour} ${program.currency_symbol} per hour. Spend them in the shop.`,
    },
  ]

  return (
    <div className="space-y-24">
      <section className="rise relative overflow-hidden rounded-[2.5rem] bg-gradient-to-br from-orange-500 via-orange-600 to-rose-600 px-6 py-20 text-center text-white sm:px-12">
        <div className="pointer-events-none absolute -top-24 -right-24 size-72 rounded-full bg-white/10 blur-2xl" />
        <div className="pointer-events-none absolute -bottom-32 -left-16 size-80 rounded-full bg-yellow-300/20 blur-3xl" />
        <p className="relative mb-4 inline-flex items-center gap-2 rounded-full bg-white/15 px-4 py-1 text-sm font-medium backdrop-blur">
          <Sparkles className="size-4" /> A Hack Club You Ship, We Ship program
        </p>
        <h1 className="relative text-5xl font-black tracking-tight sm:text-7xl">{program.name}</h1>
        {program.tagline && <p className="relative mx-auto mt-5 max-w-xl text-lg text-orange-50 sm:text-xl">{program.tagline}</p>}
        <div className="relative mt-10 flex justify-center [&_a]:bg-white [&_a]:text-orange-700 [&_a:hover]:bg-orange-50">{cta}</div>
      </section>

      <section>
        <h2 className="text-center text-3xl font-bold tracking-tight">How it works</h2>
        <div className="mt-10 grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
          {steps.map((step, i) => (
            <Card key={step.title} className="rise" >
              <div className="mb-4 flex items-center gap-3">
                <span className="grid size-10 place-items-center rounded-2xl bg-orange-50 text-orange-600">
                  <step.icon className="size-5" />
                </span>
                <span className="text-sm font-semibold text-stone-400">Step {i + 1}</span>
              </div>
              <h3 className="font-semibold">{step.title}</h3>
              <p className="mt-1 text-sm text-stone-500">{step.text}</p>
            </Card>
          ))}
        </div>
      </section>

      <section className="grid gap-6 lg:grid-cols-2">
        <Card className="p-8">
          <h2 className="text-2xl font-bold tracking-tight">What can I build?</h2>
          {ruleLines.length ? (
            <>
              <p className="mt-2 text-stone-500">Anything you like, as long as:</p>
              <ul className="mt-4 space-y-2">
                {ruleLines.map((line) => (
                  <li key={line} className="flex gap-3">
                    <span className="mt-2 size-1.5 shrink-0 rounded-full bg-orange-500" />
                    <span>{line}</span>
                  </li>
                ))}
              </ul>
            </>
          ) : (
            <p className="mt-2 text-stone-500">
              Anything! Games, apps, tools, websites. If you built it and tracked the time, you can ship it.
            </p>
          )}
          <p className="mt-6 text-sm text-stone-500">
            Every project needs a public GitHub repo, a demo link, and a README written by you (declare any AI use).
          </p>
        </Card>
        <Card className="p-8">
          <h2 className="text-2xl font-bold tracking-tight">
            What are {program.currency_name} ({program.currency_symbol})?
          </h2>
          <p className="mt-2 text-stone-500">
            The program’s currency. Each approved hour of work earns {rules.currency_per_hour} {program.currency_symbol}, which you
            spend on prizes in the shop.
          </p>
          <div className="mt-6 flex items-baseline gap-2">
            <span className="text-5xl font-black text-orange-600 tabular-nums">{rules.currency_per_hour}</span>
            <span className="text-stone-500">{program.currency_symbol} / approved hour</span>
          </div>
        </Card>
      </section>

      {!!items.data?.results.length && (
        <section>
          <div className="flex items-end justify-between">
            <h2 className="text-3xl font-bold tracking-tight">Prizes</h2>
            <ButtonLink to="/shop" variant="ghost">
              See the shop <ArrowRight className="size-4" />
            </ButtonLink>
          </div>
          <div className="mt-6 grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
            {items.data.results.slice(0, 4).map((item) => (
              <Card key={item.id} className="overflow-hidden p-0">
                <div className="aspect-[4/3] bg-gradient-to-br from-stone-100 to-stone-200">
                  {item.image ? (
                    <img src={item.image} alt="" className="size-full object-cover" />
                  ) : (
                    <div className="grid size-full place-items-center text-stone-300">
                      <ShoppingBag className="size-8" />
                    </div>
                  )}
                </div>
                <div className="p-4">
                  <p className="font-semibold">{item.name}</p>
                  <p className="text-sm text-stone-500">
                    {item.price.toLocaleString()} {program.currency_symbol}
                    {Number(item.hours_equivalent) > 0 && <> · about {Number(item.hours_equivalent)} h of work</>}
                  </p>
                </div>
              </Card>
            ))}
          </div>
        </section>
      )}

      <section className="rounded-[2.5rem] bg-stone-900 px-6 py-16 text-center text-white">
        <h2 className="text-3xl font-bold tracking-tight">Ready to ship?</h2>
        <p className="mt-2 text-stone-400">Sign in with your Hack Club account to start your first project.</p>
        <div className="mt-8 flex justify-center">{cta}</div>
      </section>
    </div>
  )
}
