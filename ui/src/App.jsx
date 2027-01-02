import ElsaHUD from './components/ElsaHUD.jsx';
import { useElsaBridge } from './lib/useElsaBridge.js';

// VITE_ELSA_DEMO=1 runs the HUD on its built-in demo data without the engine.
const DEMO = (import.meta.env.VITE_ELSA_DEMO ?? import.meta.env.VITE_EDITH_DEMO) === '1';

export default function App() {
  const bridge = useElsaBridge({ enabled: !DEMO });

  if (DEMO) return <ElsaHUD assistantName="ALEXA" />;

  return (
    <ElsaHUD
      assistantName="ALEXA"
      messages={bridge.messages}
      onSendMessage={bridge.sendMessage}
      onTranscribe={bridge.transcribe}
      isProcessing={bridge.isProcessing}
      isSpeaking={bridge.isSpeaking}
      audioLevel={bridge.audioLevel}
      systemStats={bridge.stats}
      connection={bridge.connection}
      onCancel={bridge.cancel}
      pendingConfirm={bridge.pendingConfirm}
      activeTool={bridge.activeTool}
      permissionNotice={bridge.permissionNotice}
      onFileAction={bridge.fileAction}
      onOpenSettings={bridge.openSettings}
      webState={bridge.webState}
      onOpenWebSource={bridge.openWebSource}
      emotionState={bridge.emotionState}
    />
  );
}
