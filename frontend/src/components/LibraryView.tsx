import { ArrowRight, BookOpen, FileText, FolderOpen, Upload } from 'lucide-react';
import type { Paper, Project } from '../types';

type LibraryViewProps = {
  currentProject: Project | null;
  scopePapers: Paper[];
  projects: Project[];
  busy: boolean;
  onOpenZotero: () => void;
  onUploadClick: () => void;
  onChoosePaper: (paper: Paper) => void;
  onEditMembership: (paperId: string) => void;
};

export default function LibraryView({
  currentProject,
  scopePapers,
  projects,
  busy,
  onOpenZotero,
  onUploadClick,
  onChoosePaper,
  onEditMembership,
}: LibraryViewProps) {
  return (
    <div className="library-view">
      <div className="library-view-heading">
        <h2>
          {currentProject?.name ?? 'Paper library'} <span>{scopePapers.length}</span>
        </h2>
        <div className="library-import-actions">
          <button className="button" disabled={busy} onClick={onOpenZotero}>
            <BookOpen size={15} />
            From Zotero
          </button>
          <button className="button" disabled={busy} onClick={onUploadClick}>
            <Upload size={15} />
            Import PDF
          </button>
        </div>
      </div>
      {scopePapers.length ? (
        scopePapers.map((p) => (
          <div className="library-paper" key={p.id}>
            <button className="library-paper-main" onClick={() => onChoosePaper(p)}>
              <span className="library-paper-icon">
                <FileText size={25} />
              </span>
              <span>
                <strong>{p.title}</strong>
                <small>
                  {p.filename} · {p.pages} pages
                </small>
                <span>
                  {p.candidates} candidates · {p.reviewed} reviewed
                </span>
                <span className="paper-project-tags">
                  {p.project_ids.map((id) => (
                    <span key={id}>{projects.find((pr) => pr.id === id)?.name}</span>
                  ))}
                </span>
              </span>
              <ArrowRight size={18} />
            </button>
            <button className="button" onClick={() => onEditMembership(p.id)}>
              <FolderOpen size={13} />
              Projects
            </button>
          </div>
        ))
      ) : (
        <p className="subtle">Your imported papers will appear here.</p>
      )}
    </div>
  );
}
