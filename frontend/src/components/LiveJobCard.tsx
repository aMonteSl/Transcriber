/** Ficha de un trabajo en curso (biblioteca, bandeja y página de asignatura). */

import { Link } from 'react-router-dom';

import type { Job } from '../types/api';
import { jobTitle } from '../utils/jobs';

/** A dónde lleva el trabajo: la clase que transcribe o la fuente que opera. */
function targetFor(job: Job): string | null {
  const id = job.kind === 'transcribe' ? job.target_id : job.source_ids[0] ?? null;
  return id ? `/transcriptions/${encodeURIComponent(id)}` : null;
}

export function LiveJobCard({ job }: { job: Job }) {
  const target = targetFor(job);
  const body = (
    <>
      <div className="card__top">
        <span className="card__title">{jobTitle(job)}</span>
        <span className="badge badge--processing">
          <span className="badge__dot" />
          {Math.round(job.progress)} %
        </span>
      </div>
      <div className="card__progress">
        <span style={{ width: `${Math.round(job.progress)}%` }} />
      </div>
    </>
  );
  return target ? (
    <Link to={target} className="card card--live">
      {body}
    </Link>
  ) : (
    <div className="card card--live">{body}</div>
  );
}
