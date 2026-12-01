export interface WorkoutLap {
  split?: number | string;
  distance_km?: number;
  distance_m?: number;
  avg_pace_s_km?: number;
  avg_pace_s_100m?: number;
  elevation_gain_m?: number;
  avg_hr?: number;
  time_s?: number;
  duration_s?: number;
}

function fmtPaceShort(seconds?: number | null): string {
  if (seconds == null || !Number.isFinite(seconds)) return '—';
  const s = Math.round(seconds);
  return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, '0')}`;
}

function lapDurationS(lap: WorkoutLap): number {
  return Number(lap.time_s ?? lap.duration_s ?? 0);
}

interface LapBar {
  key: string;
  widthPct: number;
  heightPct: number;
  title: string;
  hr: number | null;
}

interface LapBarChartProps {
  bars: LapBar[];
  yLabels: [string, string, string];
  avgLineTop: number | null;
  avgTitle: string;
  legend: string;
  totalKm: number;
}

/** Distance ticks for the x axis: a round step giving at most 6 intervals. Same rule as the report. */
function kmTicks(totalKm: number): { km: number; label: string }[] {
  if (!(totalKm > 0)) return [];
  const steps = [0.2, 0.5, 1, 2, 5, 10, 20, 25, 50, 100];
  const step = steps.find((st) => totalKm / st <= 6) ?? 100;
  const ticks: { km: number; label: string }[] = [];
  for (let i = 0; i * step <= totalKm + 1e-9; i += 1) {
    const km = Math.round(i * step * 1000) / 1000;
    ticks.push({ km, label: step < 1 ? km.toFixed(1) : String(km) });
  }
  return ticks;
}

function LapKmAxis({ totalKm }: { totalKm: number }) {
  const ticks = kmTicks(totalKm);
  if (!ticks.length) return null;
  return (
    <div style={{ display: 'flex', gap: 8, padding: '0 0 0 4px', marginTop: 4 }}>
      <div
        style={{ width: '2rem', flexShrink: 0, fontSize: '0.62rem', color: 'var(--text-muted, #71717a)' }}
      >
        km
      </div>
      <div style={{ flex: 1, position: 'relative', height: '0.9rem' }}>
        {ticks.map((t) => {
          const left = (t.km / totalKm) * 100;
          const shift = left <= 0 ? '0' : left >= 92 ? '-100%' : '-50%';
          return (
            <span
              key={t.km}
              style={{
                position: 'absolute',
                left: `${left}%`,
                transform: `translateX(${shift})`,
                fontSize: '0.62rem',
                color: 'var(--text-muted, #71717a)',
                fontVariantNumeric: 'tabular-nums',
              }}
            >
              {t.label}
            </span>
          );
        })}
      </div>
    </div>
  );
}

/** Per-lap avg HR as mirrored bars hanging below the baseline (higher HR = longer bar).
 *  Styled inline so the chart never depends on theme.css being in sync. */
const HR_COLOR = '#fb923c';
const HR_COLOR_DEEP = '#c2410c';

function LapHrMirror({ bars }: { bars: LapBar[] }) {
  const hrs = bars.map((b) => b.hr).filter((h): h is number => h != null);
  if (!hrs.length) return null;
  const minHr = Math.min(...hrs);
  const maxHr = Math.max(...hrs);
  // Own HR scale: lowest lap HR keeps a visible 15% stub, highest reaches the full band.
  const lengthPct = (hr: number) =>
    maxHr === minHr ? 60 : 15 + ((hr - minHr) / (maxHr - minHr)) * 85;

  return (
    <div style={{ display: 'flex', gap: 8, height: 160, padding: '0 0 0 4px', marginTop: 4 }}>
      <div
        style={{
          width: '2rem',
          flexShrink: 0,
          display: 'flex',
          alignItems: 'flex-end',
          fontSize: '0.58rem',
          fontWeight: 600,
          letterSpacing: '0.04em',
          color: HR_COLOR,
        }}
      >
        HR
      </div>
      <div
        style={{ flex: 1, display: 'flex', alignItems: 'stretch' }}
        aria-label="Average heart rate per lap"
      >
        {bars.map((bar) => (
          <div
            key={bar.key}
            style={{
              width: `${bar.widthPct}%`,
              height: '100%',
              minWidth: 2,
              display: 'flex',
              alignItems: 'flex-start',
              justifyContent: 'center',
            }}
          >
            {bar.hr != null ? (
              <div
                title={`${Math.round(bar.hr)} bpm`}
                style={{
                  width: '72%',
                  height: `${lengthPct(bar.hr)}%`,
                  minHeight: 4,
                  borderRadius: '0 0 4px 4px',
                  background: `linear-gradient(180deg, ${HR_COLOR}, ${HR_COLOR_DEEP})`,
                  opacity: 0.85,
                }}
              />
            ) : null}
          </div>
        ))}
      </div>
    </div>
  );
}

function LapBarChart({ bars, yLabels, avgLineTop, avgTitle, legend, totalKm }: LapBarChartProps) {
  return (
    <section className="workout-section">
      <h3 className="section-title">Workout analysis</h3>
      <div className="workout-chart">
        <div className="workout-chart-y">
          <span>{yLabels[0]}</span>
          <span>{yLabels[1]}</span>
          <span>{yLabels[2]}</span>
        </div>
        <div className="workout-chart-bars">
          {avgLineTop != null ? (
            <div
              className="workout-avg-line"
              style={{ top: `${avgLineTop}%` }}
              title={avgTitle}
            />
          ) : null}
          {bars.map((bar) => (
            <div
              key={bar.key}
              className="workout-bar-wrap"
              style={{ width: `${bar.widthPct}%` }}
            >
              <div
                className="workout-bar"
                style={{ height: `${bar.heightPct}%` }}
                title={bar.title}
              />
            </div>
          ))}
        </div>
      </div>
      <LapHrMirror bars={bars} />
      <LapKmAxis totalKm={totalKm} />
      <div className="workout-avg-legend">{legend}</div>
    </section>
  );
}

function lapHr(lap: { avg_hr?: unknown }): number | null {
  const hr = Number(lap.avg_hr);
  return lap.avg_hr != null && Number.isFinite(hr) && hr > 0 ? hr : null;
}

/** Scale bounds from laps >= 0.2 km (falls back to all values), padded by max(10, 15% of range). */
function paddedScale(values: number[], scaleValues: number[]): [number, number] {
  const src = scaleValues.length ? scaleValues : values;
  const minV = Math.min(...src);
  const maxV = Math.max(...src);
  const pad = Math.max(10, (maxV - minV) * 0.15);
  return [minV - pad, maxV + pad];
}

interface WorkoutPaceChartProps {
  laps: WorkoutLap[];
  avgPaceLabel?: string;
}

export function WorkoutPaceChart({ laps, avgPaceLabel }: WorkoutPaceChartProps) {
  const usable = laps.filter(
    (lap) => lap.avg_pace_s_km && Number(lap.distance_km ?? 0) > 0,
  );
  if (!usable.length) return null;

  const paces = usable.map((l) => Number(l.avg_pace_s_km));
  // Scale from real laps only: micro/artifact laps (< 0.2 km) must not stretch the range.
  const scalePaces = usable
    .filter((l) => Number(l.distance_km ?? 0) >= 0.2)
    .map((l) => Number(l.avg_pace_s_km));
  const [yMin, yMax] = paddedScale(paces, scalePaces);
  const totalDist = usable.reduce((sum, l) => sum + Number(l.distance_km ?? 0), 0);
  const avgPace = totalDist > 0
    ? usable.reduce((sum, l) => sum + Number(l.avg_pace_s_km) * Number(l.distance_km ?? 0), 0) / totalDist
    : paces.reduce((a, b) => a + b, 0) / paces.length;

  // Faster pace (smaller seconds) = taller bar.
  const yPos = (pace: number) => ((pace - yMin) / (yMax - yMin)) * 100;
  const avgLabel = avgPaceLabel ?? `${fmtPaceShort(avgPace)} /km`;

  const bars: LapBar[] = usable.map((lap, i) => {
    const pace = Number(lap.avg_pace_s_km);
    const dist = Number(lap.distance_km ?? 0);
    return {
      key: `${lap.split ?? i}`,
      widthPct: totalDist ? (dist / totalDist) * 100 : 100 / usable.length,
      heightPct: Math.min(100, Math.max(8, 100 - yPos(pace))),
      title: `Split ${lap.split}: ${fmtPaceShort(pace)}/km`,
      hr: lapHr(lap),
    };
  });

  return (
    <LapBarChart
      bars={bars}
      yLabels={[fmtPaceShort(yMin), fmtPaceShort((yMin + yMax) / 2), fmtPaceShort(yMax)]}
      avgLineTop={yPos(avgPace)}
      avgTitle={`Avg pace ${avgLabel}`}
      legend={`Avg pace · ${avgLabel}`}
      totalKm={totalDist}
    />
  );
}

/** Splits bar width: min..max of the real laps (>= 0.2 km) maps to SPLIT_BAR_MIN_PCT..100%. */
const SPLIT_BAR_MIN_PCT = 40;

function splitBarPct(score: number | null, minScore: number, maxScore: number): number {
  if (score == null || !Number.isFinite(score)) return 0;
  if (maxScore <= minScore) return 100;
  const t = Math.min(1, Math.max(0, (score - minScore) / (maxScore - minScore)));
  return Math.round(SPLIT_BAR_MIN_PCT + (100 - SPLIT_BAR_MIN_PCT) * t);
}

function scaleBounds<T>(rows: T[], value: (row: T) => number | null, distKm: (row: T) => number): [number, number] {
  const all = rows.map(value).filter((v): v is number => v != null && Number.isFinite(v));
  const real = rows
    .filter((r) => !(distKm(r) > 0) || distKm(r) >= 0.2)
    .map(value)
    .filter((v): v is number => v != null && Number.isFinite(v));
  const src = real.length ? real : all;
  return src.length ? [Math.min(...src), Math.max(...src)] : [0, 0];
}

interface RunSplitsTableProps {
  laps: WorkoutLap[];
}

export function RunSplitsTable({ laps }: RunSplitsTableProps) {
  // Score = speed (km/h-like): faster lap = higher score = longer bar.
  const runScore = (l: WorkoutLap) =>
    l.avg_pace_s_km && Number.isFinite(Number(l.avg_pace_s_km)) ? 3600 / Number(l.avg_pace_s_km) : null;
  const [minRun, maxRun] = scaleBounds(laps, runScore, (l) => Number(l.distance_km ?? 0));

  if (!laps.length) return null;

  return (
    <section className="workout-section">
      <h3 className="section-title">Splits</h3>
      <div className="run-splits-wrap">
        <table className="run-splits-table">
          <thead>
            <tr>
              <th>KM</th>
              <th>Pace</th>
              <th aria-label="Pace bar" />
              <th>Elev</th>
              <th>HR</th>
            </tr>
          </thead>
          <tbody>
            {laps.map((lap, i) => {
              const paceS = lap.avg_pace_s_km;
              const paceTxt = fmtPaceShort(paceS);
              const elev = lap.elevation_gain_m;
              const elevTxt = elev != null && Number.isFinite(Number(elev)) ? Math.round(Number(elev)) : '—';
              const hr = lap.avg_hr;
              const hrTxt = hr != null && Number.isFinite(Number(hr)) ? Math.round(Number(hr)) : '—';

              const barPct = splitBarPct(runScore(lap), minRun, maxRun);

              return (
                <tr key={`${lap.split ?? i}`}>
                  <td>{lap.split ?? i + 1}</td>
                  <td>{paceTxt}</td>
                  <td className="split-bar-cell">
                    <span className="split-bar" style={{ width: `${barPct}%` }} />
                  </td>
                  <td>{elevTxt}</td>
                  <td>{hrTxt}</td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
    </section>
  );
}

function cyclingLapPowerW(lap: Record<string, unknown>): number | null {
  const np = lap.normalized_power_w ?? lap.avg_power_w;
  const value = Number(np);
  return Number.isFinite(value) ? value : null;
}

interface BikeWorkoutSplitsTableProps {
  laps: Record<string, unknown>[];
}

export function BikeWorkoutSplitsTable({ laps }: BikeWorkoutSplitsTableProps) {
  const usable = laps.filter((lap) => {
    const split = String(lap.split ?? '').trim().toLowerCase();
    return split && split !== 'summary' && !split.includes('summary');
  });
  if (!usable.length) return null;

  const [minNp, maxNp] = scaleBounds(usable, cyclingLapPowerW, (l) => Number(l.distance_km ?? 0));

  return (
    <section className="workout-section">
      <h3 className="section-title">Splits</h3>
      <div className="run-splits-wrap">
        <table className="run-splits-table">
          <thead>
            <tr>
              <th>KM</th>
              <th>NP</th>
              <th aria-label="Power bar" />
              <th>Elev</th>
              <th>HR</th>
            </tr>
          </thead>
          <tbody>
            {usable.map((lap, i) => {
              const kmLabel = String(lap.split ?? i + 1);
              const npW = cyclingLapPowerW(lap);
              const npTxt = npW != null ? String(Math.round(npW)) : '—';
              const elev = lap.elevation_gain_m;
              const elevTxt =
                elev != null && Number.isFinite(Number(elev)) ? Math.round(Number(elev)) : '—';
              const hr = Number(lap.avg_hr);
              const hrTxt = Number.isFinite(hr) ? String(Math.round(hr)) : '—';

              const barPct = splitBarPct(npW, minNp, maxNp);

              return (
                <tr key={`${String(lap.split ?? i)}`}>
                  <td>{kmLabel}</td>
                  <td>{npTxt}</td>
                  <td className="split-bar-cell">
                    <span className="split-bar" style={{ width: `${barPct}%` }} />
                  </td>
                  <td>{elevTxt}</td>
                  <td>{hrTxt}</td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
    </section>
  );
}

export { lapDurationS, fmtPaceShort };

interface BikeWorkoutChartProps {
  laps: Record<string, unknown>[];
  avgNpW?: number | null;
}

export function BikeWorkoutChart({ laps, avgNpW }: BikeWorkoutChartProps) {
  const usable = laps.filter((lap) => {
    const split = String(lap.split ?? '').trim().toLowerCase();
    if (!split || split.includes('summary')) return false;
    return cyclingLapPowerW(lap) != null && Number(lap.distance_km ?? 0) > 0;
  });
  if (!usable.length) return null;

  const powers = usable.map((l) => cyclingLapPowerW(l) as number);
  // Scale from real laps only: micro/artifact laps (< 0.2 km) must not stretch the range.
  const scalePowers = usable
    .filter((l) => Number(l.distance_km ?? 0) >= 0.2)
    .map((l) => cyclingLapPowerW(l) as number);
  const [yMin, yMax] = paddedScale(powers, scalePowers);
  const totalDist = usable.reduce((sum, l) => sum + Number(l.distance_km ?? 0), 0);

  // Stronger lap (higher NP) = taller bar; offset measured down from yMax.
  const yPos = (watts: number) => ((yMax - watts) / (yMax - yMin)) * 100;

  const bars: LapBar[] = usable.map((lap, i) => {
    const watts = cyclingLapPowerW(lap) as number;
    const dist = Number(lap.distance_km ?? 0);
    return {
      key: `${String(lap.split ?? i)}`,
      widthPct: totalDist ? (dist / totalDist) * 100 : 100 / usable.length,
      heightPct: Math.min(100, Math.max(8, 100 - yPos(watts))),
      title: `Split ${String(lap.split ?? i + 1)}: ${Math.round(watts)} W`,
      hr: lapHr(lap),
    };
  });

  const avg = avgNpW != null && Number.isFinite(Number(avgNpW)) ? Math.round(Number(avgNpW)) : null;
  return (
    <LapBarChart
      bars={bars}
      yLabels={[`${Math.round(yMax)}`, `${Math.round((yMin + yMax) / 2)}`, `${Math.round(yMin)}`]}
      avgLineTop={avg != null ? yPos(avg) : null}
      avgTitle={avg != null ? `Avg NP ${avg} W` : ''}
      legend={avg != null ? `Avg NP · ${avg} W` : 'NP per lap (W)'}
      totalKm={totalDist}
    />
  );
}
