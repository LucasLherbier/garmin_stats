import { useEffect, useMemo, useState } from 'react';
import { Link, useLocation, useParams } from 'react-router-dom';
import {
  api,
  mergeActivityDetail,
  type ActivityDetailEnrichment,
  type ActivityDetailPayload,
} from '../api/client';
import { ActivityDetailView } from '../components/ActivityDetailView';

export function ActivityDetailPage() {
  const { activityId } = useParams<{ activityId: string }>();
  const location = useLocation();
  const fromStats = location.pathname.startsWith('/stats/');
  const [loadingSummary, setLoadingSummary] = useState(true);
  const [loadingAssets, setLoadingAssets] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [summary, setSummary] = useState<ActivityDetailPayload | null>(null);
  const [assets, setAssets] = useState<ActivityDetailEnrichment | null>(null);
  const [sharing, setSharing] = useState(false);
  const [shareUrl, setShareUrl] = useState<string | null>(null);
  const [shareExpiryDays, setShareExpiryDays] = useState<number | null>(null);
  const [shareMessage, setShareMessage] = useState<string | null>(null);
  const [shareError, setShareError] = useState<string | null>(null);
  const [shareHtml, setShareHtml] = useState<string | null>(null);
  const [copyState, setCopyState] = useState<'idle' | 'copied' | 'failed'>('idle');
  const detail = useMemo(
  () => (summary ? mergeActivityDetail(summary, assets) : null),
  [summary, assets],
  );

  useEffect(() => {
    if (!activityId) return;
    const id = Number(activityId);
    let cancelled = false;
    setSummary(null);
    setAssets(null);
    setLoadingSummary(true);
    setLoadingAssets(true);
    setError(null);

    void api.sports
      .activityDetailSummary(id)
      .then((data) => {
        if (!cancelled) setSummary(data);
      })
      .catch((e: unknown) => {
        if (!cancelled) setError(e instanceof Error ? e.message : 'Failed to load');
      })
      .finally(() => {
        if (!cancelled) setLoadingSummary(false);
      });

    void api.sports
      .activityDetailAssets(id)
      .then((data) => {
        if (!cancelled) setAssets(data);
      })
      .catch(() => {
        /* keep summary / partial UI if assets fail */
      })
      .finally(() => {
        if (!cancelled) setLoadingAssets(false);
      });

    return () => {
      cancelled = true;
    };
  }, [activityId]);

  const activity = detail?.activity;
  const sportHome =
    detail?.sport === 'swimming' ? '/swim' : detail?.sport === 'cycling' ? '/bike' : '/run';
  const backTo = fromStats ? '/stats' : sportHome;

  function downloadShareHtml(html: string, id: string) {
    const blob = new Blob([html], { type: 'text/html;charset=utf-8' });
    const url = URL.createObjectURL(blob);
    const anchor = document.createElement('a');
    anchor.href = url;
    anchor.download = `report_${id}.html`;
    anchor.click();
    URL.revokeObjectURL(url);
  }

  async function handleShareLink() {
    if (!activityId) return;
    setSharing(true);
    setShareError(null);
    setShareMessage(null);
    setShareUrl(null);
    setShareExpiryDays(null);
    setShareHtml(null);
    setCopyState('idle');
    try {
      const result = await api.report.publish(Number(activityId));
      if (result.html) {
        setShareHtml(result.html);
      }
      if (result.share_url) {
        setShareUrl(result.share_url);
        setShareExpiryDays(result.share_expiry_days);
        setShareMessage(
          result.share_url_long
            ? `Direct HTML link ready · valid ${result.share_expiry_days} days`
            : `Share link ready · valid ${result.share_expiry_days} days`,
        );
        return;
      }

      if (result.html) {
        downloadShareHtml(result.html, activityId);
        setShareMessage('HTML downloaded (GCS not configured for share link)');
        return;
      }

      setShareError('Could not generate report.');
    } catch (e) {
      setShareError(e instanceof Error ? e.message : 'Share link failed');
    } finally {
      setSharing(false);
    }
  }

  async function handleCopyLink() {
    if (!shareUrl) return;
    try {
      await navigator.clipboard.writeText(shareUrl);
      setCopyState('copied');
    } catch {
      setCopyState('failed');
    }
  }

  return (
    <main className="page">
      <Link to={backTo} className="back-link">← Back</Link>

      {loadingSummary && !summary ? <div className="loading">Loading…</div> : null}
      {error ? <div className="error">{error}</div> : null}

      {detail && activity ? (
        <ActivityDetailView
          detail={detail}
          loadingAssets={loadingAssets}
          headerAction={
          <button
            type="button"
            className="btn-share-link"
            disabled={sharing}
            onClick={handleShareLink}
          >
            {sharing ? '…' : 'Share'}
          </button>
          }
          headerExtra={
            <>
          {shareUrl ? (
            <div className="share-link-panel">
              <p className="share-link-note">
                {shareMessage ?? `Share link · valid ${shareExpiryDays ?? '?'} days`}
                {' · '}
                Tap <strong>Copy</strong> on mobile, or select the link below on laptop.
              </p>
              <div className="share-link-actions">
                <input
                  readOnly
                  className="share-link-input"
                  value={shareUrl}
                  aria-label="Share link URL"
                  onFocus={(event) => event.currentTarget.select()}
                />
                <button
                  type="button"
                  className="btn-share-copy"
                  onClick={handleCopyLink}
                >
                  {copyState === 'copied' ? 'Copied' : 'Copy'}
                </button>
              </div>
              {copyState === 'failed' ? (
                <p className="share-link-copy-failed">Couldn&apos;t copy — select the link above.</p>
              ) : null}
              <div className="share-link-actions">
                <a
                  href={shareUrl}
                  className="share-link-open"
                  target="_blank"
                  rel="noopener noreferrer"
                >
                  Open report
                </a>
                {shareHtml ? (
                  <button
                    type="button"
                    className="btn-share-copy"
                    onClick={() => downloadShareHtml(shareHtml, activityId ?? 'activity')}
                  >
                    Download HTML
                  </button>
                ) : null}
              </div>
            </div>
          ) : shareMessage ? (
            <p className="share-link-note">{shareMessage}</p>
          ) : null}
          {shareError ? <div className="error">{shareError}</div> : null}
            </>
          }
        />
      ) : null}
    </main>
  );
}
