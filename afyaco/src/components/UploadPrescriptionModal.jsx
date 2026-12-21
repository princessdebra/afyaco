import { useState } from 'react';
import Icon from './Icon';
import { api } from '../api/client';
import { fileToBase64 } from '../api/identity';

const ACCEPTED = ['image/jpeg', 'image/png', 'image/webp', 'application/pdf'];

// For a prescription from a doctor the member saw OUTSIDE this platform.
// Members aren't medics — snapping a photo of the paper prescription is the
// main action here; typing the drug name/dosage is an optional extra for
// anyone who wants to, not a requirement to get through this form.
export default function UploadPrescriptionModal({ onClose, onDone }) {
  const [file, setFile] = useState(null);
  const [showDetails, setShowDetails] = useState(false);
  const [drugName, setDrugName] = useState('');
  const [dosage, setDosage] = useState('');
  const [prescribedBy, setPrescribedBy] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');

  function handleFile(e) {
    const f = e.target.files?.[0];
    if (!f) return;
    if (!ACCEPTED.includes(f.type)) {
      setError('Please choose a JPEG, PNG, WEBP image or a PDF.');
      return;
    }
    if (f.size > 8 * 1024 * 1024) {
      setError('File is too large — please keep it under 8MB.');
      return;
    }
    setError('');
    setFile(f);
  }

  async function handleSubmit(e) {
    e.preventDefault();
    setBusy(true);
    setError('');
    try {
      let fileId = null;
      if (file) {
        const content_base64 = await fileToBase64(file);
        const upload = await api.createUpload({ content_base64, content_type: file.type, filename: file.name });
        fileId = upload.id;
      }
      await api.createExternalPrescription({
        drug_name: drugName || null, dosage: dosage || null, prescribed_by: prescribedBy || null, file_id: fileId,
      });
      onDone();
    } catch (err) {
      setError(err.message || 'Could not save this prescription.');
    } finally {
      setBusy(false);
    }
  }

  const canSubmit = Boolean(file) || Boolean(drugName.trim());

  return (
    <div role="dialog" aria-modal="true" aria-label="Upload a prescription" style={{ position: 'fixed', inset: 0, background: 'rgba(15, 30, 28, .45)', display: 'grid', placeItems: 'center', zIndex: 1000, padding: 16 }} onClick={() => !busy && onClose()}>
      <form className="card" style={{ maxWidth: 420, width: '100%', padding: 24 }} onClick={(e) => e.stopPropagation()} onSubmit={handleSubmit}>
        <h3 style={{ margin: '0 0 4px' }}>Upload a prescription</h3>
        <p className="slate" style={{ fontSize: 12, margin: '0 0 16px' }}>From a doctor you saw outside Afyaco — just snap a photo of it, we'll keep it with your other prescriptions so you can pick a pharmacy and track the order.</p>

        <label
          htmlFor="rx-file-input"
          style={{
            display: 'flex', flexDirection: 'column', alignItems: 'center', gap: 8, textAlign: 'center',
            border: '2px dashed var(--teal-primary)', borderRadius: 14, padding: '28px 16px', cursor: 'pointer',
            background: file ? 'var(--teal-pale)' : 'transparent',
          }}
        >
          <span className="tile-icon violet"><Icon name={file ? 'check' : 'file'} /></span>
          {file ? (
            <>
              <b style={{ fontSize: 13 }}>{file.name}</b>
              <small className="slate">{Math.round(file.size / 1024)}KB — tap to choose a different file</small>
            </>
          ) : (
            <>
              <b style={{ fontSize: 13 }}>Take a photo or choose a file</b>
              <small className="slate">JPEG, PNG, WEBP or PDF, up to 8MB</small>
            </>
          )}
          <input id="rx-file-input" type="file" accept={ACCEPTED.join(',')} capture="environment" onChange={handleFile} style={{ display: 'none' }} />
        </label>

        {error && <p className="slate" style={{ color: 'var(--warn-orange, #c0392b)', fontSize: 12, marginTop: 10 }}>{error}</p>}

        {!showDetails ? (
          <button type="button" className="btn sm" style={{ marginTop: 14 }} onClick={() => setShowDetails(true)}>
            <Icon name="plus" /> Add medication details (optional)
          </button>
        ) : (
          <div style={{ marginTop: 14 }}>
            <label className="field" style={{ marginTop: 0 }}>Medication (optional)
              <input className="sel" value={drugName} onChange={(e) => setDrugName(e.target.value)} placeholder="e.g. Amoxicillin 500mg" />
            </label>
            <label className="field">Dosage instructions (optional)
              <input className="sel" value={dosage} onChange={(e) => setDosage(e.target.value)} placeholder="e.g. 1 capsule 3x daily for 7 days" />
            </label>
            <label className="field">Prescribed by (optional)
              <input className="sel" value={prescribedBy} onChange={(e) => setPrescribedBy(e.target.value)} placeholder="e.g. Dr. Jane Doe, City Clinic" />
            </label>
          </div>
        )}

        <div style={{ display: 'flex', gap: 8, marginTop: 16 }}>
          <button className="btn primary" type="submit" disabled={busy || !canSubmit}>{busy ? 'Saving…' : 'Save prescription'}</button>
          <button className="btn" type="button" disabled={busy} onClick={onClose}>Cancel</button>
        </div>
        {!canSubmit && <small className="muted" style={{ display: 'block', marginTop: 8 }}>Add a photo/PDF, or type the medication name, to continue.</small>}
      </form>
    </div>
  );
}
