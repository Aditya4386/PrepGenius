import { useCallback, useEffect, useRef, useState } from 'react';

const Recognition = window.isSecureContext && (window.SpeechRecognition || window.webkitSpeechRecognition);
const synth = window.speechSynthesis;
export const speechLocales = {
  'en-IN': 'Indian English',
  'en-US': 'American English',
  'en-GB': 'British English',
};
const defaultLocale = 'en-IN';
const localeKey = 'prepgenius_interview_locale';

export function useSpeechLocale() {
  const [locale, setLocale] = useState(() => {
    try {
      const saved = localStorage.getItem(localeKey);
      if (Object.hasOwn(speechLocales, saved)) return saved;
    } catch { /* Storage may be unavailable in a private window. */ }
    return defaultLocale;
  });

  function selectLocale(value) {
    setLocale(value);
    try { localStorage.setItem(localeKey, value); } catch { /* Keep the in-memory choice. */ }
  }

  return [locale, selectLocale];
}

function normalizeLocale(lang) {
  return lang.toLowerCase().replaceAll('_', '-');
}

const errors = {
  'not-allowed': 'Allow microphone access in site settings, then retry or type.',
  'no-speech': 'No speech detected. Try again or type your answer.',
  'audio-capture': 'Check your microphone connection or type your answer.',
  'language-not-supported': 'This speech service does not support that language. Choose another English option or type your answer.',
  network: 'Speech service unavailable. Check your connection or type.',
};

export function useInterviewVoice(question, setAnswer, locale = defaultLocale) {
  const [mode, setMode] = useState('idle');
  const [message, setMessage] = useState('');
  const [muted, setMuted] = useState(false);
  const mic = useRef(null);
  const voice = useRef(null);
  const generation = useRef(0);

  const stop = useCallback(() => {
    generation.current++;
    const active = mic.current;
    mic.current = null;
    active?.abort();
    synth?.cancel();
    setMode('idle');
  }, []);

  useEffect(() => {
    function choose() {
      const voices = synth?.getVoices() || [];
      const english = voices.filter(v => /^en(?:[-_]|$)/i.test(v.lang));
      voice.current = english.find(v => normalizeLocale(v.lang) === normalizeLocale(locale))
        || english.find(v => v.default) || english[0] || null;
    }
    function hide() { if (document.hidden) stop(); }
    choose();
    synth?.addEventListener('voiceschanged', choose);
    document.addEventListener('visibilitychange', hide);
    return () => {
      synth?.removeEventListener('voiceschanged', choose);
      document.removeEventListener('visibilitychange', hide);
      stop();
    };
  }, [locale, stop]);

  const play = useCallback(() => {
    stop();
    setMessage('');
    if (!synth || !question || muted || document.hidden) return;
    const token = generation.current;
    const selectedVoice = voice.current;
    if (selectedVoice && normalizeLocale(selectedVoice.lang) !== normalizeLocale(locale)) {
      setMessage(`No ${speechLocales[locale]} voice is installed. Playing questions in ${selectedVoice.lang}.`);
    }
    const sentences = question.match(/[^.!?]+[.!?]*/g) || [question];
    setMode('speaking');
    function next() {
      if (token !== generation.current) return;
      if (!sentences.length) return setMode('idle');
      const speech = new SpeechSynthesisUtterance(sentences.shift());
      speech.lang = selectedVoice?.lang.replaceAll('_', '-') || locale;
      if (selectedVoice) speech.voice = selectedVoice;
      speech.onend = next;
      speech.onerror = () => {
        if (token !== generation.current) return;
        setMessage('Playback failed. Read the question or try replaying it.');
        stop();
      };
      synth.speak(speech);
    }
    next();
  }, [question, locale, muted, stop]);

  useEffect(() => {
    play();
    return stop;
  }, [play, stop]);

  function record() {
    if (mic.current) return mic.current.stop();
    stop();
    setMessage('');
    const recorder = new Recognition();
    recorder.lang = locale;
    recorder.interimResults = true;
    mic.current = recorder;
    recorder.onresult = event => {
      if (mic.current !== recorder) return;
      setAnswer(Array.from(event.results, r => r[0].transcript).join(' ').slice(0, 4000));
    };
    recorder.onend = () => {
      if (mic.current !== recorder) return;
      mic.current = null;
      setMode('reviewing');
    };
    recorder.onerror = event => {
      if (mic.current !== recorder) return;
      setMessage(errors[event.error] || 'Recording failed. Retry or type your answer.');
      recorder.onend();
    };
    try {
      recorder.start();
      setMode('listening');
    } catch {
      recorder.onerror({ error: 'audio-capture' });
    }
  }

  return { mode, message, muted, setMuted, play, record, stop,
    canRecord: Boolean(Recognition), canPlay: Boolean(synth) };
}
