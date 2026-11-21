import { CreneauApp } from './apps/creneau/CreneauApp'
import { SessionGate } from './core/SessionGate'
import './App.css'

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
