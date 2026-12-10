type Props = {
  loading?: boolean;
  error?: string | null;
  empty?: boolean;
  emptyText?: string;
};

export function LoadingError({ loading, error, empty, emptyText }: Props) {
  if (loading) return <p className="state state-loading">Loading...</p>;
  if (error) return <p className="state state-error">{error}</p>;
  if (empty) return <p className="state state-empty">{emptyText ?? 'No data available.'}</p>;
  return null;
}
