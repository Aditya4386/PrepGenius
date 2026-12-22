import { useCallback, useEffect, useRef, useState } from 'react';

const Recognition = window.isSecureContext && (window.SpeechRecognition || window.webkitSpeechRecognition);
const synth = window.speechSynthesis;
const errors = {
  'not-allowed': 'Allow microphone access in site settings, then retry or type.',
  'no-speech': 'No speech detected. Try again or type your answer.',
  'audio-capture': 'Check your microphone connection or type your answer.',
  network: 'Speech service unavailable. Check your connection or type.',
};

export function useInterviewVoice(question, setAnswer) {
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
      voice.current = voices.find(v => v.lang === navigator.language && v.lang.startsWith('en'))
        || voices.find(v => v.lang.startsWith('en')) || null;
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
  }, [stop]);

  const play = useCallback(() => {
    stop();
    setMessage('');
    if (!synth || !question || muted || document.hidden) return;
    const token = generation.current;
    const sentences = question.match(/[^.!?]+[.!?]*/g) || [question];
    setMode('speaking');
    function next() {
      if (token !== generation.current) return;
      if (!sentences.length) return setMode('idle');
      const speech = new SpeechSynthesisUtterance(sentences.shift());
      speech.lang = voice.current?.lang || 'en-US';
      if (voice.current) speech.voice = voice.current;
      speech.onend = next;
      speech.onerror = () => {
        if (token !== generation.current) return;
        setMessage('Playback failed. Read the question or try replaying it.');
        stop();
      };
      synth.speak(speech);
    }
    next();
  }, [question, muted, stop]);

  useEffect(() => {
    play();
    return stop;
  }, [play, stop]);

  function record() {
    if (mic.current) return mic.current.stop();
    stop();
    setMessage('');
    const recorder = new Recognition();
    recorder.lang = 'en-US';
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
