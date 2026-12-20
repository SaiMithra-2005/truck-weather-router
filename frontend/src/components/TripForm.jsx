import { useState } from 'react';
import { toLocalInput } from '../lib.js';

const inOneHour = () => {
  const d = new Date(Date.now() + 3600e3);
  d.setMinutes(0, 0, 0);
  return toLocalInput(d);
};

export default function TripForm({ onSubmit, loading }) {
  const [f, setF] = useState({
    origin: 'Chicago, IL',
    destination: 'Denver, CO',
    departure: inOneHour(),
    load: 42000,
    interval: 25,
  });
  const set = (k) => (e) => setF({ ...f, [k]: e.target.value });

  const submit = (e) => {
    e.preventDefault();
    onSubmit({
      origin: f.origin,
      destination: f.destination,
      departure: new Date(f.departure).toISOString(),
      load_lbs: Number(f.load),
      interval_miles: Number(f.interval),
    });
  };

  return (
    <form className="form" onSubmit={submit}>
      <label>
        Origin
        <input value={f.origin} onChange={set('origin')} placeholder="City, address or lat,lon" required />
      </label>
      <label>
        Destination
        <input value={f.destination} onChange={set('destination')} placeholder="City, address or lat,lon" required />
      </label>
      <div className="row">
        <label>
          Departure
          <input type="datetime-local" value={f.departure} onChange={set('departure')} required />
        </label>
        <label>
          Load weight (lb)
          <input type="number" min="0" max="120000" step="500" value={f.load} onChange={set('load')} required />
        </label>
      </div>
      <fieldset>
        <legend>Weather checkpoint every</legend>
        {[10, 25, 50].map((n) => (
          <label key={n} className="radio">
            <input type="radio" name="interval" checked={Number(f.interval) === n} onChange={() => setF({ ...f, interval: n })} />
            {n} mi
          </label>
        ))}
      </fieldset>
      <button className="primary" disabled={loading}>
        {loading ? 'Checking routes and weather…' : 'Find safest route'}
      </button>
    </form>
  );
}
