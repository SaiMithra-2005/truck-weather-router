import { LEVELS, LEVEL_COLORS, ROUTE_COLORS, fmtDuration, fmtTime } from '../lib.js';

const KEYS = ['low', 'moderate', 'high', 'severe', 'no_travel'];

function RiskBar({ route }) {
  const by = route.metrics.miles_by_level;
  return (
    <div className="riskbar" role="img" aria-label="Miles by risk level">
      {KEYS.map((k, i) =>
        by[k] > 0 ? <span key={k} style={{ flexGrow: by[k], background: LEVEL_COLORS[i] }} title={`${LEVELS[i]}: ${by[k].toFixed(0)} mi`} /> : null
      )}
    </div>
  );
}

function CheckpointTable({ route }) {
  return (
    <div className="tablewrap">
      <table>
        <thead>
          <tr><th>Mile</th><th>ETA</th><th>Wind</th><th>Rain</th><th>Snow</th><th>Risk</th></tr>
        </thead>
        <tbody>
          {route.checkpoints.map((c) => (
            <tr key={c.mile}>
              <td>{c.mile.toFixed(0)}</td>
              <td>{fmtTime(c.eta)}</td>
              <td>{c.wind_mph} mph</td>
              <td>{c.rain_in_hr}</td>
              <td>{c.snow_in_hr}</td>
              <td>
                <span className="pill" style={{ background: LEVEL_COLORS[c.level] }}>{c.level_name}</span>
                {c.load_rule && <abbr title="Raised by the load-weight rule"> ⚖</abbr>}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

export default function RouteCards({ result, selected, onSelect }) {
  return (
    <section className="results">
      <p className="reco">{result.recommendation}</p>
      {result.warnings.map((w) => <p className="warn" key={w}>{w}</p>)}
      {result.routes.map((r, i) => {
        const m = r.metrics;
        return (
          <article key={r.id} className={`card ${i === selected ? 'sel' : ''}`} style={{ '--route': ROUTE_COLORS[i % 3] }}>
            <button className="cardhead" onClick={() => onSelect(i)} aria-expanded={i === selected}>
              <span className="swatch" />
              <strong>{r.name}</strong>
              {r.recommended && <span className="badge">Recommended</span>}
              <span className="dur">{fmtDuration(r.duration_hours)}</span>
            </button>
            <p className="meta">{r.distance_miles.toFixed(0)} mi · arrives {fmtTime(r.arrival)}</p>
            <RiskBar route={r} />
            <dl className="stats">
              <div><dt>No Travel</dt><dd>{m.no_travel_miles.toFixed(0)} mi</dd></div>
              <div><dt>Severe</dt><dd>{m.severe_miles.toFixed(0)} mi</dd></div>
              <div><dt>High</dt><dd>{m.high_miles.toFixed(0)} mi</dd></div>
              <div><dt>Avg risk</dt><dd>{m.avg_risk.toFixed(2)}</dd></div>
            </dl>
            {i === selected && <CheckpointTable route={r} />}
          </article>
        );
      })}
    </section>
  );
}
