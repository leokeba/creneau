// Shared primitives first, so each component's own stylesheet can refine them.
import './core/ui.css'
import { CreneauApp } from './apps/creneau/CreneauApp'
import { SessionGate } from './core/SessionGate'

/**
 * The shared session wraps the installed app. A sibling app would sit next to
 * <CreneauApp /> behind an app switcher, reusing the same session and shell.
 */
export default function App() {
  return (
    <SessionGate>
      <CreneauApp />
    </SessionGate>
  )
}
