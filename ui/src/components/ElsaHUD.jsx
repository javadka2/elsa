import { useEffect, useMemo, useRef, useState } from 'react';
import OrbScene from './components/OrbScene.jsx';
import SystemMonitor from './components/SystemMonitor.jsx';
import ChatPanel from './components/ChatPanel.jsx';
import DockComets from './components/DockComets.jsx';
import WebIntelligence from './components/WebIntelligence.jsx';
import EmotionIntelligence from './components/EmotionIntelligence.jsx';
import './elsa-hud.css';

const INITIAL_STATS = {
  cpu: 36,
  memoryUsed: 62,
  storageUsed: 42,
  temperature: 53,
  latency: 14,
  cpuCores: 12,
  memoryDetail: '10.1 / 16 GB',
  storageDetail: '476 GB available',
};

export default function ElsaHUD({
  assistantName = 'ALEXA',
  messages,
  onSendMessage,
  onToggleMic,
  isProcessing = false,
  isSpeaking = false,
  audioLevel = 0,
  systemStats,
  connection = 'online',
  onCancel,
  pendingConfirm = null,
  activeTool = null,
  permissionNotice = null,
  onFileAction,
  onOpenSettings,
  webState = null,
  onOpenWebSource,
  emotionState = null,
  speechLanguage = 'fa-IR',
}) {
  const [mode, setMode] = useState('idle');
  const [demoStats, setDemoStats] = useState(INITIAL_STATS);
  const dockRef = useRef(null);

  // Report the dock rectangle to Electron so the native blur window sits exactly behind it.
  useEffect(() => {
    const el = dockRef.current;
    const report = window.elsaDesktop?.reportDock;
    if (!el || !report) return undefined;
    const send = () => {
      const r = el.getBoundingClientRect();
      report({ x: r.left, y: r.top, width: r.width, height: r.height });
    };
    send();
    const observer = new ResizeObserver(send);
    observer.observe(el);
    window.addEventListener('resize', send);
    return () => {
      observer.disconnect();
      window.removeEventListener('resize', send);
    };
  }, []);

  useEffect(() => {
    if (systemStats) return undefined;
    const timer = window.setInterval(() => {
      setDemoStats((previous) => ({
        ...previous,
        cpu: Math.max(18, Math.min(72, previous.cpu + (Math.random() - 0.51) * 7)),
        memoryUsed: Math.max(44, Math.min(82, previous.memoryUsed + (Math.random() - 0.52) * 1.6)),
        storageUsed: Math.max(30, Math.min(70, previous.storageUsed + (Math.random() - 0.5) * 0.5)),
        temperature: Math.max(46, Math.min(63, previous.temperature + (Math.random() - 0.52) * 2.2)),
        latency: Math.max(10, Math.min(25, Math.round(previous.latency + (Math.random() - 0.5) * 4))),
      }));
    }, 2100);
    return () => window.clearInterval(timer);
  }, [systemStats]);

  useEffect(() => {
    if (isSpeaking) setMode('speaking');
    else if (!isProcessing && mode === 'speaking') setMode('idle');
  }, [isSpeaking, isProcessing, mode]);

  const activeMode = useMemo(() => (isSpeaking ? 'speaking' : isProcessing ? 'thinking' : mode), [isSpeaking, isProcessing, mode]);
  const stats = systemStats ?? demoStats;
  // The Mac exposes no CPU temperature without root, so with the real engine the
  // left readout shows how fast ALEXA answered; demo mode keeps CORE TEMP.
  const hasTemperature = typeof stats.temperature === 'number';
  const leftValue = hasTemperature
    ? String(stats.temperature.toFixed(1)) + '°'
    : typeof stats.latency === 'number'
      ? String((stats.latency / 1000).toFixed(1)) + 's'
      : '—';
  const leftLabel = hasTemperature ? 'CORE TEMP' : 'LATENCY';
  // With the real engine this shows how much RAM the loaded Ollama models use.
  const hasModelRam = typeof stats.modelMemoryGB === 'number';
  const statusLabel = { online: 'ONLINE', connecting: 'CONNECTING', offline: 'OFFLINE' }[connection] ?? 'ONLINE';

  return (
    <main className="elsa-root">
      <div className="hud-frame">
        <div className="frame-corner frame-corner-tl" />
        <div className="frame-corner frame-corner-tr" />
        <div className="frame-corner frame-corner-bl" />
        <div className="frame-corner frame-corner-br" />
        <div className="frame-edge frame-edge-left" />
        <div className="frame-edge frame-edge-right" />
        <div className="frame-bottom-detail frame-bottom-detail-left" />
        <div className="frame-bottom-detail frame-bottom-detail-right" />
        <div className="frame-ticks frame-ticks-top" />
        <div className="frame-ticks frame-ticks-bottom" />
        <div className="frame-node frame-node-a" /><div className="frame-node frame-node-b" />
        <div className="frame-node frame-node-c" /><div className="frame-node frame-node-d" />

        <div className="frame-title-badge">
          <span className="title-ring" aria-hidden="true" />
          <span className="title-text">{assistantName}</span>
        </div>

        <div className="frame-top-accent frame-top-accent-left" />
        <div className="frame-top-accent frame-top-accent-right" />
      </div>

      {import.meta.env.VITE_ELSA_WEB_PANEL !== '0' && <WebIntelligence state={webState} connection={connection} isProcessing={isProcessing}
        onSend={onSendMessage} onCancel={onCancel} onOpenSource={onOpenWebSource} />}
      {import.meta.env.VITE_ELSA_EMOTION_PANEL !== '0' && <EmotionIntelligence state={emotionState} connection={connection} />}
      <section className="main-hud-panel" ref={dockRef}>
        <div className="dock-tab dock-tab-top" />
        <div className="dock-tab dock-tab-bottom" />
        <DockComets />
        <SystemMonitor stats={stats} />

        <section className="hud-panel core-stage glass-panel">
          <div className="center-panel-status">{statusLabel}</div>
          <div className="orb-stage orb-stage-clean">
            <div className="orb-halo orb-halo-one" />
            <div className="orb-halo orb-halo-two" />
            <div className="orb-grid-disc" />
            <div className="orb-crosshair crosshair-horizontal" />
            <div className="orb-crosshair crosshair-vertical" />
            <div className="orb-tick-ring"><span /><span /><span /><span /><span /><span /><span /><span /></div>
            <OrbScene audioLevel={audioLevel} mode={activeMode} />
            <div className="orb-side-label orb-side-label-left"><strong>{leftValue}</strong><span>{leftLabel}</span></div>
            <div
              className="orb-side-label orb-side-label-right"
              title={(stats.models ?? []).map((model) => String(model.name) + '  ' + String(model.gb) + ' GB').join('\n')}
            >
              <strong>{hasModelRam ? String(stats.modelMemoryGB.toFixed(1)) + 'GB' : String(Number(stats.storageUsed ?? 0).toFixed(1)) + '%'}</strong>
              <span>{hasModelRam ? 'MODEL RAM' : 'FIELD SYNC'}</span>
            </div>
            <div className="orb-bottom-readout">
              <span>FIELD STABILITY 99.7%</span>
              <div className="stability-bars">{Array.from({ length: 12 }, (_, i) => <i key={i} />)}</div>
            </div>
            <div className="orb-panel-frame" />
          </div>
        </section>

        <ChatPanel
          messages={messages}
          onSendMessage={onSendMessage}
          isProcessing={isProcessing}
          onCancel={onCancel}
          pendingConfirm={pendingConfirm}
          activeTool={activeTool}
          permissionNotice={permissionNotice}
          onFileAction={onFileAction}
          onOpenSettings={onOpenSettings}
          onToggleMic={onToggleMic}
          onModeChange={setMode}
          mode={activeMode}
          speechLanguage={speechLanguage}
        />
      </section>
    </main>
  );
}
