export function ProjectLabels({ labels }: { labels: string[] }) {
  if (!labels.length) return null;
  return <span className="project-labels" role="list" aria-label="Project labels">
    {labels.map((label) => <span key={label} role="listitem">{label}</span>)}
  </span>;
}
