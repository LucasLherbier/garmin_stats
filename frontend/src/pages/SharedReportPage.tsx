import { useEffect, useState } from 'react';
import { Link, useParams } from 'react-router-dom';
import { api, apiUrl, type ActivityDetailPayload } from '../api/client';
import { ActivityDetailView } from '../components/ActivityDetailView';

type Loaded =
  | { kind: 'activity'; detail: ActivityDetailPayload }
  | { kind: 'legacy-html'; html: string };

/**
 * Public shared link (/r/:token).
 * New links: frozen page data rendered with the SAME ActivityDetailView as /activities.
 * Links created before that change: the old server-built HTML report, shown as-is.
 */
export function SharedReportPage() {
  const { token } = useParams<{ token: string }>();
  const [loaded, setLoaded] = useState<Loaded | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!token) return;
    let cancelled = false;

    async function load(shareToken: string) {
      setError(null);
      setLoaded(null);
      try {
        const detail = await api.report.shared(shareToken);
        if (!cancelled) setLoaded({ kind: 'activity', detail });
        return;
      } catch (sharedError) {
        // Not a new-style share: try the legacy HTML report.
        try {
          const res = await fetch(apiUrl(`/report/r/${shareToken}`));
          if (!res.ok) throw new Error('legacy report missing');
          const html = await res.text();
          if (!cancelled) setLoaded({ kind: 'legacy-html', html });
        } catch {
          if (!cancelled) {
            setError(
              sharedError instanceof Error && /expired/i.test(sharedError.message)
                ? 'This share link has expired.'
                : 'Report not found or link expired.',
            );
          }
        }
      }
    }

    void load(token);
    return () => {
      cancelled = true;
    };
  }, [token]);

  if (error) {
    return (
      <main className="page">
        <p className="error">{error}</p>
        <Link to="/" className="back-link">← Home</Link>
      </main>
    );
  }

  if (!loaded) {
    return <main className="page"><div className="loading">Loading report…</div></main>;
  }

  if (loaded.kind === 'legacy-html') {
    return (
      <iframe
        title="Activity report"
        srcDoc={loaded.html}
        style={{ width: '100%', height: '100dvh', border: 0, display: 'block' }}
      />
    );
  }

  return (
    <main className="page">
      <ActivityDetailView detail={loaded.detail} />
    </main>
  );
}
