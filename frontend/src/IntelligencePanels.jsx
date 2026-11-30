import React, { useEffect, useState } from 'react';

const OUTREACH_PRESET = {
  channel: 'email',
  sender_email: 'talent.onboarding.hr@gmail.com',
  sender_name: 'Marcus Vance',
  claimed_company: 'Stripe',
  subject: 'Urgent Remote Data Analyst Offer - Respond within 2 hours',
  message:
    'Congratulations! Following a review of your profile, you are hired immediately with no interview required ($65/hr). Please message our hiring director on Telegram at https://t.me/stripe_hr_onboarding to receive a mobile check deposit so you can purchase your MacBook Pro from our approved vendor. Keep this confidential.',
};

export function OsintAndThreatPanel({ result, form, apiBaseUrl }) {
  const [liveOsint, setLiveOsint] = useState(null);
  const [osintLoading, setOsintLoading] = useState(false);
  const [osintError, setOsintError] = useState('');
  const [reporting, setReporting] = useState(false);
  const [reportMsg, setReportMsg] = useState('');

  useEffect(() => {
    setLiveOsint(null);
    setOsintError('');
    setReportMsg('');
  }, [result]);

  const osint = liveOsint || result?.osint;
  const threatMatch = result?.threat_match;

  const handleRunLiveOsint = async () => {
    setOsintLoading(true);
    setOsintError('');
    try {
      const res = await fetch(`${apiBaseUrl}/api/osint/check`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          website: form?.website || '',
          application_url: form?.application_url || '',
          email: form?.email || '',
          company: form?.company || '',
          text: form?.description || '',
          live: true,
        }),
      });
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      const data = await res.json();
      setLiveOsint(data);
    } catch (err) {
      setOsintError(err.message || 'Live OSINT check failed.');
    } finally {
      setOsintLoading(false);
    }
  };

  const handleReportScam = async () => {
    setReporting(true);
    setReportMsg('');
    try {
      const res = await fetch(`${apiBaseUrl}/api/threats/report`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          source_type: 'job_posting',
          title: form?.title || 'Reported Job Posting',
          company: form?.company || '',
          scam_category: result?.risk_level === 'HIGH' ? 'high_risk_posting' : 'suspicious_posting',
          risk_level: result?.risk_level || 'REVIEW',
          fraud_probability: Number(result?.fraud_probability || 0),
          website: form?.website || '',
          application_url: form?.application_url || '',
          email: form?.email || '',
          text: form?.description || '',
          notes: 'Reported from JobShield Analyzer',
        }),
      });
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      const data = await res.json();
      setReportMsg(`Saved to Threat Ledger (Report #${data.id}).`);
    } catch (err) {
      setReportMsg(`Report failed: ${err.message}`);
    } finally {
      setReporting(false);
    }
  };

  return (
    <div className="intel-stack">
      {threatMatch?.matched && (
        <div className="intel-alert-banner" role="alert">
          <strong>Matched Known Scam Campaign</strong>
          <p>
            Found {threatMatch.total_reports} prior report(s) in the Threat Ledger matching:{' '}
            {(threatMatch.matches || [])
              .map((m) => `${m.type}: ${m.value} (${m.report_count}x)`)
              .join(' · ')}
          </p>
        </div>
      )}

      {osint && (
        <div className="intel-card">
          <div className="intel-card-head">
            <div>
              <span className="overline">DOMAIN &amp; URL INTELLIGENCE</span>
              <h4>
                OSINT Risk: <span className={`intel-pill ${osint.osint_risk?.toLowerCase()}`}>{osint.osint_risk}</span>
                {osint.live_checked && <span className="intel-live-tag">LIVE RDAP/DNS</span>}
              </h4>
            </div>
            <button
              type="button"
              className="secondary-btn"
              onClick={handleRunLiveOsint}
              disabled={osintLoading}
            >
              {osintLoading ? 'Checking RDAP & DNS…' : 'Run Live RDAP / DNS Check'}
            </button>
          </div>

          {osintError && <p className="intel-error">{osintError}</p>}

          {osint.flags?.length > 0 ? (
            <ul className="intel-flag-list">
              {osint.flags.map((f, idx) => (
                <li key={idx} className={`intel-flag ${f.severity}`}>
                  <strong>{f.severity.toUpperCase()}:</strong> {f.message}
                </li>
              ))}
            </ul>
          ) : (
            <p className="intel-muted">No domain lookalike, shortener, or off-platform lure flags detected.</p>
          )}

          {osint.domains?.length > 0 && (
            <div className="intel-domain-grid">
              {osint.domains.map((d) => (
                <div key={d.domain} className="intel-domain-chip">
                  <strong>{d.domain}</strong>
                  {d.rdap?.available && (
                    <span>Age: {d.rdap.age_days}d (reg {d.rdap.registered_at})</span>
                  )}
                  {d.mx?.checked && (
                    <span>MX: {d.mx.has_mx ? `${d.mx.mx_count} record(s)` : 'None'}</span>
                  )}
                </div>
              ))}
            </div>
          )}

          {osint.urls?.some((u) => u.unshortened) && (
            <div className="intel-unshortened">
              {osint.urls
                .filter((u) => u.unshortened)
                .map((u, idx) => (
                  <div key={idx}>
                    Redirect: <code>{u.url}</code> → <code>{u.final_url}</code>
                  </div>
                ))}
            </div>
          )}
        </div>
      )}

      <div className="intel-report-bar">
        <button
          type="button"
          className="danger-outline-btn"
          onClick={handleReportScam}
          disabled={reporting}
        >
          {reporting ? 'Saving report…' : 'Report Scam to Threat Ledger'}
        </button>
        {reportMsg && <span className="intel-report-msg">{reportMsg}</span>}
      </div>
    </div>
  );
}

export function OutreachAnalyzer({ apiBaseUrl }) {
  const [form, setForm] = useState({
    channel: 'email',
    sender_email: '',
    sender_name: '',
    claimed_company: '',
    subject: '',
    message: '',
    enable_live_osint: false,
  });
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');
  const [result, setResult] = useState(null);
  const [reportStatus, setReportStatus] = useState('');

  const handleAnalyze = async (e) => {
    e.preventDefault();
    setLoading(true);
    setError('');
    setReportStatus('');
    try {
      const res = await fetch(`${apiBaseUrl}/api/analyze-outreach`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(form),
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || `HTTP ${res.status}`);
      setResult(data);
    } catch (err) {
      setError(err.message || 'Failed to analyze outreach message.');
    } finally {
      setLoading(false);
    }
  };

  const handleReport = async () => {
    if (!result) return;
    try {
      const res = await fetch(`${apiBaseUrl}/api/threats/report`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          source_type: 'outreach',
          title: form.subject || `${form.channel} outreach`,
          company: form.claimed_company,
          scam_category: result.tactics?.[0]?.category || 'outreach_scam',
          risk_level: result.risk_level,
          fraud_probability: result.scam_probability,
          email: form.sender_email,
          text: `${form.subject}\n${form.message}`,
          notes: `Channel: ${form.channel}`,
        }),
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || `HTTP ${res.status}`);
      setReportStatus(`Saved to Threat Ledger (Report #${data.id}).`);
    } catch (err) {
      setReportStatus(`Error: ${err.message}`);
    }
  };

  return (
    <div className="analyzer-grid">
      <section className="surface editor-card">
        <div className="section-head">
          <div>
            <span className="overline">OUTREACH / DM / OFFER SCREENER</span>
            <h2>Recruiter message</h2>
            <p>Paste a suspicious recruiter email, LinkedIn DM, WhatsApp/Telegram invite, or offer letter.</p>
          </div>
          <button
            type="button"
            className="secondary-btn"
            onClick={() => setForm((prev) => ({ ...prev, ...OUTREACH_PRESET }))}
          >
            Load scam sample
          </button>
        </div>

        <form className="outreach-form" onSubmit={handleAnalyze}>
          <div className="form-row-2">
            <label>
              Channel
              <select
                value={form.channel}
                onChange={(e) => setForm({ ...form, channel: e.target.value })}
              >
                <option value="email">Email</option>
                <option value="linkedin_dm">LinkedIn DM</option>
                <option value="whatsapp">WhatsApp</option>
                <option value="telegram">Telegram</option>
                <option value="offer_letter">Offer Letter</option>
              </select>
            </label>
            <label>
              Claimed company
              <input
                value={form.claimed_company}
                onChange={(e) => setForm({ ...form, claimed_company: e.target.value })}
                placeholder="e.g., Stripe"
              />
            </label>
          </div>

          <div className="form-row-2">
            <label>
              Sender email / handle
              <input
                value={form.sender_email}
                onChange={(e) => setForm({ ...form, sender_email: e.target.value })}
                placeholder="recruiter@gmail.com"
              />
            </label>
            <label>
              Subject / Header
              <input
                value={form.subject}
                onChange={(e) => setForm({ ...form, subject: e.target.value })}
                placeholder="Urgent Remote Offer..."
              />
            </label>
          </div>

          <label>
            Message body
            <textarea
              rows={7}
              value={form.message}
              onChange={(e) => setForm({ ...form, message: e.target.value })}
              placeholder="Paste the email, DM, or interview invitation here..."
            />
          </label>

          <label className="checkbox-inline">
            <input
              type="checkbox"
              checked={form.enable_live_osint}
              onChange={(e) => setForm({ ...form, enable_live_osint: e.target.checked })}
            />
            <span>Run live RDAP domain age &amp; URL unshortener checks</span>
          </label>

          {error && <div className="intel-error">{error}</div>}

          <button type="submit" className="primary-btn" disabled={loading}>
            {loading ? 'Analyzing outreach…' : 'Analyze Recruiter Outreach'}
          </button>
        </form>
      </section>

      <section className="surface result-card">
        {!result ? (
          <div className="empty-state">
            <span className="overline">OUTREACH ASSESSMENT</span>
            <h3>Ready to screen messages</h3>
            <p>
              Detects advance-fee &amp; equipment-check scams, Telegram/WhatsApp interview lures, PII harvesting,
              sender-domain mismatches, and known Threat Ledger campaigns.
            </p>
          </div>
        ) : (
          <div className="result-content">
            <div className="risk-header">
              <div>
                <span className="overline">OUTREACH RISK</span>
                <h3>
                  {result.risk_level} <span>({Math.round(result.scam_probability * 100)}%)</span>
                </h3>
              </div>
              <button type="button" className="danger-outline-btn" onClick={handleReport}>
                Report Scam
              </button>
            </div>
            {reportStatus && <p className="intel-report-msg">{reportStatus}</p>}

            {result.threat_match?.matched && (
              <div className="intel-alert-banner" role="alert">
                <strong>Matched Known Scam Campaign</strong>
                <p>{result.threat_match.total_reports} prior report(s) matched in Threat Ledger.</p>
              </div>
            )}

            <div className="intel-card">
              <span className="overline">DETECTED SCAM TACTICS</span>
              {result.tactics?.length ? (
                <ul className="intel-flag-list">
                  {result.tactics.map((t) => (
                    <li key={t.category} className={`intel-flag ${t.severity}`}>
                      <strong>{t.label}</strong> — matched: <code>{t.matches.join(', ')}</code>
                    </li>
                  ))}
                </ul>
              ) : (
                <p className="intel-muted">No classic outreach scam tactics matched.</p>
              )}
            </div>

            <div className="intel-card">
              <span className="overline">RECOMMENDED ACTIONS</span>
              <ul className="intel-flag-list">
                {(result.recommended_actions || []).map((act, i) => (
                  <li key={i} className="intel-flag medium">{act}</li>
                ))}
              </ul>
            </div>

            {result.ai_generation_probability != null && (
              <div className="result-note">
                Independent AI-writing likelihood: {Math.round(result.ai_generation_probability * 100)}% (not treated as scam evidence).
              </div>
            )}
          </div>
        )}
      </section>
    </div>
  );
}

export function ThreatLedgerView({ apiBaseUrl }) {
  const [query, setQuery] = useState('');
  const [data, setData] = useState({ total_reports: 0, reports: [], top_indicators: [] });
  const [loading, setLoading] = useState(false);

  const loadThreats = async (q = '') => {
    setLoading(true);
    try {
      const res = await fetch(`${apiBaseUrl}/api/threats?limit=30&q=${encodeURIComponent(q)}`);
      if (res.ok) {
        setData(await res.json());
      }
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    loadThreats('');
  }, [apiBaseUrl]);

  return (
    <div className="threat-ledger-page">
      <section className="surface">
        <div className="section-head">
          <div>
            <span className="overline">COMMUNITY &amp; SESSION PERSISTENCE</span>
            <h2>Threat Ledger ({data.total_reports} report{data.total_reports === 1 ? '' : 's'})</h2>
            <p>
              Confirmed scam domains, recruiter emails, and message templates indexed in SQLite and cross-checked on every scan.
            </p>
          </div>
          <div className="ledger-search-bar">
            <input
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              placeholder="Filter by domain, company, email…"
            />
            <button type="button" className="secondary-btn" onClick={() => loadThreats(query)}>
              {loading ? 'Loading…' : 'Search'}
            </button>
          </div>
        </div>

        {data.top_indicators?.length > 0 && (
          <div className="intel-card" style={{ marginBottom: '20px' }}>
            <span className="overline">TOP RECURRING INDICATORS</span>
            <div className="intel-domain-grid">
              {data.top_indicators.map((ind, idx) => (
                <div key={idx} className="intel-domain-chip">
                  <strong>[{ind.type}] {ind.value}</strong>
                  <span>{ind.report_count} report(s) · {ind.category}</span>
                </div>
              ))}
            </div>
          </div>
        )}

        {data.reports?.length === 0 ? (
          <p className="intel-muted">
            No threat reports recorded yet. Analyze a suspicious job posting or outreach message and click &ldquo;Report Scam to Threat Ledger&rdquo;.
          </p>
        ) : (
          <div className="batch-table-container">
            <table className="batch-table">
              <thead>
                <tr>
                  <th>ID</th>
                  <th>Source</th>
                  <th>Title / Subject</th>
                  <th>Company</th>
                  <th>Category</th>
                  <th>Domains / Emails</th>
                </tr>
              </thead>
              <tbody>
                {data.reports.map((r) => (
                  <tr key={r.id}>
                    <td>#{r.id}</td>
                    <td>{r.source_type}</td>
                    <td>{r.title}</td>
                    <td>{r.company || '—'}</td>
                    <td>{r.scam_category}</td>
                    <td>{[...(r.domains || []), ...(r.emails || [])].join(', ') || 'Template hash'}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>
    </div>
  );
}
