import { useState } from 'react';
import { Globe2, Search, Send, ExternalLink, Layers, Timer, Square, ChevronDown, ChevronUp } from 'lucide-react';
import './web-intelligence.css';

const ACTIVE = new Set(['starting', 'searching', 'reading', 'analyzing', 'opening']);
const LABEL = {
  idle: 'READY', starting: 'PREPARING', searching: 'SEARCHING', reading: 'READING',
  analyzing: 'ANALYZING', opening: 'OPENING', done: 'COMPLETE', error: 'UNAVAILABLE', cancelled: 'CANCELLED',
};
const LINK_LABEL = { download: 'DOWNLOAD', video: 'VIDEO', image: 'IMAGE', document: 'DOC' };

function hostname(url) {
  try { return new URL(url).hostname; } catch { return ''; }
}

export default function WebIntelligence({ state, connection, isProcessing, onSend, onCancel, onOpenSource }) {
  const [query, setQuery] = useState('');
  const [collapsed, setCollapsed] = useState(false);
  const [error, setError] = useState('');
  const stage = state?.stage ?? 'idle';
  const active = ACTIVE.has(stage);
  const online = connection === 'online';
  const sources = Array.isArray(state?.sources) ? state.sources : [];
  const submit = async (event) => {
    event.preventDefault();
    const text = query.trim();
    if (!text || !online || isProcessing || !onSend) return;
    setError('');
    setQuery('');
    try {
      // Same conversation/turn pipeline as the chat and voice. Never send
      // web requests directly from the renderer.
      await onSend('Search the web: ' + text);
    } catch {
      setError('Request could not be sent.');
    }
  };

  return (
    <section className={'web-intelligence' + (collapsed ? ' web-intelligence--collapsed' : '')} aria-label="Web Intelligence">
      <div className="web-intelligence-trim" aria-hidden="true" />
      <header className="web-intelligence-header">
        <Globe2 size={21} />
        <h2>WEB INTELLIGENCE</h2>
        <span className={'web-intelligence-status' + (active ? ' is-active' : '')} role="status">
          <i />{online ? LABEL[stage] ?? 'READY' : 'OFFLINE'}
        </span>
        <button type="button" className="web-intelligence-icon" onClick={() => setCollapsed(!collapsed)}
          aria-label={collapsed ? 'Expand web panel' : 'Collapse web panel'} aria-expanded={!collapsed}>
          {collapsed ? <ChevronDown size={16}/> : <ChevronUp size={16}/>}
        </button>
      </header>
      {!collapsed && <>
        <form className="web-intelligence-input" onSubmit={submit}>
          <Search size={16} aria-hidden="true"/>
          <input value={query} onChange={(event) => setQuery(event.target.value)} maxLength={970}
            placeholder="Search any public website..." aria-label="Web search query" disabled={!online || isProcessing || !onSend} lang="fa" dir="auto"/>
          <button type="submit" className="web-intelligence-icon" aria-label="Submit web search"
            disabled={!online || isProcessing || !onSend || !query.trim()}><Send size={17}/></button>
        </form>
        <div className="web-intelligence-body" aria-live="polite">
          {state?.query && <div className="web-intelligence-query" dir="auto">{state.query}</div>}
          {active && <div className="web-intelligence-progress">
            <span className="web-intelligence-pulse"/><span>{LABEL[stage]}{state?.total ? ' · ' + state.total + ' pages' : ''}</span>
            <button type="button" className="web-intelligence-icon" onClick={onCancel} aria-label="Cancel search"><Square size={13}/></button>
          </div>}
          {error && <div className="web-intelligence-note">{error}</div>}
          {stage === 'error' && <div className="web-intelligence-note">{state?.code === 'provider_not_configured' ? 'Open Safari and allow Automation, or configure Brave/SearXNG. Direct public links are supported.' : 'Search unavailable. See the chat response.'}</div>}
          {stage === 'cancelled' && <div className="web-intelligence-note">Search cancelled.</div>}
          {!sources.length && !active && stage === 'idle' && <div className="web-intelligence-note">Public web search · Sources appear here.</div>}
          {sources.map((source) => {
            const links = Array.isArray(source.links)
              ? source.links.filter((link) => LINK_LABEL[link.type] && link.url).slice(0, 6)
              : [];
            return (
              <div key={source.id + ':' + source.url} className="web-intelligence-source-group">
                <button type="button" className="web-intelligence-source"
                  onClick={() => onOpenSource?.(source.url)} disabled={!online || !onOpenSource} title={source.url}>
                  <span className="web-intelligence-source-number">{String(source.id).padStart(2, '0')}</span>
                  <span className="web-intelligence-source-text">
                    <strong dir="auto">{source.title || hostname(source.url)}</strong>
                    <small>{hostname(source.url)} · {source.read ? 'Page read' : 'Search snippet'}{source.date ? ' · ' + source.date : ''}</small>
                  </span>
                  <ExternalLink size={14} aria-hidden="true"/>
                </button>
                {links.length > 0 && <div className="web-intelligence-links">
                  {links.map((link, index) => (
                    <button type="button" key={link.url + ':' + index} className="web-intelligence-link"
                      onClick={() => onOpenSource?.(link.url)} disabled={!online || !onOpenSource}
                      title={link.url} aria-label={'Open ' + LINK_LABEL[link.type] + ': ' + (link.text || link.url)}>
                      <span className={'web-intelligence-link-type is-' + link.type}>{LINK_LABEL[link.type]}</span>
                      <span className="web-intelligence-link-text" dir="auto">{link.text || hostname(link.url)}</span>
                      <ExternalLink size={12} aria-hidden="true"/>
                    </button>
                  ))}
                </div>}
              </div>
            );
          })}
        </div>
        <footer className="web-intelligence-footer">
          <span><Search size={12}/><b>MODE</b> {state?.mode ?? '—'}</span>
          <span><Layers size={12}/><b>SOURCES</b> {sources.length}</span>
          <span><Timer size={12}/><b>LATENCY</b> {Number.isFinite(state?.elapsed_ms) ? (state.elapsed_ms / 1000).toFixed(1) + 's' : '—'}</span>
        </footer>
      </>}
    </section>
  );
}
