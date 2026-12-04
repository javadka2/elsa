import { Cpu, Database, HardDrive, ShieldCheck } from 'lucide-react';

function MetricRow({ icon: Icon, label, value, percent, detail, accent = 'cyan' }) {
  return (
    <div className={`metric-row accent-${accent}`}>
      <div className="metric-icon"><Icon size={26} strokeWidth={1.65} /></div>
      <div className="metric-main">
        <div className="metric-heading"><span>{label}</span><strong>{value}</strong></div>
        <div className="meter-track"><span style={{ width: `${Math.max(0, Math.min(100, percent))}%` }} /></div>
        <div className="metric-detail"><span>{detail}</span><span>{Math.round(percent)}%</span></div>
      </div>
    </div>
  );
}

export default function SystemMonitor({ stats }) {
  const memoryUsed = stats.memoryUsed ?? 62;
  const storageUsed = stats.storageUsed ?? 42;
  const cpu = stats.cpu ?? 36;

  return (
    <section className="hud-panel glass-panel system-panel-simplified">
      <div className="system-status-line enlarged-status-line"><span><ShieldCheck size={18} /> CORE INTEGRITY</span><strong>OPTIMAL</strong></div>

      <div className="metric-list enlarged-metric-list">
        <MetricRow icon={Cpu} label="CPU LOAD" value={`${Math.round(cpu)}%`} percent={cpu} detail={`${stats.cpuCores ?? 12} logical cores`} />
        <MetricRow icon={Database} label="MEMORY" value={`${Math.round(memoryUsed)}%`} percent={memoryUsed} detail={`${stats.memoryDetail ?? '10.1 / 16 GB'}`} accent="blue" />
        <MetricRow icon={HardDrive} label="SSD STORAGE" value={`${Math.round(storageUsed)}%`} percent={storageUsed} detail={stats.storageDetail ?? '476 GB available'} accent="orange" />
      </div>
    </section>
  );
}
