import { useEffect, useRef, useState } from 'react';
import { stripVocalCues } from '../lib/vocalCues';
import { useVoiceInput } from '../lib/useVoiceInput';
import {
  Archive, Bot, Check, Copy, ExternalLink, File, FileCode, FileSpreadsheet, FileText, Film,
  FolderOpen, Image as ImageIcon, Mic, Music, Send, Square, UserRound,
} from 'lucide-react';

async function writeClipboard(text) {
  const value = String(text ?? '');
  if (window.elsaDesktop?.copyText) {
    const copied = await window.elsaDesktop.copyText(value);
    if (copied !== true) throw new Error('Clipboard write failed');
    return;
  }
  await navigator.clipboard.writeText(value);
}

function MessageCopy({ content }) {
  const [status, setStatus] = useState('idle');
  const timeout = useRef(null);
  useEffect(() => () => window.clearTimeout(timeout.current), []);
  const copy = async () => {
    try {
      await writeClipboard(content);
      setStatus('copied');
    } catch {
      setStatus('failed');
    }
    window.clearTimeout(timeout.current);
    timeout.current = window.setTimeout(() => setStatus('idle'), 1600);
  };
  return <button type="button" onClick={copy} title={status === 'failed' ? 'Copy failed' : 'Copy message'}
    aria-label={status === 'copied' ? 'Copied' : status === 'failed' ? 'Copy failed' : 'Copy message'}
    style={{ display: 'inline-flex', alignItems: 'center', gap: 3, marginTop: 3, padding: '2px 3px', fontSize: 10, lineHeight: 1, border: 0, background: 'transparent', color: 'inherit', opacity: .75, cursor: 'pointer' }}>
    {status === 'copied' ? <Check size={11} /> : <Copy size={11} />}
    <span>{status === 'copied' ? 'Copied' : status === 'failed' ? 'Copy failed' : 'Copy'}</span>
  </button>;
}

function CodeBlock({ code }) {
  const [copied, setCopied] = useState(false);
  const copy = async () => {
    try {
      await writeClipboard(code);
      setCopied(true);
      window.setTimeout(() => setCopied(false), 1400);
    } catch { /* clipboard blocked: nothing to do */ }
  };
  return (
    <pre className="code-block">
      <button type="button" className="code-copy" onClick={copy} aria-label="Copy code">{copied ? <Check size={13} /> : <Copy size={13} />}</button>
      <code>{code}</code>
    </pre>
  );
}

const KIND_ICON = {
  image: ImageIcon, screenshot: ImageIcon, video: Film, audio: Music, pdf: FileText, document: FileText, ebook: FileText,
  spreadsheet: FileSpreadsheet, presentation: FileText, code: FileCode, archive: Archive, installer: Archive, folder: FolderOpen,
};

function formatSize(bytes) {
  if (!Number.isFinite(Number(bytes)) || Number(bytes) <= 0) return '';
  const units = ['B', 'KB', 'MB', 'GB', 'TB'];
  let value = Number(bytes);
  let unit = 0;
  while (value >= 1024 && unit < units.length - 1) { value /= 1024; unit += 1; }
  return `${unit === 0 ? value : value.toFixed(1)} ${units[unit]}`;
}

const shortFolder = (folder = '') => String(folder).replace(/^\/Users\/[^/]+/, '~');

function FileCard({ file, onFileAction }) {
  const [copied, setCopied] = useState(false);
  const Icon = KIND_ICON[file.kind] ?? File;
  const copyPath = async () => {
    try {
      await writeClipboard(file.path);
      setCopied(true);
      window.setTimeout(() => setCopied(false), 1400);
    } catch { /* clipboard blocked */ }
  };
  const date = file.mtime ? String(file.mtime).slice(0, 10) : '';
  return (
    <div className="file-card">
      <div className="file-card-icon"><Icon size={18} /></div>
      <div className="file-card-main">
        <strong dir="auto" title={file.path}>{file.name}</strong>
        <span dir="auto">{[formatSize(file.size), date, shortFolder(file.folder)].filter(Boolean).join(' · ')}</span>
      </div>
      <div className="file-card-actions">
        <button type="button" title="Open" onClick={() => onFileAction?.('open', file.path)}><ExternalLink size={14} /></button>
        <button type="button" title="Reveal in Finder" onClick={() => onFileAction?.('reveal', file.path)}><FolderOpen size={14} /></button>
        <button type="button" title="Copy path" onClick={copyPath}>{copied ? <Check size={14} /> : <Copy size={14} />}</button>
      </div>
    </div>
  );
}

function FileCards({ files, onFileAction }) {
  if (!files?.length) return null;
  return <div className="file-cards">{files.map((file) => <FileCard key={file.path} file={file} onFileAction={onFileAction} />)}</div>;
}

// Text parts become paragraphs; ``` fenced parts become copyable code blocks.
const PERSIAN_SCRIPT = /[\u0600-\u06FF\u0750-\u077F\u08A0-\u08FF\uFB50-\uFDFF\uFE70-\uFEFF]/;
const hasPersian = (value) => PERSIAN_SCRIPT.test(String(value ?? ''));

function MessageBody({ content }) {
  return String(content ?? '').split('```').map((part, index) => {
    if (index % 2 === 1) return <CodeBlock key={index} code={part.replace(/^[^\n]*\n/, '').replace(/\n$/, '')} />;
    const text = part.trim();
    if (!text) return null;
    const isPersian = hasPersian(text);
    return (
      <p key={index} lang={isPersian ? 'fa' : 'en'} dir={isPersian ? 'rtl' : 'ltr'}>
        {text}
      </p>
    );
  });
}

function formatTime(value) {
  if (value === null) return '';
  if (!value) return new Date().toLocaleTimeString([], { hour: '2-digit', minute: '2-digit', hour12: false });
  const date = value instanceof Date ? value : new Date(value);
  return Number.isNaN(date.getTime()) ? '' : date.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit', hour12: false });
}

export default function ChatPanel({
  messages, onSendMessage, isProcessing = false, onModeChange,
  onCancel, pendingConfirm = null, activeTool = null,
  permissionNotice = null, onFileAction, onOpenSettings, onTranscribe,
}) {
  const [localMessages, setLocalMessages] = useState([
    { id: 'welcome', role: 'assistant', content: 'Systems are online and operating within normal parameters. How can I help you today?', timestamp: new Date() },
    { id: 'user-seed', role: 'user', content: "What's the system status?", timestamp: new Date() },
    { id: 'seed-reply', role: 'assistant', content: 'All core systems are stable. CPU 36%  |  Memory 62%  |  SSD 42%', timestamp: new Date() },
  ]);
  const [draft, setDraft] = useState('');
  const [localProcessing, setLocalProcessing] = useState(false);
  const [notice, setNotice] = useState('');
  const listRef = useRef(null);
  const shownMessages = messages ?? localMessages;
  const busy = isProcessing || localProcessing;
  const lastMessage = shownMessages[shownMessages.length - 1];
  const showTyping = busy && !(lastMessage?.role === 'assistant' && lastMessage?.streaming && lastMessage?.content);

  useEffect(() => {
    if (listRef.current) listRef.current.scrollTop = listRef.current.scrollHeight;
  }, [shownMessages, busy]);

  const [micNotice, setMicNotice] = useState(null);
  const voice = useVoiceInput({
    transcribe: onTranscribe ?? (() => Promise.reject(new Error('not connected'))),
    onText: (text) => { setMicNotice(null); return send(undefined, text); },
    onNotice: (message, url) => setMicNotice({ message, url }),
    disabled: busy || !onTranscribe,
  });

  const send = async (event, override) => {
    event?.preventDefault?.();
    const content = (override ?? draft).trim();
    if (!content || busy) return;
    if (override === undefined) setDraft('');
    setNotice('');
    const userMessage = { id: `user-${Date.now()}`, role: 'user', content, timestamp: new Date() };
    if (messages === undefined) setLocalMessages((previous) => [...previous, userMessage]);
    onModeChange?.('thinking');
    setLocalProcessing(true);
    try {
      if (onSendMessage) {
        const result = await onSendMessage(content);
        if (messages === undefined && typeof result === 'string' && result.trim()) {
          setLocalMessages((previous) => [...previous, { id: `assistant-${Date.now()}`, role: 'assistant', content: result, timestamp: new Date() }]);
        }
      } else {
        await new Promise((resolve) => window.setTimeout(resolve, 700));
        setLocalMessages((previous) => [...previous, {
          id: `assistant-${Date.now()}`,
          role: 'assistant',
          content: 'Demo mode is active. Connect your assistant API when you are ready.',
          timestamp: new Date(),
        }]);
      }
    } catch (error) {
      setNotice(error?.message || 'Could not reach the assistant service.');
    } finally {
      setLocalProcessing(false);
      onModeChange?.('idle');
    }
  };

  return (
    <section className="hud-panel glass-panel chat-panel-simplified">
      <div className="chat-messages" ref={listRef} aria-live="polite">
        {shownMessages.map((message, index) => {
          const isUser = message.role === 'user';
          return (
            <article className={`chat-message ${isUser ? 'user-message' : 'assistant-message'}`} key={message.id ?? `${message.role}-${index}`}>
              <div className="message-avatar">{isUser ? <UserRound size={16} /> : <Bot size={16} />}</div>
              <div className="message-content-wrap">
                <div className="message-meta"><strong>{isUser ? 'YOU' : 'ALEXA'}</strong><time>{formatTime(message.timestamp)}</time></div>
                <MessageBody content={stripVocalCues(message.content)} />
                <FileCards files={message.files} onFileAction={onFileAction} />
                {!message.streaming && message.content && <MessageCopy content={stripVocalCues(message.content)} />}
              </div>
            </article>
          );
        })}
        {showTyping && <article className="chat-message assistant-message typing-message"><div className="message-avatar"><Bot size={16} /></div><div className="message-content-wrap"><div className="message-meta"><strong>ALEXA</strong><span className="processing-label">PROCESSING</span></div><div className="typing-dots"><i /><i /><i /></div></div></article>}
      </div>

      <div className="session-divider"><span /><b>ALEXA SESSION</b><span /></div>
      {notice && <div className="chat-notice" role="status">{notice}</div>}
      {permissionNotice && (
        <div className="permission-notice" role="alert">
          <span>{permissionNotice.message}</span>
          {permissionNotice.url && onOpenSettings && (
            <button type="button" onClick={() => onOpenSettings(permissionNotice.url)}>System Settings</button>
          )}
        </div>
      )}
      {micNotice && (
        <div className="permission-notice" role="status">
          <span>{micNotice.message}</span>
          {micNotice.url && onOpenSettings && (
            <button type="button" onClick={() => onOpenSettings(micNotice.url)}>System Settings</button>
          )}
        </div>
      )}
      {activeTool && <div className="tool-chip" data-status={activeTool.status} data-safety={activeTool.safety}>⚙ {activeTool.name}</div>}
      {pendingConfirm && !busy && (
        <div className="confirm-row">
          <button type="button" className="confirm-yes" lang={hasPersian(pendingConfirm.confirmText) ? 'fa' : 'en'} dir="auto" onClick={(event) => send(event, pendingConfirm.confirmText)}>{pendingConfirm.confirmText}</button>
          <button type="button" className="confirm-no" lang={hasPersian(pendingConfirm.cancelText) ? 'fa' : 'en'} dir="auto" onClick={(event) => send(event, pendingConfirm.cancelText)}>{pendingConfirm.cancelText}</button>
        </div>
      )}

      <form className="composer composer-single" onSubmit={send}>
        <button
          className="icon-input icon-input-left mic-button"
          type="button"
          data-state={voice.state}
          style={{ '--mic-level': voice.level }}
          disabled={busy || !onTranscribe || voice.state === 'transcribing'}
          onClick={() => { setMicNotice(null); voice.toggle(); }}
          aria-label={voice.state === 'listening' ? 'Stop and send' : 'Speak to ALEXA'}
          aria-pressed={voice.state === 'listening'}
          title={voice.state === 'listening' ? 'Listening… click to send (Esc cancels)' : 'Click and speak'}
        ><Mic size={18} /></button>
        <textarea
          value={draft}
          onChange={(event) => setDraft(event.target.value)}
          onKeyDown={(event) => {
            if (event.key === 'Enter' && !event.shiftKey) {
              event.preventDefault();
              send(event);
            }
          }}
          placeholder={voice.state === 'listening' ? 'Listening…' : voice.state === 'transcribing' ? 'Understanding…' : 'Type a message to ALEXA...'}
          lang="fa"
          dir="auto"
          rows={1}
          aria-label="Message the assistant"
        />
        {busy && onCancel ? (
          <button className="icon-input icon-input-right send-button-inline stop-button" type="button" onClick={onCancel} aria-label="Stop answering"><Square size={15} /></button>
        ) : (
          <button className="icon-input icon-input-right send-button-inline" type="submit" disabled={!draft.trim() || busy} aria-label="Send message"><Send size={18} /></button>
        )}
      </form>
    </section>
  );
}
