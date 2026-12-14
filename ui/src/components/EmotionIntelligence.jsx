import { useState } from 'react';
import { Activity, BrainCircuit, ChevronDown, ChevronUp, Layers, Timer } from 'lucide-react';
import './emotion-intelligence.css';

const EMOTIONS = [
  { id: 'joy', label: 'JOY', color: '#ffd45a' },
  { id: 'excitement', label: 'EXCITEMENT', color: '#ff9a4d' },
  { id: 'contentment', label: 'CONTENTMENT', color: '#8be0b8' },
  { id: 'sadness', label: 'SADNESS', color: '#6da9ff' },
  { id: 'loneliness', label: 'LONELINESS', color: '#8197bd' },
  { id: 'disappointment', label: 'DISAPPOINTMENT', color: '#9b8cff' },
  { id: 'anger', label: 'ANGER', color: '#ff5b67' },
  { id: 'irritation', label: 'IRRITATION', color: '#ff805e' },
  { id: 'anxiety', label: 'ANXIETY', color: '#b58cff' },
  { id: 'stress', label: 'STRESS', color: '#e1a4ff' },
  { id: 'fear', label: 'FEAR', color: '#8d7cff' },
  { id: 'affection', label: 'AFFECTION', color: '#ff78b9' },
  { id: 'trust', label: 'TRUST', color: '#4ee0c1' },
  { id: 'distrust', label: 'DISTRUST', color: '#a0a9c5' },
  { id: 'frustration', label: 'FRUSTRATION', color: '#ff9b55' },
  { id: 'hurt', label: 'HURT', color: '#e978a5' },
  { id: 'resentment', label: 'RESENTMENT', color: '#c27bff' },
  { id: 'jealousy', label: 'JEALOUSY', color: '#da75e8' },
  { id: 'pride', label: 'PRIDE', color: '#f5c46b' },
  { id: 'shame', label: 'SHAME', color: '#b48acb' },
  { id: 'guilt', label: 'GUILT', color: '#a68cce' },
  { id: 'curiosity', label: 'CURIOSITY', color: '#4ed9ff' },
  { id: 'calmness', label: 'CALMNESS', color: '#57c9d7' },
  { id: 'hope', label: 'HOPE', color: '#85df7e' },
  { id: 'motivation', label: 'MOTIVATION', color: '#9ae66e' },
  { id: 'boredom', label: 'BOREDOM', color: '#94a3b8' },
  { id: 'confusion', label: 'CONFUSION', color: '#9ab4e8' },
  { id: 'relief', label: 'RELIEF', color: '#67e6d0' },
  { id: 'gratitude', label: 'GRATITUDE', color: '#ffe18a' },
  { id: 'anticipation', label: 'ANTICIPATION', color: '#ffb96b' },
  { id: 'insecurity', label: 'INSECURITY', color: '#a79ad7' },
  { id: 'admiration', label: 'ADMIRATION', color: '#e4a0ff' },
  { id: 'surprise', label: 'SURPRISE', color: '#fff07a' },
];

const CORE_IDS = [
  'joy', 'excitement', 'contentment', 'calmness', 'affection', 'trust', 'sadness',
  'loneliness', 'anger', 'anxiety', 'hurt', 'resentment', 'jealousy', 'curiosity',
];
const CORE_EMOTIONS = EMOTIONS.filter((emotion) => CORE_IDS.includes(emotion.id));

function formatUpdatedAt(value) {
  if (!value) return '—';
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return '—';
  return date.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit', second: '2-digit' });
}

export default function EmotionIntelligence({ state, connection }) {
  const [showAll, setShowAll] = useState(false);
  const [collapsed, setCollapsed] = useState(false);
  const values = state?.values && typeof state.values === 'object' ? state.values : null;
  const hasStream = Boolean(values && Object.values(values).some((value) => typeof value === 'number' && Number.isFinite(value)));
  const status = connection !== 'online' ? 'OFFLINE' : hasStream ? 'LIVE STREAM' : 'WAITING';
  const mode = state?.relational_mode
    ? String(state.relational_mode).replace(/[_-]+/g, ' ').toUpperCase()
    : '—';
  const activeCount = Array.isArray(state?.active_emotions) ? state.active_emotions.length : '—';
  const updatedAt = formatUpdatedAt(state?.updated_at);
  const emotions = showAll ? EMOTIONS : CORE_EMOTIONS;

  return (
    <section
      className={'emotion-intelligence' + (collapsed ? ' emotion-intelligence--collapsed' : '') + (showAll ? ' emotion-intelligence--all' : '')}
      aria-label="Emotional Intelligence"
    >
      <div className="emotion-intelligence-trim" aria-hidden="true" />
      <header className="emotion-intelligence-header">
        <BrainCircuit size={21} />
        <h2>EMOTIONAL INTELLIGENCE</h2>
        <span className={'emotion-intelligence-status' + (hasStream && connection === 'online' ? ' is-live' : '')} role="status">
          <i />{status}
        </span>
        <button
          type="button"
          className="emotion-intelligence-icon"
          onClick={() => setCollapsed(!collapsed)}
          aria-label={collapsed ? 'Expand emotion panel' : 'Collapse emotion panel'}
          aria-expanded={!collapsed}
        >
          {collapsed ? <ChevronDown size={16} /> : <ChevronUp size={16} />}
        </button>
      </header>

      {!collapsed && <>
        <div className="emotion-intelligence-toolbar">
          <span className="emotion-intelligence-mode"><Activity size={12} /> MODE <b>{mode}</b></span>
          <div className="emotion-intelligence-view-toggle" role="group" aria-label="Emotion list view">
            <button type="button" className={!showAll ? 'is-selected' : ''} onClick={() => setShowAll(false)} aria-pressed={!showAll}>
              CORE 14
            </button>
            <button type="button" className={showAll ? 'is-selected' : ''} onClick={() => setShowAll(true)} aria-pressed={showAll}>
              ALL 33
            </button>
          </div>
        </div>

        <div className="emotion-intelligence-body" aria-live="polite">
          {!hasStream && (
            <div className="emotion-intelligence-empty">
              {connection === 'online' ? 'AWAITING LIVE EMOTION STREAM FROM ENGINE' : 'CONNECT ENGINE TO RECEIVE EMOTION DATA'}
            </div>
          )}
          {emotions.map((emotion) => {
            const rawValue = values?.[emotion.id];
            const hasValue = typeof rawValue === 'number' && Number.isFinite(rawValue);
            const value = hasValue ? Math.max(0, Math.min(100, rawValue)) : 0;
            return (
              <div className="emotion-intelligence-row" key={emotion.id} style={{ '--emotion-color': emotion.color }}>
                <div className="emotion-intelligence-row-heading">
                  <span>{emotion.label}</span>
                  <strong>{hasValue ? String(Math.round(value)) + '%' : '—'}</strong>
                </div>
                <div
                  className="emotion-intelligence-track"
                  role="progressbar"
                  aria-label={emotion.label}
                  aria-valuemin={0}
                  aria-valuemax={100}
                  aria-valuenow={hasValue ? value : undefined}
                >
                  <span style={{ width: hasValue ? String(value) + '%' : '0%' }} />
                </div>
              </div>
            );
          })}
        </div>

        <footer className="emotion-intelligence-footer">
          <span><Layers size={12} /><b>ACTIVE</b> {activeCount}</span>
          <span><Activity size={12} /><b>DIMENSIONS</b> {hasStream ? Object.keys(values).length : '—'}</span>
          <span><Timer size={12} /><b>UPDATED</b> {updatedAt}</span>
        </footer>
      </>}
    </section>
  );
}
