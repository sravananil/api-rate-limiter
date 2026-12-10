type Props = {
  label: string;
  value: string | number;
  detail?: string;
};

export function MetricCard({ label, value, detail }: Props) {
  return (
    <article className="metric-card">
      <p className="metric-label">{label}</p>
      <strong className="metric-value">{value}</strong>
      {detail ? <p className="metric-detail">{detail}</p> : null}
    </article>
  );
}
