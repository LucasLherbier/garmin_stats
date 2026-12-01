import type { ReactNode } from 'react';
import type { ActivityDetailPayload } from '../api/client';
import { PowerCurveChart } from './PowerCurveChart';
import { PowerProfileChart } from './PowerProfileChart';
import { RouteMap } from './RouteMap';
import {
  SplitsTable,
  BIKE_SPLIT_DETAIL_COLUMNS,
  RUN_SPLIT_DETAIL_COLUMNS,
} from './SplitsTable';
import {
  BikeWorkoutChart,
  BikeWorkoutSplitsTable,
  RunSplitsTable,
  WorkoutPaceChart,
  type WorkoutLap,
} from './WorkoutSplits';
import { HeartRateZones } from './HeartRateZones';
import { TelemetryChart } from './TelemetryChart';
import { TelemetryStackCharts } from './TelemetryStackCharts';
import { formatActivityWhen } from '../utils/format';

function formatTrainingEffect(raw: unknown): string | null {
  const text = String(raw ?? '').trim();
  if (!text) return null;
  return text.replace(/_/g, ' ').replace(/\b\w/g, (c) => c.toUpperCase());
}

function DetailMetric({ label, value }: { label: string; value: string }) {
  return (
    <div className="detail-metric">
      <div className="lbl">{label}</div>
      <div className="val">{value}</div>
    </div>
  );
}

interface ActivityDetailViewProps {
  detail: ActivityDetailPayload;
  /** True while map/charts/laps are still loading (live page only). */
  loadingAssets?: boolean;
  /** Rendered at the right of the date/location line (e.g. the Share button). */
  headerAction?: ReactNode;
  /** Rendered under the header (e.g. the share link panel). */
  headerExtra?: ReactNode;
}

/**
 * The activity page body. Single source of truth for BOTH the /activities page and
 * shared links (/r/:token), so any section change applies to shares automatically.
 */
export function ActivityDetailView({
  detail,
  loadingAssets = false,
  headerAction,
  headerExtra,
}: ActivityDetailViewProps) {
  const activity = detail.activity;
  const laps = (detail.laps ?? []) as WorkoutLap[];
  const hasWorkoutLaps = laps.length > 0 && detail.sport === 'running';
  const when = formatActivityWhen(activity?.startTimeLocal ?? activity?.Day, activity?.Day);
  const locationName = String(activity?.locationName ?? '').trim();
  const isCycling = detail.sport === 'cycling';
  const bikeLaps = (detail.laps ?? []) as Record<string, unknown>[];
  const metaLine = [when.dateLine, when.timeLine, locationName].filter(Boolean).join(' · ');

  return (
    <>
      <h2 className="activity-detail-title">
        {String(activity.activityName ?? 'Activity')}
      </h2>
      {(() => {
        const effect = formatTrainingEffect(activity.trainingEffectLabel);
        return effect ? <p className="activity-effect-label">{effect}</p> : null;
      })()}
      <div className="activity-detail-meta-row">
        <div className="activity-detail-meta">{metaLine}</div>
        {headerAction}
      </div>
      {headerExtra}
      {detail?.structure_summary ? (
        <p className="activity-structure-summary">{detail.structure_summary}</p>
      ) : null}

      {/* Intro: route map (report order) */}
      {loadingAssets ? (
        <p className="loading loading-inline">Loading map and charts…</p>
      ) : null}
      {detail?.track ? (
        <section className="section-card section-card--flush">
          <h3 className="section-title">Route</h3>
          <RouteMap points={detail.track} />
        </section>
      ) : null}

      {/* Metrics */}
      {isCycling ? (
        <div className="detail-metrics">
          <DetailMetric
            label="Distance"
            value={`${Number(activity.distance ?? 0).toFixed(2)} km`}
          />
          <DetailMetric
            label="Elevation Gain"
            value={`${Math.round(Number(activity.elevationGain ?? 0))} m`}
          />
          <DetailMetric
            label="Moving Time"
            value={String(activity.durationFormatted ?? activity.duration ?? '—')}
          />
          <DetailMetric
            label="NP"
            value={detail.avg_np_w != null ? `${detail.avg_np_w} W` : '—'}
          />
          <DetailMetric
            label="Avg Speed"
            value={`${Number(activity.averageSpeed ?? 0).toFixed(1)} km/h`}
          />
          <DetailMetric
            label="Avg HR"
            value={
              activity.averageHR != null && Number(activity.averageHR) > 0
                ? `${Math.round(Number(activity.averageHR))} bpm`
                : '—'
            }
          />
        </div>
      ) : (
        <div className="detail-metrics">
          <DetailMetric
            label="Distance"
            value={`${Number(activity.distance ?? 0).toFixed(2)} km`}
          />
          {activity.pace ? (
            <DetailMetric label="Avg Pace" value={String(activity.pace)} />
          ) : null}
          <DetailMetric
            label="Elapsed Time"
            value={String(activity.durationFormatted ?? activity.duration ?? '—')}
          />
          <DetailMetric
            label="Elevation Gain"
            value={`${Math.round(Number(activity.elevationGain ?? 0))} m`}
          />
          {activity.calories ? (
            <DetailMetric
              label="Calories"
              value={`${Math.round(Number(activity.calories))} Cal`}
            />
          ) : null}
          <DetailMetric
            label="Avg Heart Rate"
            value={`${Math.round(Number(activity.averageHR ?? 0))} bpm`}
          />
        </div>
      )}

      {/* Sport body: HR zones, then workout analysis (run) or power (bike) */}
      <HeartRateZones
        telemetry={detail?.telemetry}
        laps={isCycling ? bikeLaps : laps}
        sport={detail?.sport}
      />

      {hasWorkoutLaps ? (
        <WorkoutPaceChart laps={laps} avgPaceLabel={activity.pace ? String(activity.pace) : undefined} />
      ) : null}

      {isCycling && bikeLaps.length ? (
        <BikeWorkoutChart laps={bikeLaps} avgNpW={detail?.avg_np_w} />
      ) : null}

      {isCycling && detail?.power_profile ? (
        <>
          <PowerProfileChart
            displayLabels={detail.power_profile.display_labels}
            values={detail.power_profile.values}
          />
          <PowerCurveChart
            displayLabels={detail.power_profile.display_labels}
            values={detail.power_profile.values}
            seconds={detail.power_profile.seconds}
            npValues={detail.power_profile.np_values}
          />
        </>
      ) : null}

      {/* Telemetry */}
      {detail?.telemetry?.length ? (
        isCycling || detail.sport === 'running' ? (
          <TelemetryStackCharts
            rows={detail.telemetry}
            sport={detail.sport}
            avgNpW={detail.avg_np_w}
          />
        ) : (
          <TelemetryChart rows={detail.telemetry} sport={detail.sport} />
        )
      ) : null}

      {/* Splits */}
      {isCycling && bikeLaps.length ? <BikeWorkoutSplitsTable laps={bikeLaps} /> : null}

      {hasWorkoutLaps ? <RunSplitsTable laps={laps} /> : null}

      {/* Split details */}
      {detail?.splits?.length ? (
        <SplitsTable
          rows={detail.splits}
          title={hasWorkoutLaps || (isCycling && bikeLaps.length) ? 'Split details' : 'Splits'}
          columns={
            isCycling && (hasWorkoutLaps || bikeLaps.length)
              ? BIKE_SPLIT_DETAIL_COLUMNS
              : hasWorkoutLaps
                ? RUN_SPLIT_DETAIL_COLUMNS
                : undefined
          }
        />
      ) : null}

      {!hasWorkoutLaps && !detail?.splits?.length && detail?.workout_laps?.length ? (
        <SplitsTable rows={detail.workout_laps} title="Splits" />
      ) : null}

    </>
  );
}
