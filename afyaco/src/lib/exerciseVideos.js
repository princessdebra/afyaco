// Demonstration-video lookup over the vendored index of the free exercise
// database (src/data/exerciseVideos.json — metadata only; the videos stream
// from that project's host). Loaded on demand: the index is ~400 KB.

let pending;
export function loadExerciseVideos() {
  pending ??= import('../data/exerciseVideos.json').then((m) => m.default.exercises);
  return pending;
}

const FILLER = new Set(['the', 'a', 'with', 'and', 'on', 'of', 'to', 'machine', 'exercise']);

export function nameTokens(name) {
  return (name || '').toLowerCase()
    .replace(/\(.*?\)/g, ' ')
    .replace(/\b(push|pull|sit|chin|step)[\s-]?ups?\b/g, '$1up')
    .replace(/\bbiceps?\b/g, 'bicep').replace(/\btriceps?\b/g, 'tricep')
    .replace(/[^a-z0-9 ]+/g, ' ')
    .split(/\s+/)
    .filter((t) => t && !FILLER.has(t))
    .map((t) => (t.length > 3 && t.endsWith('s') ? t.slice(0, -1) : t));
}

function similarity(a, b) {
  const A = new Set(a);
  const B = new Set(b);
  let shared = 0;
  A.forEach((t) => { if (B.has(t)) shared += 1; });
  return shared / (A.size + B.size - shared || 1);
}

// Returns the database entry for an exercise name, or null when nothing is
// close enough — a wrong demonstration is worse than none.
export function findExerciseVideo(exercises, name) {
  const wanted = nameTokens(name);
  if (!wanted.length) return null;
  let best = null;
  let bestScore = 0;
  for (const ex of exercises) {
    for (const label of [ex.name, ...ex.aliases]) {
      const score = similarity(wanted, nameTokens(label));
      if (score > bestScore) { best = ex; bestScore = score; }
    }
  }
  return bestScore >= 0.6 ? best : null;
}

export const youtubeSearchUrl = (name) => `https://www.youtube.com/results?search_query=${encodeURIComponent(`how to do ${name} proper form`)}`;
