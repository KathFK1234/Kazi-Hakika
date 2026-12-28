import { setTheme, useDark, useTheme, type Theme } from '../theme'
import { Icon } from './Icon'

/** One press changes light to dark and back. Its picture and its name are what
 *  a press gives. Until the first one, the site follows the device. */
export function ThemeSwitch() {
  const next = useDark() ? 'light' : 'dark'
  return (
    <button type="button" className="theme-switch" onClick={() => setTheme(next)}>
      <Icon name={next} />
      <span className="label">Switch to {next}</span>
    </button>
  )
}

const CHOICES: Record<Theme, string> = { system: 'Follow this device', light: 'Light', dark: 'Dark' }

/** In Settings: the only place that also goes back to following the device. */
export function ThemeChoice() {
  const theme = useTheme()
  return (
    <div className="segmented" role="group" aria-label="Colours">
      {(Object.keys(CHOICES) as Theme[]).map((value) => (
        <button key={value} type="button" aria-pressed={theme === value} onClick={() => setTheme(value)}>
          {CHOICES[value]}
        </button>
      ))}
    </div>
  )
}
