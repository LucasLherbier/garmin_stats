function normalizeApiBase(raw: string | undefined): string {
  const trimmed = (raw ?? '/api').trim().replace(/\/$/, '').replace(/[?#].*$/, '');
  if (!trimmed) return '/api';

  if (trimmed.startsWith('http://') || trimmed.startsWith('https://')) {
    try {
      const url = new URL(trimmed);
      const path = url.pathname.replace(/\/$/, '') || '/api';
      return `${url.origin}${path.endsWith('/api') ? path : '/api'}`;
    } catch {
      return '/api';
    }
  }

  return trimmed.startsWith('/') ? trimmed : `/${trimmed}`;
}

const API_BASE = normalizeApiBase(import.meta.env.VITE_API_BASE);

export type ActivityDetailEnrichment = {
  structure_summary: string | null;
  track: Array<{ lat: number; lon: number }> | null;
  splits: Record<string, unknown>[] | null;
  laps: Record<string, unknown>[] | null;
  telemetry: Record<string, unknown>[] | null;
  avg_power_w: number | null;
  avg_np_w: number | null;
  power_profile: {
    display_labels: string[];
    values: number[];
    np_values?: (number | null)[];
    seconds: number[];
  } | null;
  workout_laps: Record<string, unknown>[] | null;
};

export type ActivityDetailPayload = ActivityDetailEnrichment & {
  activity: Record<string, unknown>;
  sport: string;
};

export function mergeActivityDetail(
  summary: ActivityDetailPayload,
  assets: ActivityDetailEnrichment | null,
): ActivityDetailPayload {
  if (!assets) return summary;
  const merged: ActivityDetailPayload = { ...summary };
  for (const [key, value] of Object.entries(assets) as [
    keyof ActivityDetailEnrichment,
    ActivityDetailEnrichment[keyof ActivityDetailEnrichment],
  ][]) {
    if (value != null) {
      merged[key] = value as never;
    }
  }
  return merged;
}

export function apiUrl(path: string, params?: Record<string, string | number | undefined>): string {
  const normalizedPath = path.startsWith('/') ? path : `/${path}`;
  const url = `${API_BASE}${normalizedPath}`;
  if (!params) return url;

  const search = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) {
    if (value !== undefined) search.set(key, String(value));
  }
  const query = search.toString();
  return query ? `${url}?${query}` : url;
}

const GET_CACHE_TTL_MS = 5 * 60 * 1000;
const GET_CACHE_OVERVIEW_TTL_MS = 30 * 60 * 1000;

function getCacheTtlMs(path: string): number {
  if (path.includes('/overview/home-ytd') || path.includes('/overview/year-compare')) {
    return GET_CACHE_OVERVIEW_TTL_MS;
  }
  return GET_CACHE_TTL_MS;
}
const responseCache = new Map<string, { expiresAt: number; data: unknown }>();
const inflightRequests = new Map<string, Promise<unknown>>();

export function clearApiCache(): void {
  responseCache.clear();
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const method = (init?.method ?? 'GET').toUpperCase();
  if (method !== 'GET') {
    return requestUncached<T>(path, init);
  }
  const hit = responseCache.get(path);
  if (hit && hit.expiresAt > Date.now()) {
    return hit.data as T;
  }
  const pending = inflightRequests.get(path);
  if (pending) {
    return pending as Promise<T>;
  }
  const promise = requestUncached<T>(path, init)
    .then((data) => {
      responseCache.set(path, { expiresAt: Date.now() + getCacheTtlMs(path), data });
      return data;
    })
    .finally(() => {
      inflightRequests.delete(path);
    });
  inflightRequests.set(path, promise as Promise<unknown>);
  return promise;
}

async function requestUncached<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(path, {
    headers: { 'Content-Type': 'application/json', ...(init?.headers ?? {}) },
    ...init,
  });
  if (!res.ok) {
    const text = await res.text();
    let message = text;
    try {
      const json = JSON.parse(text) as {
        detail?: string | Array<{ msg?: string; loc?: unknown[] }>;
      };
      if (typeof json.detail === 'string') {
        message = json.detail;
      } else if (Array.isArray(json.detail)) {
        message = json.detail.map((item) => item.msg ?? 'Invalid request').join('; ');
      }
    } catch {
      /* use raw response body */
    }
    throw new Error(message || `Request failed (${res.status})`);
  }
  return res.json() as Promise<T>;
}

export const api = {
  health: () => request<{ status: string }>(apiUrl('/health')),

  chat: async (messages: Array<{ role: 'user' | 'assistant'; content: string }>, secret: string) => {
    try {
      return await requestUncached<{ reply: string }>(apiUrl('/chat'), {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', 'X-Chat-Secret': secret },
        body: JSON.stringify({ messages }),
      });
    } catch (err) {
      if (err instanceof Error && err.message === 'Not Found') {
        throw new Error('Chat secret was not accepted.');
      }
      throw err;
    }
  },

  overview: {
    weeklyTotals: () => request<import('../types').WeeklyTotals>(apiUrl('/overview/weekly-totals')),
    volumeChart: (sport: string, timeRange: string, granularity: string) =>
      request<{ points: import('../types').ChartPoint[]; y_column: string }>(
        apiUrl('/overview/volume-chart', { sport, time_range: timeRange, granularity }),
      ),
    benchmarks: (sport: string, granularity: string) =>
      request<{ periods: Record<string, unknown>[] }>(
        apiUrl('/overview/benchmarks', { sport, granularity }),
      ),
    weeklyBreakdown: () =>
      request<{ sports: Record<string, unknown>[] }>(apiUrl('/overview/weekly-breakdown')),
    activityHeatmap: (sport: 'swimming' | 'cycling' | 'running' | 'race') =>
      request<{
        sport: string;
        week_start: string | null;
        cells: Array<{ dow: number; slot: 'AM' | 'PM' | 'EV'; count: number }>;
      }>(apiUrl('/overview/activity-heatmap', { sport })),
    activityCalendar: (year: number, month: number) =>
      request<{
        year: number;
        month: number;
        activities: Array<{
          day: number;
          sport: 'swimming' | 'cycling' | 'running' | 'gym' | 'other';
          slot: 'AM' | 'PM' | 'EV';
        }>;
      }>(apiUrl('/overview/activity-calendar', { year, month })),
    homeYtd: () => request<import('../types').HomeYtdResponse>(apiUrl('/overview/home-ytd')),
    yearCompare: (
      sport: import('../types').OverviewSport,
      years?: { compareYear?: number; baselineYear?: number },
    ) =>
      request<import('../types').YearCompareResponse>(
        apiUrl('/overview/year-compare', {
          sport,
          compare_year: years?.compareYear,
          baseline_year: years?.baselineYear,
        }),
      ),
    historyVolume: (year: number, sport: import('../types').OverviewSport) =>
      request<import('../types').HistoryVolumeResponse>(
        apiUrl('/overview/history-volume', { year, sport }),
      ),
  },

  sports: {
    summary: (sport: string) =>
      request<{ periods: import('../types').SportPeriodSummary[] }>(
        apiUrl(`/sports/${sport}/summary`),
      ),
    activities: (sport: string, offset = 0, pageSize = 3) =>
      request<{
        activities: import('../types').ActivitySummary[];
        offset: number;
        page_size: number;
        has_more: boolean;
      }>(apiUrl(`/sports/${sport}/activities`, { offset, pageSize })),
    activityDetailSummary: (activityId: number) =>
      request<ActivityDetailPayload>(apiUrl(`/sports/activities/${activityId}/summary`)),
    activityDetailAssets: (activityId: number) =>
      request<ActivityDetailEnrichment>(apiUrl(`/sports/activities/${activityId}/assets`)),
    activityDetail: (activityId: number) =>
      request<ActivityDetailPayload>(apiUrl(`/sports/activities/${activityId}`)),
  },

  stats: {
    all: (metric: 'duration' | 'distance') =>
      request<{
        metric_choice: string;
        best_records: Array<{
          sport_name: string;
          records: Array<{ label: string; value: string; date: string; icon: string }>;
        }>;
        volume_records: Array<{
          sport_name: string;
          cards: Array<{ label: string; value: string; period: string; icon: string }>;
        }>;
        summary_rows: Array<{
          label: string;
          activityId: number;
          activityName?: string;
          day?: string;
          distance: number;
          duration?: string;
        }>;
      }>(apiUrl('/stats', { metric })),
  },

  race: {
    list: () =>
      request<{ races: Array<{ index: number; slug: string; display: string }> }>(
        apiUrl('/race/races'),
      ),
    detail: (raceKey: string | number, granularity: string) =>
      request<{
        empty: boolean;
        race?: {
          index: number;
          slug: string;
          display: string;
          start: string;
          end: string;
          distance: string;
          race: string;
        };
        training_volume: Array<{
          key: 'total' | 'weekly' | '8w';
          title: string;
          duration: string;
          sessions: string;
          elevation: string;
          swim: string;
          bike: string;
          run: string;
        }>;
        volume_icons: {
          duration: string;
          swim: string;
          bike: string;
          run: string;
        };
        distance_charts: Array<{
          name: string;
          display: string;
          emoji: string;
          y_axis_title: string;
          points: Array<{ time_period: string; total_distance: number }>;
        }>;
        training_load: {
          title: string;
          rows: Array<{
            time_period: string;
            activityTypeGrouped: string;
            duration: number;
            formatted_duration?: string;
          }>;
          totals: Array<{ time_period: string; total_duration: number; formatted_total: string }>;
          sport_colors: Record<string, string>;
          sport_labels?: Record<string, string>;
          y_ticks: Array<{ value: number; label: string }>;
          y_max: number;
        };
        wellness: {
          granularity: string;
          points: Array<{
            time_period: string;
            avg_sleep_score: number | null;
            avg_hrv: number | null;
            avg_resting_hr: number | null;
            avg_body_battery_high: number | null;
            avg_body_battery_low: number | null;
            avg_stress: number | null;
            avg_sleep_duration_sec: number | null;
            day_count: number;
          }>;
          charts: Array<{
            key: string;
            label: string;
            y_axis_title: string;
            color: string;
            points: Array<{ time_period: string; value: number }>;
          }>;
        };
      }>(apiUrl(`/race/${raceKey}`, { granularity })),
    activities: (
      raceKey: string | number,
      sport: 'swimming' | 'cycling' | 'running' | 'gym',
      offset = 0,
      pageSize = 5,
    ) =>
      request<{
        sport: string;
        offset: number;
        page_size: number;
        has_more: boolean;
        activities: Array<{
          activityId: number;
          day?: string;
          activityName?: string;
          locationName?: string;
          distance: number;
          duration: string;
          averageHR: number;
          averageSpeed: number;
          pace?: string | null;
          elevationGain: number;
          trainingEffectLabel?: string;
          calories: number;
          sport: string;
        }>;
      }>(apiUrl(`/race/${raceKey}/activities`, { sport, offset, pageSize })),
  },

  races: {
    results: () =>
      request<{ triathlon: import('../types').RaceResult[]; running: import('../types').RaceResult[] }>(
        apiUrl('/races/results'),
      ),
  },

  sync: {
    status: () =>
      request<{
        status: string;
        phase: string | null;
        started_at: string | null;
        finished_at: string | null;
        detail: string | null;
      }>(apiUrl('/sync/status')),
  },

  report: {
    sync: (password: string) =>
      request<{
        ok: boolean;
        message: string;
        last_run: {
          status: string;
          phase: string | null;
          started_at: string | null;
          finished_at: string | null;
          detail: string | null;
        };
      }>(apiUrl('/report/sync'), {
        method: 'POST',
        body: JSON.stringify({ password }),
      }),
    activitiesByDate: (dateStr: string) =>
      request<{ date: string; activities: import('../types').ReportActivity[] }>(
        apiUrl('/report/activities', { date_str: dateStr }),
      ),
    activityDetail: (activityId: number) =>
      request<{
        activity: Record<string, unknown>;
        sport: string;
        laps: Record<string, unknown>[];
        laps_display: Record<string, unknown>[];
        parse_status?: string;
      }>(apiUrl(`/report/activities/${activityId}`)),
    generate: (activityId: number, splitLists: Array<{ name: string; indices: number[] }>) =>
      request<{
        html: string;
        share_url: string | null;
        share_url_long?: string | null;
        share_expiry_days: number;
      }>(
        apiUrl('/report/generate'),
        {
          method: 'POST',
          body: JSON.stringify({ activity_id: activityId, split_lists: splitLists }),
        },
      ),
    download: (activityId: number) => apiUrl(`/report/download/${activityId}`),
    /** Freeze the page data; the link renders the same ActivityDetailView at /r/:token. */
    publish: (activityId: number) =>
      request<{
        html?: string | null;
        share_url: string | null;
        share_url_long?: string | null;
        share_expiry_days: number;
      }>(
        apiUrl('/report/share'),
        {
          method: 'POST',
          body: JSON.stringify({ activity_id: activityId }),
        },
      ),
    shared: (token: string) =>
      requestUncached<ActivityDetailPayload>(apiUrl(`/report/shared/${encodeURIComponent(token)}`)),
  },
};
