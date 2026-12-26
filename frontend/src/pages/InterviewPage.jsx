import React, { useEffect, useState } from 'react';
import { ArrowRight, Mic, Volume2 } from 'lucide-react';
import { fetchProfile, getAuthHeaders } from '../services/api';
import { TARGET_ROLE_CATEGORIES } from '../utils/constants';
import { speechLocales, useInterviewVoice, useSpeechLocale } from '../voice/useInterviewVoice';

const card = 'rounded-2xl border border-slate-800 bg-slate-900/70 p-5 sm:p-7 space-y-5';
const button = 'inline-flex items-center justify-center gap-2 rounded-lg px-4 py-2.5 text-sm font-semibold disabled:opacity-50 disabled:cursor-not-allowed';
const primary = button + ' bg-blue-600 hover:bg-blue-500 text-white';
const secondary = button + ' bg-slate-800 hover:bg-slate-700 text-slate-100';
const field = 'mt-2 block w-full rounded-lg border border-slate-700 bg-slate-950 p-3 text-slate-100 focus:outline-none focus:ring-2 focus:ring-blue-500';
const types = { technical: 'Technical', hr: 'HR', mixed: 'Mixed' };

async function request(path = '', body) {
  const response = await fetch('/api/v1/interviews' + path, {
    method: body ? 'POST' : 'GET', headers: getAuthHeaders(), body: JSON.stringify(body),
  });
  const data = await response.json().catch(() => null);
  if (!response.ok || !data) {
    throw new Error(typeof data?.detail === 'string' ? data.detail : data?.detail?.[0]?.msg || 'Unable to load interview. Try again.');
  }
  return data;
}

function SpeechLanguage({ locale, onLocaleChange, disabled }) {
  return <label className="block text-sm text-slate-300">Speech language
    <select className={field} value={locale} disabled={disabled}
      onChange={event => onLocaleChange(event.target.value)}>
      {Object.entries(speechLocales).map(([code, name]) => <option key={code} value={code}>{name}</option>)}
    </select>
  </label>;
}

function Setup({ start, busy, locale, onLocaleChange }) {
  const [role, setRole] = useState('');
  useEffect(() => {
    fetchProfile().then(p => setRole(old => old || p.target_role || '')).catch(() => {});
  }, []);
  return <form className={card} onSubmit={event => {
    event.preventDefault();
    const values = Object.fromEntries(new FormData(event.currentTarget));
    start('', { ...values, topic: values.topic.trim() || 'General' });
  }}>
    <h2 className="text-xl font-semibold">Set up your interview</h2>
    <fieldset disabled={busy} className="grid gap-5 sm:grid-cols-2 text-sm text-slate-300">
      <label>Target role<input className={field} name="role" required minLength={2} maxLength={100}
        placeholder="Backend Developer" list="roles" value={role} onChange={e => setRole(e.target.value)} /></label>
      <datalist id="roles">{TARGET_ROLE_CATEGORIES.flatMap(group => group.roles).map(r => <option key={r} value={r} />)}</datalist>
      <label>Focus topic (optional)<input className={field} name="topic" maxLength={120} placeholder="General practice" /></label>
      <label>Interview type<select name="type" defaultValue="mixed" className={field}>
        {Object.entries(types).map(([value, title]) => <option key={value} value={value}>{title}</option>)}
      </select></label>
      <label>Difficulty<select name="difficulty" defaultValue="medium" className={field}>
        <option value="easy">Easy</option><option value="medium">Medium</option><option value="hard">Hard</option>
      </select></label>
      <label>Main questions<input name="count" className={field} type="number" min="1" max="10" defaultValue="5" required /></label>
      <label>Follow-ups per question<input name="max_followups" className={field} type="number" min="0" max="2" defaultValue="1" required /></label>
      <SpeechLanguage locale={locale} onLocaleChange={onLocaleChange} />
    </fieldset>
    <p className="text-sm text-slate-400">Questions play aloud when supported. Your submitted answers go to the AI provider and are saved for review.</p>
    <button className={primary} disabled={busy}>Start interview <ArrowRight size={16} /></button>
  </form>;
}

function Practice({ session, run, busy, locale, onLocaleChange }) {
  const [answer, setAnswer] = useState('');
  const q = session.current;
  const voice = useInterviewVoice(q.question, setAnswer, locale);
  const listening = voice.mode === 'listening';
  function send(action) {
    voice.stop();
    run('/' + session.id + '/' + action, {
      turn_index: q.turn_index, ...(action === 'answers' && { answer }),
    }).then(ok => { if (ok) setAnswer(''); });
  }
  return <section className={card}>
    <div className="flex flex-wrap gap-3 justify-between text-sm text-blue-300">
      <span>Question {q.number} of {session.setup.count} {q.follow_up > 0 && '· Follow-up ' + q.follow_up}</span>
      <span>{types[q.kind]} · {session.setup.role}</span>
    </div>
    <progress className="w-full h-1.5 accent-blue-500" value={q.number} max={session.setup.count} />
    <h2 aria-live="polite" className="text-xl sm:text-2xl leading-relaxed font-medium">{q.question}</h2>
    {(voice.canRecord || voice.canPlay) &&
      <SpeechLanguage locale={locale} onLocaleChange={onLocaleChange} disabled={busy || listening} />}
    {voice.canPlay && <div className="flex gap-2">
      <button className={secondary} disabled={busy || listening || voice.muted} onClick={voice.play}>
        <Volume2 size={16} /> {voice.mode === 'speaking' ? 'Restart question' : 'Replay'}
      </button>
      <button className={secondary} disabled={busy || listening} onClick={() => voice.setMuted(!voice.muted)}>
        {voice.muted ? 'Unmute' : 'Mute'}
      </button>
    </div>}
    <label className="block text-sm">Your answer
      <textarea className={field} rows={6} maxLength={4000} value={answer} disabled={busy} readOnly={listening}
        placeholder="Type here or record an answer. You can edit it before sending." onChange={e => setAnswer(e.target.value)} />
    </label>
    <p className="text-xs text-slate-400">{voice.canRecord
      ? 'Recording replaces the text above. Your browser may send audio to its speech provider.'
      : 'Voice answers require a supported browser such as Chrome or Edge on HTTPS or localhost. You can type instead.'}</p>
    {voice.message && <p role="alert" className="text-amber-300">{voice.message}</p>}
    <div className="flex flex-wrap gap-3">
      {voice.canRecord && <button className={secondary} disabled={busy || voice.mode === 'speaking'} onClick={voice.record}>
        <Mic size={16} />{listening ? 'Stop recording' : answer ? 'Record again' : 'Record'}
      </button>}
      <button className={primary} disabled={busy || listening || !answer.trim()} onClick={() => send('answers')}>Submit answer</button>
      {q.turn_index > 1 && <button className={secondary} disabled={busy || listening || !!answer.trim()}
        onClick={() => send('finish')}>Finish early</button>}
    </div>
    <p className="text-xs text-slate-400">Only submitted answers are saved. Feedback appears at the end.</p>
  </section>;
}

function Review({ session }) {
  const { summary, turns } = session;
  return <section className={card}>
    <h2 className="text-xl font-semibold">{session.setup.role} · {summary.overall_score}/100</h2>
    <p>{summary.strengths}</p>
    <h3 className="font-semibold text-blue-300">What to practice next</h3>
    <p>{summary.next_steps}</p>
    {summary.weak_topics.length > 0 && <p>Focus areas · {summary.weak_topics.join(', ')}</p>}
    {turns.map(turn => <details key={turn.turn_index} className="border-t border-slate-700 pt-4 space-y-3">
      <summary className="cursor-pointer font-medium">{turn.turn_index}. {turn.question} · {turn.score}/100</summary>
      <p className="whitespace-pre-wrap text-slate-400">{turn.answer}</p>
      <div className="flex flex-wrap gap-3 text-sm text-blue-300 capitalize">
        {Object.entries(turn.dimensions).map(([key, value]) => <span key={key}>{key} {value}/10</span>)}
      </div>
      <p>{turn.feedback}</p><p>{turn.improvement}</p>
    </details>)}
  </section>;
}

export default function InterviewPage() {
  const [locale, onLocaleChange] = useSpeechLocale();
  const [history, setHistory] = useState([]);
  const [session, setSession] = useState(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  useEffect(() => {
    let active = true;
    request().then(rows => { if (active) setHistory(rows); }).catch(e => { if (active) setError(e.message); });
    return () => { active = false; };
  }, [session]);

  async function run(path, body) {
    setBusy(true);
    setError('');
    try {
      setSession(await request(path, body));
      return true;
    } catch (e) {
      setError(e.message);
      return false;
    } finally { setBusy(false); }
  }

  return <div className="space-y-6 break-words">
    <div className="flex justify-between flex-wrap items-center gap-3">
      <h1 className="font-bold text-3xl tracking-tight">Mock interview</h1>
      {session && <button className={secondary} disabled={busy} onClick={() => { setError(''); setSession(null); }}>Back to interviews</button>}
    </div>
    {error && <p role="alert" className="text-amber-300">{error}</p>}
    {busy && <p role="status" className="text-blue-300">Preparing your interview…</p>}
    {session ? session.summary ? <Review session={session} /> :
      <Practice session={session} run={run} busy={busy} locale={locale} onLocaleChange={onLocaleChange} />
      : <div className="grid lg:grid-cols-3 gap-5 items-start">
        <div className="lg:col-span-2">
          <Setup start={run} busy={busy} locale={locale} onLocaleChange={onLocaleChange} />
        </div>
        <aside className={card}>
          <h2 className="text-lg font-semibold">Session history</h2>
          {!history.length && <p className="text-slate-400 text-sm">Start a session to save your progress here.</p>}
          {history.map(row => <button key={row.id} disabled={busy} className="block w-full text-left border-t border-slate-800 pt-4 hover:text-blue-300"
            onClick={() => run('/' + row.id)}>
            <span className="block font-medium">{row.setup.role}</span>
            <span className="block text-xs text-slate-400 my-1">{types[row.setup.type]} · {new Date(row.created_at).toLocaleString()}</span>
            <span className="text-sm text-blue-300">{row.summary ? 'Review · ' + row.summary.overall_score + '/100' : 'Resume interview'}</span>
          </button>)}
        </aside>
      </div>}
  </div>;
}
