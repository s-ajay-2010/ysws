import type { ReactNode } from 'react'
import { Navigate, Route, Routes } from 'react-router-dom'
import { Layout } from './components/Layout'
import { useSession } from './lib/session'
import Dashboard from './pages/Dashboard'
import Landing from './pages/Landing'
import NotFound from './pages/NotFound'
import Orders from './pages/Orders'
import ProjectPage from './pages/ProjectPage'
import SettingsPage from './pages/Settings'
import SetupPage from './pages/setup/SetupPage'
import Shop from './pages/Shop'
import Wallet from './pages/Wallet'

function SignedIn({ children }: { children: ReactNode }) {
  const { user } = useSession()
  return user ? children : <Navigate to="/" replace />
}

export default function App() {
  const { user } = useSession()
  return (
    <Routes>
      {/* The organizer console has its own chrome. */}
      <Route path="setup" element={<SetupPage />} />
      <Route path="setup/:section" element={<SetupPage />} />
      <Route element={<Layout />}>
        <Route index element={user ? <Navigate to="/dashboard" replace /> : <Landing />} />
        <Route path="about" element={<Landing />} />
        <Route path="shop" element={<Shop />} />
        <Route path="dashboard" element={<SignedIn><Dashboard /></SignedIn>} />
        <Route path="projects/:id" element={<SignedIn><ProjectPage /></SignedIn>} />
        <Route path="orders" element={<SignedIn><Orders /></SignedIn>} />
        <Route path="wallet" element={<SignedIn><Wallet /></SignedIn>} />
        <Route path="settings" element={<SignedIn><SettingsPage /></SignedIn>} />
        <Route path="*" element={<NotFound />} />
      </Route>
    </Routes>
  )
}
