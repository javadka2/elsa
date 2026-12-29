// Sound markers such as {kiss} or {giggle} are written by the model for the voice service.
// The screen never shows them (same rules as emotion/vocal.py: strip_display).
const KNOWN = [
  'laugh', 'laughs', 'laughing', 'lol', 'laugh_loud', 'loud_laugh', 'giggle', 'giggles', 'chuckle', 'chuckles',
  'soft_laugh', 'softlaugh', 'laugh_soft', 'smile', 'smiles', 'smiling', 'grin', 'kiss', 'kisses', 'mwah',
  'blow_kiss', 'kiss_sound', 'blows_a_kiss', 'cry', 'cries', 'crying', 'sob', 'sobs', 'weep', 'weeps',
  'sigh', 'sighs', 'gasp', 'gasps', 'oh', 'whisper', 'whispers', 'ahem', 'clear_throat', 'cough',
];
const MARKER = new RegExp('\\{\\s*(?:' + KNOWN.join('|') + ')\\s*\\}', 'gi');
const ACTION = /\*\s*(?:laughs?|laughing|giggles?|chuckles?|smiles?|smiling|kisses|blows? a kiss|cries|crying|sobs?|sighs?|gasps?|whispers?)(?:\s+(?:softly|gently|loudly|warmly|quietly|a little))?\s*\*/gi;
// A marker that is still arriving in a stream, e.g. "{ki" at the very end.
const PARTIAL = /\{[A-Za-z _-]{0,24}$/;

export function stripVocalCues(text) {
  if (!text) return text ?? '';
  return String(text)
    .replace(MARKER, ' ')
    .replace(ACTION, ' ')
    .replace(PARTIAL, '')
    .replace(/[ \t]{2,}/g, ' ')
    .replace(/ +([.,!?;:؟،])/g, '$1')
    .trim();
}
