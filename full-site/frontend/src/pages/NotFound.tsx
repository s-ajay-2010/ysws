import { ButtonLink } from '../components/ui'

export default function NotFound() {
  return (
    <div className="py-24 text-center">
      <p className="text-7xl font-black text-orange-600">404</p>
      <p className="mt-4 text-lg text-stone-600">This page doesn’t exist.</p>
      <ButtonLink to="/" className="mt-8">
        Back home
      </ButtonLink>
    </div>
  )
}
