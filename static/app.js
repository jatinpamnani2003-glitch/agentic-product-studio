// Agentic Product Studio — frontend
// Plain vanilla JS so a non-coder can read it. No framework, no build step.

const state = {
  jobId: null,
  pollTimer: null,
};

// ----- tab switching -------------------------------------------------------
const tabButtons = document.querySelectorAll('.tabs button');
const tabSections = {
  upload: document.getElementById('tab-upload'),
  preview: document.getElementById('tab-preview'),
  results: document.getElementById('tab-results'),
};
function showTab(name) {
  tabButtons.forEach(b => b.classList.toggle('active', b.dataset.tab === name));
  Object.entries(tabSections).forEach(([k, el]) => {
    el.classList.toggle('active', k === name);
  });
}
tabButtons.forEach(b => b.addEventListener('click', () => {
  if (!b.disabled) showTab(b.dataset.tab);
}));

// ----- upload tab ----------------------------------------------------------
const dropzone = document.getElementById('dropzone');
const fileInput = document.getElementById('file-input');
const uploadStatus = document.getElementById('upload-status');

dropzone.addEventListener('click', () => fileInput.click());
dropzone.addEventListener('dragover', e => {
  e.preventDefault();
  dropzone.classList.add('dragover');
});
dropzone.addEventListener('dragleave', () => dropzone.classList.remove('dragover'));
dropzone.addEventListener('drop', e => {
  e.preventDefault();
  dropzone.classList.remove('dragover');
  if (e.dataTransfer.files.length) handleFile(e.dataTransfer.files[0]);
});
fileInput.addEventListener('change', e => {
  if (e.target.files.length) handleFile(e.target.files[0]);
});

async function handleFile(file) {
  uploadStatus.textContent = `Uploading ${file.name}…`;
  const body = new FormData();
  body.append('file', file);
  const resp = await fetch('/upload', { method: 'POST', body });
  const data = await resp.json();
  if (!resp.ok) {
    uploadStatus.textContent = `Error: ${data.error || 'upload failed'}`;
    return;
  }
  state.jobId = data.job_id;
  uploadStatus.textContent = `Parsed ${data.total_rows} rows, ${data.product_count} products.`;
  renderPreview(data);
  tabButtons.forEach(b => {
    if (b.dataset.tab === 'preview') b.disabled = false;
  });
  showTab('preview');
}

// ----- preview tab ---------------------------------------------------------
function renderPreview(data) {
  const summary = document.getElementById('preview-summary');
  summary.innerHTML = `<p><strong>${data.product_count}</strong> products ready
    (out of ${data.total_rows} total rows). Variant and image rows will be
    preserved in the output but not sent to Claude.</p>`;
  const tbody = document.querySelector('#preview-table tbody');
  tbody.innerHTML = '';
  data.products.forEach(p => {
    const tr = document.createElement('tr');
    tr.innerHTML = `
      <td>${escapeHtml(p.handle)}</td>
      <td>${escapeHtml(p.current_title)}</td>
      <td>${escapeHtml(p.price)}</td>
      <td>${p.has_body ? 'yes' : '—'}</td>
    `;
    tbody.appendChild(tr);
  });
}

document.getElementById('start-btn').addEventListener('click', async () => {
  if (!state.jobId) return;
  const resp = await fetch(`/generate/${state.jobId}`, { method: 'POST' });
  if (!resp.ok) {
    const d = await resp.json();
    alert(d.error || 'failed to start');
    return;
  }
  tabButtons.forEach(b => {
    if (b.dataset.tab === 'results') b.disabled = false;
  });
  showTab('results');
  startPolling();
});

// ----- results tab ---------------------------------------------------------
function startPolling() {
  if (state.pollTimer) clearInterval(state.pollTimer);
  state.pollTimer = setInterval(poll, 1500);
  poll();
}

async function poll() {
  if (!state.jobId) return;
  const resp = await fetch(`/status/${state.jobId}`);
  const data = await resp.json();
  renderResults(data);
  if (data.status === 'done' || data.status === 'error') {
    clearInterval(state.pollTimer);
    state.pollTimer = null;
    const ready = data.status === 'done';
    document.getElementById('download-import').disabled = !ready;
    document.getElementById('download-review').disabled = !ready;
  }
}

function renderResults(data) {
  const pct = data.progress.total
    ? Math.round((data.progress.completed / data.progress.total) * 100)
    : 0;
  document.getElementById('progress-bar').style.width = pct + '%';
  const text = `${data.progress.completed} / ${data.progress.total} products`
    + (data.status === 'running' ? ' — generating…'
       : data.status === 'done' ? ' — done'
       : data.status === 'error' ? ` — error: ${data.error}`
       : '');
  document.getElementById('progress-text').textContent = text;

  const tbody = document.querySelector('#results-table tbody');
  tbody.innerHTML = '';
  data.results.forEach(r => {
    const tr = document.createElement('tr');
    const titleCell = r.agentic_title || (r.error || (r.status === 'pending' ? '—' : ''));
    tr.innerHTML = `
      <td>${escapeHtml(r.handle)}</td>
      <td>${escapeHtml(r.current_title)}</td>
      <td>${escapeHtml(titleCell)}</td>
      <td>${r.title_len || ''}</td>
      <td class="desc">${escapeHtml(r.agentic_description)}</td>
    `;
    tbody.appendChild(tr);
  });
}

document.getElementById('download-import').addEventListener('click', () => {
  if (state.jobId) window.location.href = `/download/import/${state.jobId}`;
});
document.getElementById('download-review').addEventListener('click', () => {
  if (state.jobId) window.location.href = `/download/review/${state.jobId}`;
});

// ----- helpers -------------------------------------------------------------
function escapeHtml(s) {
  if (s === null || s === undefined) return '';
  return String(s)
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#39;');
}
