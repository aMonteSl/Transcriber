/** Estructura de la aplicación: barra lateral de navegación + contenido. */

import { NavLink, Outlet } from 'react-router-dom';

import { useInbox } from '../../hooks/useInbox';
import { useSubjects } from '../../hooks/useSubjects';
import { ThemeToggle } from '../ThemeToggle';
import {
  IconBook,
  IconEraser,
  IconInbox,
  IconLibrary,
  IconPlus,
  IconSettings,
  IconWaveform,
} from '../icons';

function navClass({ isActive }: { isActive: boolean }): string {
  return `nav__link${isActive ? ' nav__link--active' : ''}`;
}

function subNavClass({ isActive }: { isActive: boolean }): string {
  return `nav__link nav__link--sub${isActive ? ' nav__link--active' : ''}`;
}

export function AppLayout() {
  const { subjects } = useSubjects();
  const { recordings } = useInbox();

  return (
    <div className="app">
      <aside className="sidebar">
        <NavLink to="/" className="sidebar__brand" end>
          <span className="sidebar__mark">
            <IconWaveform size={18} />
          </span>
          <span className="sidebar__name">
            Class Transcriber
            <span className="sidebar__tagline">Transcripción local de clases</span>
          </span>
        </NavLink>

        <nav className="nav" aria-label="Principal">
          <NavLink to="/new" className={navClass}>
            <IconPlus size={17} className="nav__icon" />
            Nueva clase
          </NavLink>
          <NavLink to="/transcriptions" className={navClass}>
            <IconLibrary size={17} className="nav__icon" />
            Biblioteca
          </NavLink>
          <NavLink to="/inbox" className={navClass}>
            <IconInbox size={17} className="nav__icon" />
            Grabaciones
            {recordings.length > 0 && (
              <span className="nav__count" title="Sin clasificar">
                {recordings.length}
              </span>
            )}
          </NavLink>
          <NavLink to="/subjects" className={navClass} end>
            <IconBook size={17} className="nav__icon" />
            Asignaturas
          </NavLink>
          <NavLink to="/documents" className={navClass}>
            <IconEraser size={17} className="nav__icon" />
            Limpiador
          </NavLink>
        </nav>

        {subjects.length > 0 && (
          <nav className="nav nav--subjects" aria-label="Asignaturas">
            <span className="nav__heading">Asignaturas</span>
            {subjects.map((subject) => (
              <NavLink
                key={subject.id}
                to={`/subjects/${encodeURIComponent(subject.id)}`}
                className={subNavClass}
              >
                {subject.name}
                <span className="nav__count" title="Clases">
                  {subject.transcription_count}
                </span>
              </NavLink>
            ))}
          </nav>
        )}

        <div className="nav nav--bottom">
          <NavLink to="/settings" className={navClass}>
            <IconSettings size={17} className="nav__icon" />
            Ajustes
          </NavLink>
          <ThemeToggle />
        </div>
      </aside>

      <main className="content">
        <Outlet />
      </main>
    </div>
  );
}
