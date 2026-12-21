import { useEffect, useId, useRef, useState } from 'react';
import Icon from './Icon';
import { initials } from './Brand';
import { api } from '../api/client';

const DOSAGE_FORMS = ['tablet', 'capsule', 'syrup', 'injection', 'cream', 'inhaler', 'drops', 'suppository'];
const ROUTES = ['oral', 'topical', 'IV', 'IM', 'subcutaneous', 'inhaled', 'rectal', 'ophthalmic', 'otic'];
const FREQUENCIES = ['once daily', 'twice daily', '3x daily', '4x daily', 'every 6 hours', 'every 8 hours', 'as needed (PRN)', 'at bedtime'];
const PRIORITIES = ['routine', 'urgent', 'immediate'];
const DIAGNOSIS_STATUSES = ['confirmed', 'provisional', 'differential', 'ruled_out'];
const TABS = [
  { key: 'diagnosis', label: 'Diagnosis', icon: 'stetho' },
  { key: 'prescription', label: 'Prescription', icon: 'pill' },
  { key: 'lab', label: 'Lab test', icon: 'flask' },
];

function composeDosage({ strength, dosageForm, doseAmount, doseUnit, route, frequency, duration }) {
  const parts = [];
  if (strength || dosageForm) parts.push([strength, dosageForm].filter(Boolean).join(' '));
  const admin = [doseAmount, doseUnit].filter(Boolean).join('');
  if (admin || route) parts.push([admin, route].filter(Boolean).join(' '));
  if (frequency) parts.push(frequency);
  if (duration) parts.push(`for ${duration}`);
  return parts.join(', ') || '—';
}

function age(dateOfBirth) {
  if (!dateOfBirth) return null;
  const dob = new Date(dateOfBirth);
  const diff = Date.now() - dob.getTime();
  return Math.floor(diff / (365.25 * 24 * 3600 * 1000));
}

const FOCUSABLE = 'a[href], button:not([disabled]), textarea:not([disabled]), input:not([disabled]), select:not([disabled]), [tabindex]:not([tabindex="-1"])';

// Opened from the provider's Chat/VideoCall header. Three tabs (Diagnosis,
// Prescription, Lab test) feed a shared order basket — the clinician can
// add several items from one consultation and issue them together, rather
// than being forced to submit one bare form at a time.
export default function ClinicalActionsModal({ consultationId, memberId, onClose, onDone }) {
  const [tab, setTab] = useState('diagnosis');
  const [context, setContext] = useState(null);
  const [contextError, setContextError] = useState('');
  const [basket, setBasket] = useState([]);
  const [dirty, setDirty] = useState({ diagnosis: false, prescription: false, lab: false });
  const [view, setView] = useState('form'); // form | confirmClose | review | results
  const [submitting, setSubmitting] = useState(false);
  const [results, setResults] = useState(null);

  const modalRef = useRef(null);
  const initialFocusRef = useRef(null);
  const previouslyFocused = useRef(null);
  // Esc is bound once (see below) but needs to see the CURRENT basket/view/
  // dirty state, not whatever they were on first mount — a ref sidesteps
  // the stale-closure trap without re-binding the listener on every change.
  const requestCloseRef = useRef(() => {});

  useEffect(() => {
    if (!memberId) return;
    api.getClinicalContext(memberId).then(setContext).catch((err) => setContextError(err.message || 'Could not load patient context.'));
  }, [memberId]);

  function addToBasket(item) {
    setBasket((b) => [...b, { localId: `${Date.now()}-${Math.random()}`, ...item }]);
  }
  function removeFromBasket(localId) {
    setBasket((b) => b.filter((i) => i.localId !== localId));
  }
  function setTabDirty(key, isDirty) {
    setDirty((d) => (d[key] === isDirty ? d : { ...d, [key]: isDirty }));
  }

  function requestClose() {
    if (submitting) return;
    const hasUnsaved = basket.length > 0 || Object.values(dirty).some(Boolean);
    if (hasUnsaved && view !== 'results') { setView('confirmClose'); return; }
    onClose();
  }
  requestCloseRef.current = requestClose;

  // Focus trap + initial focus + restore-on-close (brief §12). Tab-trapping
  // genuinely needs the capture phase to reliably beat the browser's own
  // focus-order handling. Escape is handled separately, below, as a normal
  // bubble-phase React onKeyDown on the modal itself — that way a nested
  // control (the ICD combobox) can call stopPropagation() on its OWN Escape
  // handling (close just the dropdown) and this never sees it, instead of a
  // capture-phase document listener firing first and closing the whole modal.
  useEffect(() => {
    previouslyFocused.current = document.activeElement;
    initialFocusRef.current?.focus();
    function onKeyDown(e) {
      if (e.key !== 'Tab') return;
      const focusable = Array.from(modalRef.current?.querySelectorAll(FOCUSABLE) || []);
      if (focusable.length === 0) return;
      const first = focusable[0];
      const last = focusable[focusable.length - 1];
      if (e.shiftKey && document.activeElement === first) { e.preventDefault(); last.focus(); }
      else if (!e.shiftKey && document.activeElement === last) { e.preventDefault(); first.focus(); }
    }
    document.addEventListener('keydown', onKeyDown, true);
    return () => {
      document.removeEventListener('keydown', onKeyDown, true);
      previouslyFocused.current?.focus?.();
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  function handleModalKeyDown(e) {
    if (e.key === 'Escape') requestCloseRef.current();
  }

  async function issueBasket() {
    setSubmitting(true);
    const outcomes = [];
    for (const item of basket) {
      try {
        if (item.type === 'diagnosis') await api.createDiagnosis(item.payload);
        else if (item.type === 'prescription') await api.createPrescription(item.payload);
        else await api.createLabOrderClinician(item.payload);
        outcomes.push({ label: item.label, ok: true });
      } catch (err) {
        outcomes.push({ label: item.label, ok: false, error: err.message || 'Failed to submit' });
      }
    }
    setResults(outcomes);
    setView('results');
    setSubmitting(false);
  }

  function finishUp() {
    const okCount = results.filter((r) => r.ok).length;
    const failCount = results.length - okCount;
    onDone(
      failCount === 0
        ? `${okCount} order${okCount === 1 ? '' : 's'} sent — they'll appear in the patient's tabs.`
        : `${okCount} order${okCount === 1 ? '' : 's'} sent, ${failCount} failed — check and retry the failed ones.`
    );
  }

  const basketCountByType = basket.reduce((acc, i) => ({ ...acc, [i.type]: (acc[i.type] || 0) + 1 }), {});
  const tabKeyToType = { diagnosis: 'diagnosis', prescription: 'prescription', lab: 'lab' };

  function handleTabKeyDown(e, idx) {
    if (e.key !== 'ArrowRight' && e.key !== 'ArrowLeft') return;
    e.preventDefault();
    const next = e.key === 'ArrowRight' ? (idx + 1) % TABS.length : (idx - 1 + TABS.length) % TABS.length;
    setTab(TABS[next].key);
    modalRef.current?.querySelector(`#ca-tab-${TABS[next].key}`)?.focus();
  }

  const memberAge = context ? age(context.date_of_birth) : null;
  const titleId = useId();

  return (
    <div className="ca-overlay" onMouseDown={(e) => { if (e.target === e.currentTarget) requestClose(); }}>
      <div className="ca-modal" role="dialog" aria-modal="true" aria-labelledby={titleId} ref={modalRef} onKeyDown={handleModalKeyDown}>
        <div className="ca-head">
          <h3 id={titleId}>Clinical actions</h3>
          <button className="btn sm ca-close" onClick={requestClose} disabled={submitting} aria-label="Close dialog"><Icon name="x" /></button>
        </div>

        {view === 'results' ? (
          <IssueResults results={results} onDone={finishUp} />
        ) : view === 'confirmClose' ? (
          <ConfirmClose onBack={() => setView('form')} onDiscard={onClose} />
        ) : view === 'review' ? (
          <ReviewBasket
            basket={basket}
            submitting={submitting}
            onBack={() => setView('form')}
            onRemove={removeFromBasket}
            onIssue={issueBasket}
          />
        ) : (
          <>
            <PatientBanner context={context} contextError={contextError} memberAge={memberAge} />

            <div className="ca-tablist" role="tablist" aria-label="Clinical action type">
              {TABS.map((t, idx) => (
                <button
                  key={t.key}
                  id={`ca-tab-${t.key}`}
                  role="tab"
                  aria-selected={tab === t.key}
                  aria-controls={`ca-panel-${t.key}`}
                  tabIndex={tab === t.key ? 0 : -1}
                  className="ca-tab"
                  onClick={() => setTab(t.key)}
                  onKeyDown={(e) => handleTabKeyDown(e, idx)}
                >
                  <Icon name={t.icon} /> {t.label}
                  {basketCountByType[tabKeyToType[t.key]] > 0 && <span className="ca-tab-count">{basketCountByType[tabKeyToType[t.key]]}</span>}
                </button>
              ))}
            </div>

            <div className="ca-body">
              <div id="ca-panel-diagnosis" role="tabpanel" aria-labelledby="ca-tab-diagnosis" hidden={tab !== 'diagnosis'}>
                <DiagnosisTab consultationId={consultationId} onAdd={addToBasket} onDirtyChange={(d) => setTabDirty('diagnosis', d)} initialFocusRef={tab === 'diagnosis' ? initialFocusRef : undefined} />
                <BasketMiniList basket={basket} type="diagnosis" onRemove={removeFromBasket} />
              </div>
              <div id="ca-panel-prescription" role="tabpanel" aria-labelledby="ca-tab-prescription" hidden={tab !== 'prescription'}>
                <PrescriptionTab consultationId={consultationId} context={context} onAdd={addToBasket} onDirtyChange={(d) => setTabDirty('prescription', d)} />
                <BasketMiniList basket={basket} type="prescription" onRemove={removeFromBasket} />
              </div>
              <div id="ca-panel-lab" role="tabpanel" aria-labelledby="ca-tab-lab" hidden={tab !== 'lab'}>
                <LabTab consultationId={consultationId} onAdd={addToBasket} onDirtyChange={(d) => setTabDirty('lab', d)} />
                <BasketMiniList basket={basket} type="lab" onRemove={removeFromBasket} />
              </div>
            </div>

            <div className="ca-footer">
              <small className="ca-footer-hint">
                {basket.length} order{basket.length === 1 ? '' : 's'} in basket
                {basket.length === 0 && ' — add at least one order to continue'}
              </small>
              <div style={{ display: 'flex', gap: 8 }}>
                <button className="btn sm" onClick={requestClose}>Cancel</button>
                <span title={basket.length === 0 ? 'Add at least one order to the basket first' : undefined}>
                  <button className="btn sm primary" disabled={basket.length === 0} onClick={() => setView('review')}>Review &amp; issue →</button>
                </span>
              </div>
            </div>
          </>
        )}
      </div>
    </div>
  );
}

function PatientBanner({ context, contextError, memberAge }) {
  const [showAllAllergies, setShowAllAllergies] = useState(false);
  const [showAllConditions, setShowAllConditions] = useState(false);

  if (contextError) return <div className="ca-banner"><small style={{ color: 'var(--warn-orange, #c0392b)' }}>{contextError}</small></div>;
  if (!context) return <div className="ca-banner"><small className="muted">Loading patient context…</small></div>;

  const allergies = context.allergies || [];
  const conditions = context.conditions || [];
  const visibleAllergies = showAllAllergies ? allergies : allergies.slice(0, 3);
  const visibleConditions = showAllConditions ? conditions : conditions.slice(0, 3);

  return (
    <section className="ca-banner" aria-label="Patient summary">
      <div className="ca-banner-top">
        <span className="avatar" style={{ width: 28, height: 28, fontSize: 11 }}>{initials(context.full_name || '')}</span>
        <span className="ca-banner-name" title={context.full_name}>{context.full_name}</span>
        <span className="ca-banner-sub">
          {[memberAge != null ? `${memberAge}y` : null, context.sex, context.patient_ref ? `ID ${context.patient_ref}` : null].filter(Boolean).join(' · ')}
        </span>
      </div>
      <div className="ca-chip-groups">
        <div className="ca-chip-group">
          <span className="ca-chip-label">Allergies</span>
          <ul className="ca-chip-list" aria-label="Allergies">
            {allergies.length === 0 ? (
              <li className="ca-chip-none">No known allergies</li>
            ) : (
              <>
                {visibleAllergies.map((a) => (
                  <li key={a.id} className="ca-chip allergy" title={`${a.substance}${a.reaction ? ` — ${a.reaction}` : ''} (${a.severity})`}>
                    <Icon name="alert" style={{ width: 11, height: 11, flex: 'none' }} /> {a.substance}
                  </li>
                ))}
                {!showAllAllergies && allergies.length > 3 && (
                  <li><button type="button" className="ca-chip more" onClick={() => setShowAllAllergies(true)}>+{allergies.length - 3} more</button></li>
                )}
              </>
            )}
          </ul>
        </div>
        <div className="ca-chip-group">
          <span className="ca-chip-label">Conditions</span>
          <ul className="ca-chip-list" aria-label="Conditions">
            {conditions.length === 0 ? (
              <li className="ca-chip-none">No known conditions</li>
            ) : (
              <>
                {visibleConditions.map((c) => (
                  <li key={c.id} className="ca-chip condition" title={c.name}>{c.name}</li>
                ))}
                {!showAllConditions && conditions.length > 3 && (
                  <li><button type="button" className="ca-chip more" onClick={() => setShowAllConditions(true)}>+{conditions.length - 3} more</button></li>
                )}
              </>
            )}
          </ul>
        </div>
      </div>
    </section>
  );
}

function BasketMiniList({ basket, type, onRemove }) {
  const items = basket.filter((i) => i.type === type);
  if (items.length === 0) return null;
  return (
    <div className="ca-basket">
      <div className="ca-basket-title">In basket ({items.length})</div>
      {items.map((item) => (
        <div key={item.localId} className="ca-basket-item">
          <div style={{ flex: 1, minWidth: 0 }}><b style={{ fontSize: 12.5 }}>{item.label}</b><small>{item.summary}</small></div>
          <button className="btn sm" onClick={() => onRemove(item.localId)} aria-label={`Remove ${item.label} from basket`}>Remove</button>
        </div>
      ))}
    </div>
  );
}

function IssueResults({ results, onDone }) {
  return (
    <div className="ca-body" style={{ paddingTop: 20 }}>
      <h4 style={{ marginTop: 0 }}>Results</h4>
      <div style={{ display: 'grid', gap: 8, marginBottom: 16 }}>
        {results.map((r, i) => (
          <div key={i} className="list-row" style={{ padding: '8px 0' }}>
            <span className={`tile-icon ${r.ok ? '' : 'orange'}`}><Icon name={r.ok ? 'check' : 'alert'} /></span>
            <div className="grow"><b>{r.label}</b>{!r.ok && <small style={{ color: 'var(--warn-orange, #c0392b)' }}>{r.error}</small>}</div>
            <span className={`pill ${r.ok ? '' : 'red'}`}>{r.ok ? 'Sent' : 'Failed'}</span>
          </div>
        ))}
      </div>
      <button className="btn primary" onClick={onDone}>Done</button>
    </div>
  );
}

function ConfirmClose({ onBack, onDiscard }) {
  return (
    <div className="ca-body" style={{ paddingTop: 20 }} role="alertdialog" aria-label="Discard unsaved orders?">
      <h4 style={{ marginTop: 0 }}>Discard unsaved orders?</h4>
      <p className="slate" style={{ fontSize: 12.5 }}>You have an order basket or draft that hasn't been issued yet. Closing now will lose it.</p>
      <div style={{ display: 'flex', gap: 8, marginTop: 16 }}>
        <button className="btn sm danger" onClick={onDiscard}>Discard and close</button>
        <button className="btn sm primary" onClick={onBack}>Keep editing</button>
      </div>
    </div>
  );
}

function ReviewBasket({ basket, submitting, onBack, onRemove, onIssue }) {
  return (
    <div className="ca-body" style={{ paddingTop: 20 }}>
      <h4 style={{ marginTop: 0 }}>Review before issuing</h4>
      <div className="stack" style={{ gap: 6 }}>
        <label className="ca-check"><input type="checkbox" disabled checked readOnly /> Confirm the correct member and consultation</label>
        <label className="ca-check"><input type="checkbox" disabled checked readOnly /> Review allergies, medications and relevant clinical context above</label>
      </div>
      <div style={{ display: 'grid', gap: 8, margin: '16px 0' }}>
        {basket.map((item) => (
          <div key={item.localId} className="list-row" style={{ padding: '10px 0' }}>
            <span className="tile-icon violet"><Icon name={item.type === 'diagnosis' ? 'stetho' : item.type === 'prescription' ? 'pill' : 'flask'} /></span>
            <div className="grow"><b>{item.label}</b><small>{item.summary}</small></div>
            <button className="btn sm" onClick={() => onRemove(item.localId)} disabled={submitting}>Remove</button>
          </div>
        ))}
      </div>
      <div style={{ display: 'flex', gap: 8 }}>
        <button className="btn sm primary" onClick={onIssue} disabled={submitting || basket.length === 0}>{submitting ? 'Issuing…' : 'Issue all orders'}</button>
        <button className="btn sm" onClick={onBack} disabled={submitting}>← Back</button>
      </div>
    </div>
  );
}

function DiagnosisTab({ consultationId, onAdd, onDirtyChange, initialFocusRef }) {
  const [query, setQuery] = useState('');
  const [results, setResults] = useState([]);
  const [loading, setLoading] = useState(false);
  const [searched, setSearched] = useState(false);
  const [activeIndex, setActiveIndex] = useState(-1);
  const [selected, setSelected] = useState(null);
  const [status, setStatus] = useState('provisional');
  const [isPrimary, setIsPrimary] = useState(true);
  const [rationale, setRationale] = useState('');
  const debounceRef = useRef(null);
  const listboxId = useId();

  useEffect(() => {
    onDirtyChange(Boolean(selected || query.trim() || rationale.trim()));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [selected, query, rationale]);

  useEffect(() => {
    clearTimeout(debounceRef.current);
    if (!query.trim() || selected) { setResults([]); setSearched(false); return; }
    setLoading(true);
    debounceRef.current = setTimeout(() => {
      api.searchIcd11(query).then((r) => { setResults(r); setActiveIndex(r.length ? 0 : -1); }).catch(() => setResults([])).finally(() => { setLoading(false); setSearched(true); });
    }, 300);
    return () => clearTimeout(debounceRef.current);
  }, [query, selected]);

  function pick(r) {
    setSelected(r); setQuery(r.title); setResults([]); setSearched(false);
  }

  function onComboKeyDown(e) {
    if (results.length === 0) return;
    if (e.key === 'ArrowDown') { e.preventDefault(); setActiveIndex((i) => Math.min(i + 1, results.length - 1)); }
    else if (e.key === 'ArrowUp') { e.preventDefault(); setActiveIndex((i) => Math.max(i - 1, 0)); }
    else if (e.key === 'Enter') { e.preventDefault(); if (activeIndex >= 0) pick(results[activeIndex]); }
    else if (e.key === 'Escape') { e.stopPropagation(); setResults([]); }
  }

  function add() {
    if (!selected) return;
    onAdd({
      type: 'diagnosis',
      label: `${selected.title} (${status})`,
      summary: selected.code + (isPrimary ? ' · primary' : ''),
      payload: { consultation_id: consultationId, icd_code: selected.code, status, is_primary: isPrimary, clinical_rationale: rationale || null },
    });
    setSelected(null); setQuery(''); setResults([]); setRationale(''); setStatus('provisional'); setIsPrimary(true);
  }

  return (
    <div className="stack" style={{ gap: 10 }}>
      <label className="field" style={{ marginTop: 0 }} htmlFor="ca-icd-search">Search diagnosis</label>
      <input
        id="ca-icd-search"
        ref={initialFocusRef}
        className="sel"
        role="combobox"
        aria-expanded={results.length > 0}
        aria-controls={listboxId}
        aria-activedescendant={activeIndex >= 0 ? `${listboxId}-opt-${activeIndex}` : undefined}
        autoComplete="off"
        value={query}
        onChange={(e) => { setQuery(e.target.value); setSelected(null); }}
        onKeyDown={onComboKeyDown}
        placeholder="e.g. hypertension, diabetes, migraine"
      />
      {loading && <small className="slate" style={{ display: 'flex', alignItems: 'center', gap: 6 }}><span className="call-spinner" style={{ borderTopColor: 'var(--teal-primary)', borderColor: 'var(--border)' }} /> Searching…</small>}
      {!loading && searched && results.length === 0 && !selected && (
        <small className="slate">No matches. Try a different term.</small>
      )}
      {!loading && !selected && results.length > 0 && (
        <ul className="ca-combobox-list" id={listboxId} role="listbox" aria-label="Diagnosis matches">
          {results.map((r, i) => (
            <li key={r.code} id={`${listboxId}-opt-${i}`} role="option" aria-selected={i === activeIndex}>
              <button type="button" className="ca-combobox-option" onMouseEnter={() => setActiveIndex(i)} onClick={() => pick(r)}>
                <b style={{ fontSize: 12.5, display: 'block' }}>{r.title}</b>
                <small className="slate">{r.code} · {r.chapter}</small>
              </button>
            </li>
          ))}
        </ul>
      )}

      {selected && (
        <>
          <div className="ca-icd-selected">
            <span className="ca-icd-code">{selected.code}</span>
            <b style={{ fontSize: 12.5 }}>{selected.title}</b>
            <button type="button" className="btn sm ca-icd-clear" onClick={() => { setSelected(null); setQuery(''); }} aria-label="Change diagnosis"><Icon name="x" /></button>
          </div>
          <label className="field">Diagnostic status
            <select className="sel" value={status} onChange={(e) => setStatus(e.target.value)}>
              {DIAGNOSIS_STATUSES.map((s) => <option key={s} value={s}>{s.replace('_', ' ')}</option>)}
            </select>
          </label>
          <label className="ca-check"><input type="checkbox" checked={isPrimary} onChange={(e) => setIsPrimary(e.target.checked)} /> Primary diagnosis for this encounter</label>
          <label className="field">Clinical rationale (optional)
            <textarea className="sel" rows={3} style={{ height: 'auto', padding: '8px 10px', resize: 'vertical' }} maxLength={500} value={rationale} onChange={(e) => setRationale(e.target.value)} placeholder="Supporting findings, evidence, uncertainty…" />
          </label>
          <small className="slate" style={{ display: 'block', marginTop: -4 }}>{rationale.length}/500</small>
          <button className="btn sm primary" type="button" onClick={add}>+ Add to basket</button>
        </>
      )}
    </div>
  );
}

function PrescriptionTab({ consultationId, context, onAdd, onDirtyChange }) {
  const [drug, setDrug] = useState('');
  const [strength, setStrength] = useState('');
  const [dosageForm, setDosageForm] = useState('');
  const [doseAmount, setDoseAmount] = useState('');
  const [doseUnit, setDoseUnit] = useState('');
  const [route, setRoute] = useState('');
  const [frequency, setFrequency] = useState('');
  const [duration, setDuration] = useState('');
  const [quantity, setQuantity] = useState('');
  const [refills, setRefills] = useState('');
  const [instructions, setInstructions] = useState('');
  const [overrideAck, setOverrideAck] = useState(false);
  const [overrideReason, setOverrideReason] = useState('');

  useEffect(() => {
    onDirtyChange(Boolean(drug.trim() || strength || dosageForm || doseAmount || route || frequency || duration || quantity || refills || instructions.trim()));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [drug, strength, dosageForm, doseAmount, route, frequency, duration, quantity, refills, instructions]);

  const allergyMatch = context && drug.trim()
    ? context.allergies.find((a) => drug.toLowerCase().includes(a.substance.toLowerCase()))
    : null;
  const duplicateMatch = context && drug.trim()
    ? context.current_medications.find((m) => m.drug && drug.toLowerCase().split(' ')[0] === m.drug.toLowerCase().split(' ')[0])
    : null;

  // Blocked until the clinician explicitly acknowledges the allergy and
  // states why they're prescribing anyway — this is a simple name-match,
  // not a real interaction engine, so a silent "add anyway" isn't enough.
  const blockedByAllergy = Boolean(allergyMatch) && !(overrideAck && overrideReason.trim());
  const canAdd = drug.trim() && !blockedByAllergy;

  function add() {
    const dosage = composeDosage({ strength, dosageForm, doseAmount, doseUnit, route, frequency, duration });
    onAdd({
      type: 'prescription',
      label: drug,
      summary: allergyMatch ? `${dosage} · allergy override recorded` : dosage,
      payload: {
        consultation_id: consultationId, drug_name: drug, dosage, strength: strength || null, dosage_form: dosageForm || null,
        route: route || null, frequency: frequency || null, duration: duration || null, quantity: quantity || null,
        refills: refills ? Number(refills) : null, instructions: instructions || null,
        // First-class fields — a dedicated, queryable audit entry on the
        // backend, not text buried inside instructions.
        allergy_override_substance: allergyMatch ? allergyMatch.substance : null,
        allergy_override_reason: allergyMatch ? overrideReason.trim() : null,
      },
    });
    setDrug(''); setStrength(''); setDosageForm(''); setDoseAmount(''); setDoseUnit(''); setRoute('');
    setFrequency(''); setDuration(''); setQuantity(''); setRefills(''); setInstructions('');
    setOverrideAck(false); setOverrideReason('');
  }

  return (
    <div className="stack" style={{ gap: 10 }}>
      <label className="field" style={{ marginTop: 0 }}>Medication
        <input className="sel" required value={drug} onChange={(e) => setDrug(e.target.value)} placeholder="e.g. Amoxicillin 500mg" />
      </label>
      {allergyMatch && (
        <div className="ca-alert-block" role="alert">
          <Icon name="alert" style={{ color: '#a3242a', marginTop: 2 }} />
          <div style={{ flex: 1 }}>
            <b>Possible allergy match</b>
            <p style={{ fontSize: 12, margin: '2px 0 10px' }}>Patient has a recorded <b>{allergyMatch.severity}</b> allergy to "{allergyMatch.substance}" — this is a name-match only, not a clinical interaction check. Confirm you've reviewed it before this can be added.</p>
            <label className="ca-check" style={{ marginBottom: 6 }}>
              <input type="checkbox" checked={overrideAck} onChange={(e) => setOverrideAck(e.target.checked)} />
              I've reviewed this and am prescribing anyway
            </label>
            <label className="field" style={{ marginTop: 4 }}>Reason for override
              <input className="sel" value={overrideReason} onChange={(e) => setOverrideReason(e.target.value)} placeholder="e.g. Prior tolerance confirmed with patient" disabled={!overrideAck} />
            </label>
          </div>
        </div>
      )}
      {duplicateMatch && (
        <div className="notice" style={{ background: '#fff8e8', borderColor: '#e99543' }}>
          <Icon name="alert" /><div><b>Possible duplicate therapy</b><br /><small>Patient already has an active prescription for "{duplicateMatch.drug}" — name-matching only, review before prescribing.</small></div>
        </div>
      )}
      <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 10 }}>
        <label className="field" style={{ marginTop: 0 }}>Strength
          <input className="sel" value={strength} onChange={(e) => setStrength(e.target.value)} placeholder="e.g. 500mg" />
        </label>
        <label className="field" style={{ marginTop: 0 }}>Dosage form
          <select className="sel" value={dosageForm} onChange={(e) => setDosageForm(e.target.value)}>
            <option value="">Select form</option>
            {DOSAGE_FORMS.map((f) => <option key={f} value={f}>{f}</option>)}
          </select>
        </label>
        <label className="field" style={{ marginTop: 0 }}>Dose per administration
          <div style={{ display: 'flex', gap: 6 }}>
            <input className="sel" value={doseAmount} onChange={(e) => setDoseAmount(e.target.value)} placeholder="1" style={{ flex: 1 }} />
            <input className="sel" value={doseUnit} onChange={(e) => setDoseUnit(e.target.value)} placeholder="tablet" style={{ flex: 2 }} />
          </div>
        </label>
        <label className="field" style={{ marginTop: 0 }}>Route
          <select className="sel" value={route} onChange={(e) => setRoute(e.target.value)}>
            <option value="">Select route</option>
            {ROUTES.map((r) => <option key={r} value={r}>{r}</option>)}
          </select>
        </label>
        <label className="field" style={{ marginTop: 0 }}>Frequency
          <select className="sel" value={frequency} onChange={(e) => setFrequency(e.target.value)}>
            <option value="">Select frequency</option>
            {FREQUENCIES.map((f) => <option key={f} value={f}>{f}</option>)}
          </select>
        </label>
        <label className="field" style={{ marginTop: 0 }}>Duration
          <input className="sel" value={duration} onChange={(e) => setDuration(e.target.value)} placeholder="e.g. 7 days" />
        </label>
        <label className="field" style={{ marginTop: 0 }}>Quantity
          <input className="sel" value={quantity} onChange={(e) => setQuantity(e.target.value)} placeholder="e.g. 21 tablets" />
        </label>
        <label className="field" style={{ marginTop: 0 }}>Refills
          <input className="sel" type="number" min="0" value={refills} onChange={(e) => setRefills(e.target.value)} placeholder="0" />
        </label>
      </div>
      <label className="field">Patient instructions (optional)
        <input className="sel" value={instructions} onChange={(e) => setInstructions(e.target.value)} placeholder="e.g. Take after meals" />
      </label>
      <span title={blockedByAllergy ? 'Acknowledge the allergy and give a reason to continue' : undefined}>
        <button className="btn sm primary" type="button" disabled={!canAdd} onClick={add}>+ Add to basket</button>
      </span>
    </div>
  );
}

function LabTab({ consultationId, onAdd, onDirtyChange }) {
  const [testName, setTestName] = useState('');
  const [indication, setIndication] = useState('');
  const [priority, setPriority] = useState('routine');
  const [specimen, setSpecimen] = useState('');
  const [prep, setPrep] = useState('');
  const [routing, setRouting] = useState('');

  useEffect(() => {
    onDirtyChange(Boolean(testName.trim() || indication.trim() || specimen.trim() || prep.trim() || routing.trim()));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [testName, indication, specimen, prep, routing]);

  function add() {
    onAdd({
      type: 'lab',
      label: testName,
      summary: [priority, specimen].filter(Boolean).join(' · ') || 'Routine',
      payload: {
        // collection_method stays null here deliberately — whether to visit
        // a lab or have a sample picked up at home is the member's choice,
        // made on their side (Lab Tests tab), not the clinician's.
        consultation_id: consultationId, test_name: testName, collection_method: null,
        clinical_indication: indication || null, priority, specimen_type: specimen || null,
        patient_prep: prep || null, result_routing_note: routing || null,
      },
    });
    setTestName(''); setIndication(''); setPriority('routine'); setSpecimen(''); setPrep(''); setRouting('');
  }

  return (
    <div className="stack" style={{ gap: 10 }}>
      <label className="field" style={{ marginTop: 0 }}>Investigation
        <input className="sel" required value={testName} onChange={(e) => setTestName(e.target.value)} placeholder="e.g. Full Blood Count" />
      </label>
      <label className="field">Clinical indication
        <input className="sel" value={indication} onChange={(e) => setIndication(e.target.value)} placeholder="Why is this being ordered?" />
      </label>
      <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 10 }}>
        <label className="field" style={{ marginTop: 0 }}>Priority
          <select className="sel" value={priority} onChange={(e) => setPriority(e.target.value)}>
            {PRIORITIES.map((p) => <option key={p} value={p}>{p}</option>)}
          </select>
        </label>
        <label className="field" style={{ marginTop: 0 }}>Specimen type
          <input className="sel" value={specimen} onChange={(e) => setSpecimen(e.target.value)} placeholder="e.g. Venous blood" />
        </label>
      </div>
      <label className="field">Patient preparation (optional)
        <input className="sel" value={prep} onChange={(e) => setPrep(e.target.value)} placeholder="e.g. Fast for 8 hours" />
      </label>
      <label className="field">Result routing note (optional)
        <input className="sel" value={routing} onChange={(e) => setRouting(e.target.value)} placeholder="e.g. Flag to me if abnormal" />
      </label>
      <button className="btn sm primary" type="button" disabled={!testName.trim()} onClick={add}>+ Add to basket</button>
    </div>
  );
}
