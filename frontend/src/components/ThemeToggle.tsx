/** Selector de tema: automático (sistema), claro u oscuro. */

import type { ThemePreference } from '../config/theme';
import { useTheme } from '../hooks/useTheme';
import { IconMonitor, IconMoon, IconSun } from './icons';

const OPTIONS: { value: ThemePreference; label: string; Icon: typeof IconSun }[] = [
  { value: 'system', label: 'Automático (según el sistema)', Icon: IconMonitor },
  { value: 'light', label: 'Tema claro', Icon: IconSun },
  { value: 'dark', label: 'Tema oscuro', Icon: IconMoon },
];

export function ThemeToggle() {
  const { preference, setPreference } = useTheme();

  return (
    <div className="theme-toggle" role="radiogroup" aria-label="Tema de la interfaz">
      {OPTIONS.map(({ value, label, Icon }) => (
        <button
          key={value}
          type="button"
          role="radio"
          aria-checked={preference === value}
          aria-label={label}
          title={label}
          className={`theme-toggle__button${
            preference === value ? ' theme-toggle__button--active' : ''
          }`}
          onClick={() => setPreference(value)}
        >
          <Icon size={16} />
        </button>
      ))}
    </div>
  );
}
