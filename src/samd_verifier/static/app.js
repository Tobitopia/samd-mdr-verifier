let appData = null;
let activeFilter = 'all';
let selectedReqId = null;
let selectedQuoteIdx = 0;
let pendingFiles = [];

function esc(str) {
  return String(str ?? '')
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#39;');
}

function statusLabel(status) {
  return { covered: 'Covered', partial_gap: 'Partial Gap', missing: 'Missing' }[status] || status;
}

function statusPill(status) {
  return `<span class="pill pill-${esc(status)}"><span class="pill-dot"></span>${esc(statusLabel(status))}</span>`;
}

function showError(msg) {
  const el = document.getElementById('errorBanner');
  if (!msg) { el.classList.add('hidden'); el.textContent = ''; return; }
  el.textContent = msg;
  el.classList.remove('hidden');
}

async function fetchState() {
  const res = await fetch('/api/state');
  if (!res.ok) throw new Error('Failed to load verifier state.');
  appData = await res.json();
  renderAll();
}

function renderAll() {
  if (!appData || !appData.report) return;
  const r = appData.report;
  const totalPages = (r.documents || []).reduce((acc, d) => acc + (d.page_count || 0), 0);

  document.getElementById('dossierTitle').textContent = r.dossier_name;
  const dbStats = appData.db_stats || {};
  const aiSignals = appData.ai_indicators || [];
  const detHigh = (r.deterministic_findings || []).filter(f => f.severity === 'high').length;
  const cleanSource = (r.dossier_source || 'Local Dossier').replace(/^data\/sample_dossier\/tidepool_loop$/, 'Public FDA 510(k) K203689 submission (CC BY-SA 4.0)');
  const scopeBadge = aiSignals.length
    ? `<span class="pill pill-partial_gap" title="${esc(aiSignals.join('; '))}">EU AI Act Active · 15 Reqs (ML detected)</span>`
    : `<span class="pill pill-info">EU MDR Core · 12 Reqs</span>`;
  const detBadge = detHigh
    ? `<button class="pill pill-high" style="cursor:pointer; border:none;" onclick="switchTab('deterministic')" title="View deterministic blockers gating Layer 2">${detHigh} Deterministic Blocker${detHigh === 1 ? '' : 's'}</button>`
    : '';
  document.getElementById('dossierMeta').innerHTML = `
    <span>${esc(cleanSource)}</span>
    <span>&middot;</span>
    <span>${(r.documents || []).length} files (${totalPages} pages)</span>
    ${scopeBadge}
    ${detBadge}
  `;
  const emptyNotice = document.getElementById('matrixEmptyNotice');
  if (emptyNotice) {
    const scopeText = aiSignals.length
      ? `<strong>15 requirements</strong> (12 EU MDR + 3 conditional EU AI Act High-Risk MDAI checks triggered by ${esc(aiSignals[0])})`
      : `<strong>12 EU MDR SaMD requirements</strong>`;
    emptyNotice.innerHTML = `No AI requirement assessments have been run for this dossier yet. Click <strong>Run Live AI Audit</strong> above to evaluate ${scopeText} with bounded page lookup, Layer-1 status capping, and cross-document checks — or inspect the instant <strong>Deterministic Checks</strong> tab ($0.00).`;
  }
  const lawSummaryEl = document.getElementById('lawDbSummary');
  if (lawSummaryEl) {
    lawSummaryEl.innerHTML = `
      <span>Embedded SQLite Library:</span>
      <code>${dbStats.statute || 0} EU MDR Articles</code>
      <code>${dbStats.gspr || 0} Annex I GSPRs</code>
      <code>${dbStats.ai_act || 0} EU AI Act Articles &amp; Annexes</code>
      <code>${dbStats.guidance || 0} MDCG Nodes</code>
      <code>${dbStats.implementing_reg || 0} Implementing Regs</code>
      <code>${dbStats.standard_checklist || 0} ISO/IEC Checklists</code>
    `;
  }

  const reqCount = (r.requirements || []).length;
  if (reqCount === 0) {
    const det = r.deterministic_findings || [];
    const highCount = det.filter(f => f.severity === 'high').length;
    const medCount = det.filter(f => f.severity === 'medium').length;
    const fmeaCount = (appData.fmea_rows || []).length;
    const fileCount = (r.documents || []).length;
    document.getElementById('kpiStrip').innerHTML = `
      <div class="kpi-item">
        <div class="kpi-label">High Alerts</div>
        <div class="kpi-value" style="${highCount ? 'color:var(--red-ink);' : ''}">${highCount}</div>
      </div>
      <div class="kpi-item">
        <div class="kpi-label">Medium Alerts</div>
        <div class="kpi-value">${medCount}</div>
      </div>
      <div class="kpi-item">
        <div class="kpi-label">FMEA Rows</div>
        <div class="kpi-value">${fmeaCount}</div>
      </div>
      <div class="kpi-item">
        <div class="kpi-label">Files Parsed</div>
        <div class="kpi-value">${fileCount}</div>
      </div>
      <div class="kpi-item">
        <div class="kpi-label">API Cost</div>
        <div class="kpi-value">$0.00 <span class="kpi-sub">Zero-LLM</span></div>
      </div>
    `;
  } else {
    const qRate = r.total_quotes ? Math.round((100 * r.verified_quotes) / r.total_quotes) + '%' : '—';
    const cRate = r.total_citations ? Math.round((100 * r.verified_citations) / r.total_citations) + '%' : '—';
    const cost = !r.usage
      ? '$0.00'
      : (r.usage.estimated_cost_usd == null ? 'N/A' : '$' + Number(r.usage.estimated_cost_usd).toFixed(4));

    document.getElementById('kpiStrip').innerHTML = `
      <div class="kpi-item">
        <div class="kpi-label">Covered</div>
        <div class="kpi-value">${r.covered_count} <span class="kpi-sub">/ ${reqCount}</span></div>
      </div>
      <div class="kpi-item">
        <div class="kpi-label">Partial Gap</div>
        <div class="kpi-value">${r.partial_gap_count}</div>
      </div>
      <div class="kpi-item">
        <div class="kpi-label">Missing</div>
        <div class="kpi-value">${r.missing_count}</div>
      </div>
      <div class="kpi-item">
        <div class="kpi-label">Quotes Verified</div>
        <div class="kpi-value">${qRate} <span class="kpi-sub">${r.total_quotes ? `(${r.verified_quotes}/${r.total_quotes})` : ''}</span></div>
      </div>
      <div class="kpi-item">
        <div class="kpi-label">Citations / Cost</div>
        <div class="kpi-value">${cRate} <span class="kpi-sub">${cost}</span></div>
      </div>
    `;
  }

  // Sync dropdown if preset
  const sel = document.getElementById('dossierSelect');
  if (appData.dossier_key === 'tidepool_loop' || appData.dossier_key === 'mini_fmea_soup') {
    sel.value = appData.dossier_key;
  }

  renderMatrix();
  renderDeterministic();
}

function setFilter(f) {
  activeFilter = f;
  document.querySelectorAll('#statusFilters .filter-btn').forEach(btn => {
    btn.classList.toggle('active', btn.dataset.filter === f);
  });
  renderMatrix();
}

function renderMatrix() {
  const reqs = appData?.report?.requirements || [];
  const empty = document.getElementById('matrixEmptyNotice');
  const content = document.getElementById('matrixContent');

  if (!reqs.length) {
    empty.classList.remove('hidden');
    content.classList.add('hidden');
    return;
  }
  empty.classList.add('hidden');
  content.classList.remove('hidden');

  // Update filter counts
  const counts = {
    all: reqs.length,
    missing: reqs.filter(r => r.status === 'missing').length,
    partial_gap: reqs.filter(r => r.status === 'partial_gap').length,
    covered: reqs.filter(r => r.status === 'covered').length,
  };
  document.querySelectorAll('#statusFilters .filter-btn').forEach(btn => {
    const key = btn.dataset.filter;
    const base = { all: 'All', missing: 'Missing', partial_gap: 'Partial Gap', covered: 'Covered' }[key];
    btn.textContent = `${base} (${counts[key]})`;
  });

  const filtered = activeFilter === 'all' ? reqs : reqs.filter(r => r.status === activeFilter);
  if (!filtered.length) {
    document.getElementById('matrixTableBody').innerHTML =
      `<tr><td colspan="6" style="text-align:center; padding:24px; color:var(--ink-muted);">No requirements match this filter.</td></tr>`;
    document.getElementById('splitInspector').classList.add('hidden');
    return;
  }
  document.getElementById('splitInspector').classList.remove('hidden');

  if (!selectedReqId || !filtered.some(r => r.requirement_id === selectedReqId)) {
    selectedReqId = filtered[0].requirement_id;
    selectedQuoteIdx = 0;
  }

  document.getElementById('matrixTableBody').innerHTML = filtered.map(r => {
    const verifiedQ = (r.evidence || []).filter(q => q.verified_in_source).length;
    const totalQ = (r.evidence || []).length;
    const isSel = r.requirement_id === selectedReqId;
    return `
      <tr class="clickable ${isSel ? 'selected' : ''}" data-req-id="${esc(r.requirement_id)}" onclick="selectRequirement(this.dataset.reqId, true)">
        <td class="mono">${esc(r.requirement_id)}</td>
        <td>${statusPill(r.status)}</td>
        <td style="color:var(--ink); font-weight:500;">${esc(r.title)}</td>
        <td style="font-size:12.5px; color:var(--ink-muted);">${esc((r.mdr_references || []).join(', '))}</td>
        <td class="mono">${totalQ ? `${verifiedQ} / ${totalQ}` : '—'}</td>
        <td style="text-align:right; white-space:nowrap; font-size:12px; color:${isSel ? 'var(--accent)' : 'var(--ink-muted)'}; font-weight:${isSel ? '600' : '500'};">${isSel ? 'Viewing' : 'Inspect &rarr;'}</td>
      </tr>
    `;
  }).join('');

  const activeReq = filtered.find(r => r.requirement_id === selectedReqId) || filtered[0];
  renderInspector(activeReq);
}

function selectRequirement(reqId, scrollToDetail = false) {
  selectedReqId = reqId;
  selectedQuoteIdx = 0;
  renderMatrix();
  if (scrollToDetail) {
    const el = document.getElementById('splitInspector');
    if (el) el.scrollIntoView({ behavior: 'smooth', block: 'start' });
  }
}

function selectQuote(idx) {
  selectedQuoteIdx = idx;
  const reqs = appData?.report?.requirements || [];
  const activeReq = reqs.find(r => r.requirement_id === selectedReqId);
  if (activeReq) renderInspector(activeReq);
}

function cleanDisplayText(text) {
  return String(text || '').replace(/([a-z,;])\n{2,}([a-z])/g, '$1 $2');
}

function highlightQuote(pageText, quote) {
  const safe = esc(cleanDisplayText(pageText));
  if (!quote || quote.trim().length < 10) return safe;
  const words = quote.trim().split(/\s+/).filter(Boolean).map(w => esc(w).replace(/[.*+?^${}()|[\]\\]/g, '\\$&'));
  if (!words.length) return safe;
  try {
    const rx = new RegExp(words.join('\\s+'), 'i');
    if (rx.test(safe)) {
      return safe.replace(rx, m => `<mark class="quote-hit">${m}</mark>`);
    }
    if (words.length >= 6) {
      const anchor = new RegExp(words.slice(0, 6).join('\\s+'), 'i');
      return safe.replace(anchor, m => `<mark class="quote-hit">${m}</mark>`);
    }
  } catch (_) {}
  return safe;
}

function renderInspector(req) {
  document.getElementById('detailStatusPill').innerHTML = statusPill(req.status);
  document.getElementById('detailTitle').textContent = `${req.requirement_id}: ${req.title}`;
  document.getElementById('detailCategory').textContent = `${req.category} · Basis: ${(req.mdr_references || []).join(', ')}`;
  document.getElementById('detailSummary').textContent = req.summary;

  const gaps = req.eu_mdr_gaps || [];
  document.getElementById('gapsBlock').classList.toggle('hidden', gaps.length === 0);
  document.getElementById('detailGaps').innerHTML = gaps.map(g => `<li>${esc(g)}</li>`).join('');

  const actions = req.recommended_actions || [];
  document.getElementById('actionsBlock').classList.toggle('hidden', actions.length === 0);
  document.getElementById('detailActions').innerHTML = actions.map(a => `<li>${esc(a)}</li>`).join('');

  document.getElementById('detailCitations').innerHTML = (req.citations || []).map(c => `
    <button class="cit-chip ${c.verified_in_db ? '' : 'unverified'}" title="${esc(c.title || 'Click to inspect in Statutory Explorer')}" data-ref="${esc(c.reference_id)}" onclick="jumpToCitation(this.dataset.ref)">
      <span>${c.verified_in_db ? 'Verified' : 'Unverified'}</span>
      <span>&middot;</span>
      <strong>${esc(c.reference_id)}</strong>
    </button>
  `).join('');

  document.getElementById('detailRetrievedPages').textContent = (req.retrieved_pages || []).join('  |  ') || 'None';

  // Right Pane: Source Proof
  const evidence = req.evidence || [];
  const tabsEl = document.getElementById('quoteTabs');
  const badgeEl = document.getElementById('quoteVerifyBadge');
  const metaEl = document.getElementById('quoteSourceMeta');
  const calloutEl = document.getElementById('quoteCallout');
  const viewerEl = document.getElementById('sourcePageViewer');

  if (!evidence.length) {
    tabsEl.innerHTML = '';
    badgeEl.innerHTML = `<span class="pill pill-info">No Source Quote Cited</span>`;
    metaEl.textContent = '';
    calloutEl.classList.add('hidden');
    viewerEl.textContent = 'No supporting evidence excerpt was found in the uploaded dossier for this requirement.';
    return;
  }

  if (selectedQuoteIdx >= evidence.length) selectedQuoteIdx = 0;
  tabsEl.innerHTML = evidence.map((ev, i) => `
    <button class="quote-tab ${i === selectedQuoteIdx ? 'active' : ''}" onclick="selectQuote(${i})">
      Quote ${i + 1} &middot; p.${ev.page_number}
    </button>
  `).join('');

  const ev = evidence[selectedQuoteIdx];
  badgeEl.innerHTML = ev.verified_in_source
    ? `<span class="pill pill-verified">Verified in Source (${Math.round((ev.match_ratio || 1) * 100)}%)</span>`
    : `<span class="pill pill-unverified">Unverified Quote</span>`;
  metaEl.textContent = `${ev.source_file} — Page ${ev.page_number}`;
  calloutEl.classList.remove('hidden');
  calloutEl.textContent = `"${ev.verbatim_quote}"`;

  // Lookup page text from loaded documents
  let pageText = '';
  for (const d of (appData.report.documents || [])) {
    if (d.filename === ev.source_file) {
      const p = (d.pages || []).find(pg => pg.page_number === ev.page_number);
      if (p) { pageText = p.text; break; }
    }
  }
  if (!pageText) {
    viewerEl.textContent = 'Full page text not available in current session.';
    return;
  }
  viewerEl.innerHTML = highlightQuote(pageText, ev.verbatim_quote);
  requestAnimationFrame(() => {
    const mark = viewerEl.querySelector('mark.quote-hit');
    if (mark) {
      viewerEl.scrollTop = Math.max(0, mark.offsetTop - viewerEl.offsetTop - 130);
    } else {
      viewerEl.scrollTop = 0;
    }
  });
}

function renderDeterministic() {
  const xFindings = appData?.report?.cross_document_findings || [];
  const xCard = document.getElementById('crossDocCard');
  if (xCard) {
    xCard.classList.toggle('hidden', xFindings.length === 0);
    document.getElementById('crossDocCountBadge').textContent = `${xFindings.length} Finding${xFindings.length === 1 ? '' : 's'}`;
    document.getElementById('crossDocTableBody').innerHTML = xFindings.map(xf => {
      const srcs = (xf.conflicting_sources || []).length
        ? `<div style="margin-top:4px; font-size:12px; color:var(--ink-muted);"><strong>Sources:</strong> ${esc(xf.conflicting_sources.join(', '))}</div>`
        : '';
      const act = xf.recommended_action
        ? `<div style="margin-top:4px; font-size:12px; color:var(--ink-secondary);"><strong>Action:</strong> ${esc(xf.recommended_action)}</div>`
        : '';
      return `
        <tr>
          <td class="mono">${esc(xf.finding_id)}</td>
          <td><span class="pill pill-${esc(xf.severity)}">${esc(xf.severity.toUpperCase())}</span></td>
          <td style="font-weight:500; color:var(--ink);">${esc(xf.title)}</td>
          <td>${esc(xf.detail)}${srcs}${act}</td>
        </tr>
      `;
    }).join('');
  }

  const findings = appData?.report?.deterministic_findings || [];
  document.getElementById('detCountBadge').textContent = `${findings.length} Finding${findings.length === 1 ? '' : 's'}`;
  document.getElementById('detTableBody').innerHTML = findings.map(f => `
    <tr>
      <td class="mono">${esc(f.check_id)}</td>
      <td><span class="pill pill-${esc(f.severity)}">${esc(f.severity.toUpperCase())}</span></td>
      <td style="font-weight:500; color:var(--ink);">${esc(f.title)}</td>
      <td>${esc(f.detail)}</td>
    </tr>
  `).join('');

  // FMEA table if present
  const fmea = appData?.fmea_rows || [];
  const fmeaCard = document.getElementById('fmeaCard');
  fmeaCard.classList.toggle('hidden', fmea.length === 0);
  if (fmea.length) {
    document.getElementById('fmeaTableBody').innerHTML = fmea.map(row => {
      const resCls = row.residual_acceptability === 'Unacceptable'
        ? 'pill-missing' : row.residual_acceptability === 'Acceptable' ? 'pill-covered' : 'pill-info';
      return `
        <tr style="${row.residual_acceptability === 'Unacceptable' ? 'background:#fef2f2;' : ''}">
          <td class="mono">${esc(row.hazard_id)}</td>
          <td style="font-weight:500; color:var(--ink);">${esc(row.hazard)}</td>
          <td>${esc(row.harm)}</td>
          <td>${row.mitigation ? esc(row.mitigation) : '<span class="pill pill-missing">Missing Mitigation</span>'}</td>
          <td>${row.verification_ref ? `<span class="mono">${esc(row.verification_ref)}</span>` : '<span class="pill pill-medium">Blank</span>'}</td>
          <td><span class="pill ${resCls}">${esc(row.residual_acceptability)}</span></td>
        </tr>
      `;
    }).join('');
  }

  // Files table
  const docs = appData?.report?.documents || [];
  document.getElementById('filesTableBody').innerHTML = docs.map(d => `
    <tr>
      <td class="mono">${esc(d.filename)}</td>
      <td><span class="type-tag">${esc(d.file_type)}</span></td>
      <td class="mono">${d.page_count}</td>
      <td class="mono">${Number(d.total_chars || 0).toLocaleString()}</td>
      <td>${(d.scanned_pages || []).length ? `<span class="pill pill-medium">${d.scanned_pages.length} low-text pages</span>` : '<span style="color:var(--ink-muted);">None</span>'}</td>
    </tr>
  `).join('');
}

function switchTab(tab) {
  ['matrix', 'deterministic', 'law'].forEach(t => {
    document.getElementById(`view-${t}`).classList.toggle('hidden', t !== tab);
    document.getElementById(`tab-btn-${t}`).classList.toggle('active', t === tab);
  });
  const ctx = document.getElementById('contextBar');
  if (ctx) ctx.classList.toggle('hidden', tab === 'law');
  const pipe = document.getElementById('pipelineStrip');
  if (pipe) pipe.classList.toggle('hidden', tab === 'law');
  if (tab === 'law' && !document.getElementById('lawResultList').children.length) {
    searchLaw();
  }
}

async function jumpToCitation(refStr) {
  switchTab('law');
  document.getElementById('lawQueryInput').value = refStr;
  document.getElementById('lawTypeFilter').value = 'all';
  await searchLaw();
}

async function searchLaw() {
  const q = document.getElementById('lawQueryInput').value.trim() || 'Rule 11';
  const dt = document.getElementById('lawTypeFilter').value;
  const res = await fetch(`/api/law/search?q=${encodeURIComponent(q)}&doc_type=${encodeURIComponent(dt)}`);
  const data = await res.json();
  const results = data.results || [];
  document.getElementById('lawResultCount').textContent = `${results.length} matches`;
  const listEl = document.getElementById('lawResultList');
  if (!results.length) {
    listEl.innerHTML = `<div style="padding:18px; color:var(--ink-muted);">No statutory matches found.</div>`;
    return;
  }
  listEl.innerHTML = results.map((item, idx) => `
    <div class="law-item ${idx === 0 ? 'active' : ''}" data-node-id="${esc(item.id)}" onclick="loadLawNode(this.dataset.nodeId, this)">
      <div class="law-item-top">
        <span class="mono" style="font-size:11.5px; color:var(--accent);">${esc(item.number)}</span>
        <span class="type-tag">${esc(item.doc_type.replace('_', ' '))}</span>
      </div>
      <div class="law-item-title">${esc(item.title)}</div>
    </div>
  `).join('');
  loadLawNode(results[0].id);
}

async function loadLawNode(nodeId, clickedEl) {
  document.querySelectorAll('.law-item').forEach(el => {
    el.classList.toggle('active', el.dataset.nodeId === nodeId);
  });
  const res = await fetch(`/api/law/node/${encodeURIComponent(nodeId)}`);
  if (!res.ok) return;
  const { node, cross_references } = await res.json();
  document.getElementById('lawDetailTitle').textContent = node.title;
  document.getElementById('lawDetailMeta').textContent = `${node.source_doc} · ${node.breadcrumb} · ID: ${node.id}`;
  document.getElementById('lawDetailText').textContent = node.text;

  const refsSec = document.getElementById('lawRefsSection');
  const refsChips = document.getElementById('lawRefsChips');
  if (cross_references && cross_references.length) {
    refsSec.classList.remove('hidden');
    refsChips.innerHTML = cross_references.map(ref => `
      <button class="cit-chip" data-node-id="${esc(ref.id)}" onclick="loadLawNode(this.dataset.nodeId)">
        <span style="opacity:0.75;">${esc(ref.relationship)} ${ref.direction === 'out' ? '&rarr;' : '&larr;'}</span>
        <strong>${esc(ref.number)}</strong>
      </button>
    `).join('');
  } else {
    refsSec.classList.add('hidden');
  }
}

async function runLiveAudit() {
  showError(null);
  const btn = document.getElementById('runAuditBtn');
  const orig = btn.innerHTML;
  btn.disabled = true;
  btn.innerHTML = `<span class="spinner"></span> Auditing 12 Requirements...`;
  try {
    const res = await fetch('/api/audit/run', { method: 'POST' });
    if (!res.ok) {
      const err = await res.json().catch(() => ({ detail: res.statusText }));
      throw new Error(err.detail || 'Live AI audit failed.');
    }
    appData = await res.json();
    renderAll();
    switchTab('matrix');
  } catch (e) {
    showError(e.message);
  } finally {
    btn.disabled = false;
    btn.innerHTML = orig;
  }
}

// Dossier Switcher & Upload Modal
document.getElementById('dossierSelect').addEventListener('change', async (e) => {
  const val = e.target.value;
  if (val === 'upload') {
    openUploadModal();
    return;
  }
  showError(null);
  const res = await fetch(`/api/preset/${encodeURIComponent(val)}`, { method: 'POST' });
  if (res.ok) {
    appData = await res.json();
    selectedReqId = null;
    renderAll();
    if (val === 'mini_fmea_soup') switchTab('deterministic');
    else switchTab('matrix');
  }
});

function openUploadModal() {
  pendingFiles = [];
  document.getElementById('fileInput').value = '';
  document.getElementById('selectedFilesList').textContent = '';
  document.getElementById('uploadDetBtn').disabled = true;
  document.getElementById('uploadAiBtn').disabled = true;
  document.getElementById('uploadModal').classList.add('open');
}

function closeUploadModal() {
  document.getElementById('uploadModal').classList.remove('open');
  if (appData && (appData.dossier_key === 'tidepool_loop' || appData.dossier_key === 'mini_fmea_soup')) {
    document.getElementById('dossierSelect').value = appData.dossier_key;
  }
}

function setPendingFiles(fileList) {
  pendingFiles = Array.from(fileList || []);
  document.getElementById('selectedFilesList').innerHTML = pendingFiles.length
    ? `<strong>${pendingFiles.length} file(s) ready:</strong> ` + pendingFiles.map(f => esc(f.name)).join(', ')
    : '';
  document.getElementById('uploadDetBtn').disabled = pendingFiles.length === 0;
  document.getElementById('uploadAiBtn').disabled = pendingFiles.length === 0;
}

document.getElementById('fileInput').addEventListener('change', (e) => setPendingFiles(e.target.files));
const dz = document.getElementById('dropzone');
dz.addEventListener('dragover', (e) => { e.preventDefault(); dz.classList.add('dragover'); });
dz.addEventListener('dragleave', () => dz.classList.remove('dragover'));
dz.addEventListener('drop', (e) => {
  e.preventDefault();
  dz.classList.remove('dragover');
  setPendingFiles(e.dataTransfer.files);
});

async function submitUpload(runAi) {
  if (!pendingFiles.length) return;
  showError(null);
  const fd = new FormData();
  fd.append('dossier_name', document.getElementById('customDossierName').value.trim() || 'Custom SaMD Dossier');
  fd.append('run_ai', runAi ? 'true' : 'false');
  pendingFiles.forEach(f => fd.append('files', f));

  const detBtn = document.getElementById('uploadDetBtn');
  const aiBtn = document.getElementById('uploadAiBtn');
  detBtn.disabled = true;
  aiBtn.disabled = true;
  if (runAi) aiBtn.innerHTML = `<span class="spinner"></span> Auditing...`;
  try {
    const res = await fetch('/api/upload', { method: 'POST', body: fd });
    if (!res.ok) {
      const err = await res.json().catch(() => ({ detail: res.statusText }));
      throw new Error(err.detail || 'Upload failed.');
    }
    appData = await res.json();
    selectedReqId = null;
    document.getElementById('uploadModal').classList.remove('open');
    renderAll();
    switchTab(runAi ? 'matrix' : 'deterministic');
  } catch (e) {
    showError(e.message);
  } finally {
    detBtn.disabled = false;
    aiBtn.disabled = false;
    aiBtn.textContent = 'Upload & Run AI Audit';
  }
}

document.getElementById('lawQueryInput').addEventListener('keydown', (e) => {
  if (e.key === 'Enter') searchLaw();
});
document.getElementById('lawTypeFilter').addEventListener('change', searchLaw);
document.addEventListener('keydown', (e) => {
  if (e.key === 'Escape') closeUploadModal();
});

fetchState().catch(e => showError(e.message));
