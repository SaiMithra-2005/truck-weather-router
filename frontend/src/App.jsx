import { useCallback, useState } from 'react';
import { analyzeTrip } from './api.js';
import TripForm from './components/TripForm.jsx';
import RouteCards from './components/RouteCards.jsx';
import MapView from './components/MapView.jsx';
import HeatControl from './components/HeatControl.jsx';

export default function App() {
  const [result, setResult] = useState(null);
  const [selected, setSelected] = useState(0);
  const [hour, setHour] = useState(0);
  const [showHeat, setShowHeat] = useState(true);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');

  const run = async (payload) => {
    setLoading(true);
    setError('');
    try {
      const data = await analyzeTrip(payload);
      setResult(data);
      setSelected(data.recommended_index);
      setHour(0);
    } catch (e) {
      setError(e.message);
    } finally {
      setLoading(false);
    }
  };
  const select = useCallback((i) => setSelected(i), []);

  return (
    <div className="app">
      <aside className="panel">
        <header>
          <h1>Weather-aware truck routing</h1>
          <p>Compare three routes by the weather your truck will actually meet, hour by hour.</p>
        </header>
        <TripForm onSubmit={run} loading={loading} />
        {error && <p className="error" role="alert">{error}</p>}
        {result && <RouteCards result={result} selected={selected} onSelect={select} />}
        {!result && !error && (
          <p className="empty">Enter a trip and pick a checkpoint spacing. Weather is sampled at your estimated arrival time at each checkpoint.</p>
        )}
      </aside>
      <main className="stage">
        <MapView result={result} selected={selected} onSelect={select} hour={hour} showHeat={showHeat} />
        {result && <HeatControl result={result} hour={hour} setHour={setHour} show={showHeat} setShow={setShowHeat} />}
      </main>
    </div>
  );
}
