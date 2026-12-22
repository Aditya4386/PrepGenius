import React, { useEffect, useState } from 'react';
import { ArrowRight, Mic, Volume2 } from 'lucide-react';
import { fetchProfile, getAuthHeaders } from '../services/api';
import { TARGET_ROLE_CATEGORIES } from '../utils/constants';
import { useInterviewVoice } from '../voice/useInterviewVoice';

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

function Setup({ start, busy }) {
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
    </fieldset>
    <p className="text-sm text-slate-400">Questions play aloud when supported. Your submitted answers go to the AI provider and are saved for review.</p>
    <button className={primary} disabled={busy}>Start interview <ArrowRight size={16} /></button>
  </form>;
}
