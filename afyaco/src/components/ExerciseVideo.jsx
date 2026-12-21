import { useEffect, useState } from 'react';
import { findExerciseVideo, loadExerciseVideos, youtubeSearchUrl } from '../lib/exerciseVideos';

const PREF_KEY = 'afyaco.demoModel';
function readPref() { try { return localStorage.getItem(PREF_KEY) === 'female' ? 'female' : 'male'; } catch { return 'male'; } }
function savePref(v) { try { localStorage.setItem(PREF_KEY, v); } catch { /* preference only */ } }

// Real demonstration video for an exercise, looked up by database id or by
// name. When there is no confident match, or the video host is unreachable,
// it offers a YouTube search instead of showing the wrong movement.
export default function ExerciseVideo({ name, id, details = false, fallback = null }) {
  const [entry, setEntry] = useState(undefined); // undefined = loading, null = no match
  const [model, setModel] = useState(readPref);
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    let live = true;
    setEntry(undefined); setFailed(false);
    loadExerciseVideos()
      .then((list) => { if (live) setEntry((id && list.find((e) => e.id === id)) || findExerciseVideo(list, name)); })
      .catch(() => { if (live) setEntry(null); });
    return () => { live = false; };
  }, [name, id]);

  const youtube = <a href={youtubeSearchUrl(name)} target="_blank" rel="noopener noreferrer" style={{ fontSize: 12.5 }}>Find a “{name}” demonstration on YouTube ↗</a>;
  if (entry === undefined) return <small className="slate">Loading demonstration…</small>;
  if (!entry || failed) return <div style={{ marginTop: 6 }}>{fallback || <small className="slate" style={{ display: 'block' }}>{failed ? 'The demonstration video could not be loaded.' : 'No demonstration video in the library for this exercise.'}</small>}<div style={{ marginTop: 6 }}>{youtube}</div></div>;

  const which = entry.videos[model] ? model : Object.keys(entry.videos)[0];
  const pick = (m) => { setModel(m); savePref(m); };
  return (
    <div style={{ display: 'flex', gap: 16, flexWrap: 'wrap', alignItems: 'flex-start', marginTop: 8 }}>
      <div style={{ flex: '1 1 260px', maxWidth: 400, minWidth: 0 }}>
        <div style={{ border: '1px solid var(--line, #dfe6e6)', borderRadius: 12, overflow: 'hidden', background: '#fff', lineHeight: 0 }}>
          <video key={entry.videos[which]} src={entry.videos[which]} poster={entry.thumbnails?.[which]} controls loop muted playsInline preload="none"
            onError={() => setFailed(true)} aria-label={`Demonstration video: ${entry.name}`}
            style={{ display: 'block', width: '100%', aspectRatio: '16 / 9', objectFit: 'contain', background: '#fff' }} />
        </div>
        <div style={{ display: 'flex', alignItems: 'center', gap: 6, marginTop: 8, flexWrap: 'wrap' }}>
          <small className="grow slate">Showing: <b>{entry.name}</b></small>
          {entry.videos.male && entry.videos.female && ['male', 'female'].map((m) => (
            <button key={m} className={`btn sm${which === m ? ' primary' : ''}`} aria-pressed={which === m} onClick={() => pick(m)}>{m === 'male' ? 'Male' : 'Female'}</button>
          ))}
        </div>
        <div style={{ marginTop: 6 }}>{youtube}</div>
      </div>
      {details && (
        <div style={{ flex: '1 1 240px', minWidth: 0, fontSize: 12.5 }}>
          {entry.steps.length > 0 && <ol style={{ paddingLeft: 18, margin: 0 }}>{entry.steps.map((s) => <li key={s} style={{ marginBottom: 4 }}>{s}</li>)}</ol>}
          {entry.mistakes.length > 0 && <p style={{ marginTop: 8 }}><b>Common mistakes:</b> {entry.mistakes.join('; ')}.</p>}
          {entry.breathing && <p><b>Breathing:</b> {entry.breathing}</p>}
        </div>
      )}
    </div>
  );
}
