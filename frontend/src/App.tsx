import { BrowserRouter, Navigate, Route, Routes } from 'react-router-dom';

import { AppLayout } from './components/layout/AppLayout';
import { DocumentCleanerPage } from './pages/DocumentCleanerPage';
import { InboxPage } from './pages/InboxPage';
import { LibraryPage } from './pages/LibraryPage';
import { MergePage } from './pages/MergePage';
import { NewTranscriptionPage } from './pages/NewTranscriptionPage';
import { SettingsPage } from './pages/SettingsPage';
import { SplitPage } from './pages/SplitPage';
import { SubjectDetailPage } from './pages/SubjectDetailPage';
import { SubjectsPage } from './pages/SubjectsPage';
import { TranscriptionDetailPage } from './pages/TranscriptionDetailPage';
import { TrimPage } from './pages/TrimPage';

/**
 * Raíz de la aplicación: solo enrutado.
 *
 *   /                          biblioteca
 *   /new                       nueva clase (subir y transcribir)
 *   /inbox                     grabaciones sin clasificar
 *   /transcriptions            biblioteca (con filtros en la query)
 *   /transcriptions/:id        detalle de una clase
 *   /transcriptions/:id/split  dividir la grabación
 *   /transcriptions/:id/trim   recortar tramos
 *   /operations/merge          unir grabaciones (?sources=a,b)
 *   /subjects                  gestión de asignaturas
 *   /subjects/:id              una asignatura y sus clases
 *   /documents                 limpiador de marcas invisibles (aparte de las clases)
 *   /settings                  apariencia, papelera y estado del backend
 */
export default function App() {
  return (
    <BrowserRouter>
      <Routes>
        <Route element={<AppLayout />}>
          <Route index element={<LibraryPage />} />
          <Route path="new" element={<NewTranscriptionPage />} />
          <Route path="inbox" element={<InboxPage />} />
          <Route path="transcriptions" element={<LibraryPage />} />
          <Route path="transcriptions/:id" element={<TranscriptionDetailPage />} />
          <Route path="transcriptions/:id/split" element={<SplitPage />} />
          <Route path="transcriptions/:id/trim" element={<TrimPage />} />
          <Route path="operations/merge" element={<MergePage />} />
          <Route path="subjects" element={<SubjectsPage />} />
          <Route path="subjects/:id" element={<SubjectDetailPage />} />
          <Route path="documents" element={<DocumentCleanerPage />} />
          <Route path="settings" element={<SettingsPage />} />
          <Route path="*" element={<Navigate to="/" replace />} />
        </Route>
      </Routes>
    </BrowserRouter>
  );
}
