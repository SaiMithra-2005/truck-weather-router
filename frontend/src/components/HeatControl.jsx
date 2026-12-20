import { LEVELS, LEVEL_COLORS, addHours, fmtTime } from '../lib.js';

export default function HeatControl({ result, hour, setHour, show, setShow }) {
  return (
    <div className="heatctl">
      <div className="heattop">
        <label className="check">
          <input type="checkbox" checked={show} onChange={(e) => setShow(e.target.checked)} />
          Weather heatmap
        </label>
        <span className="when">
          +{hour} h · {fmtTime(addHours(result.departure, hour))}
        </span>
      </div>
      <input
        type="range" min="0" max={result.heat_hours} step="1" value={hour}
        onChange={(e) => setHour(Number(e.target.value))}
        disabled={!show} aria-label="Forecast hour after departure"
      />
      <div className="legend">
        {LEVELS.map((l, i) => (
          <span key={l}><i style={{ background: LEVEL_COLORS[i] }} />{l}</span>
        ))}
      </div>
    </div>
  );
}
