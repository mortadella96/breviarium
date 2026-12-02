'use strict';
const platformName = item => item.platform === "instagram" ? "Instagram" : "TikTok";
const $ = selector => document.querySelector(selector);
const windows = document.documentElement.dataset.platform === 'windows';
const token = $('meta[name="breviarium-token"]').content;
let state = {
  items: [],
  trash: [],
  events: [],
  settings: {},
  engine: {
    ready: false
  },
  queue: {
    paused: false,
    pending: 0
  }
};
let inputMode = 'link',
  selectedFiles = [],
  duplicateItem = null,
  busy = false,
  activeDetail = '',
  detailSignature = '';
let settingsLoaded = false,
  archiveLoaded = false,
  lastState = '',
  polling = false,
  toastTimer, replacementItem = null, titleItem = null;
const labels = {
  queued: 'Queued',
  running: 'Running',
  pausing: 'Pausing…',
  paused: 'Paused',
  waiting_login: 'Waiting for sign-in',
  completed: 'Ready',
  review: 'Completed',
  failed: 'Failed',
  interrupted: 'Interrupted',
  duplicate: 'Already in archive'
};
const esc = value => String(value ?? '').replace(/[&<>"']/g, c => ({
  '&': '&amp;',
  '<': '&lt;',
  '>': '&gt;',
  '"': '&quot;',
  "'": '&#39;'
} [c]));
const date = value => new Date(value).toLocaleDateString('en-US', {
  day: 'numeric',
  month: 'short'
});
const analysisDate = new Intl.DateTimeFormat('en-US', {
  dateStyle: 'short',
  timeStyle: 'medium'
});
const stageLabels = {
  queued: 'Starting local engine',
  download: 'Retrieving post',
  read: 'Reading video file',
  audio: 'Reading audio',
  frames: 'Extracting images and on-screen text',
  vision: 'Analyzing images',
  audio_filter: 'Separating speech from music',
  summary: 'Summarizing and checking sources',
  saving: 'Saving analysis'
};
const failureHints = {
  model_unavailable: 'Check the local components in Settings.',
  invalid_media: 'Try exporting the video as MP4 and uploading it again.',
  timeout: 'If it happens again, try a shorter clip or upload the local file.',
  model_output: 'You can retry using the files already saved with this analysis.',
};
const modeName = value => value === 'deep' ? 'Deep' : 'Quick';
const descriptionJobs = new Set();
const pendingJobActions = new Set();
const processingStates = ['queued', 'running', 'pausing'];
const pausedStates = ['pausing', 'paused'];

function duration(seconds) {
  if (seconds == null) return '—';
  seconds = Math.max(0, Math.floor(Number(seconds) || 0));
  const h = Math.floor(seconds / 3600),
    m = Math.floor(seconds % 3600 / 60),
    s = seconds % 60;
  return (h ? String(h).padStart(2, '0') + ':' : '') + String(m).padStart(2, '0') + ':' + String(s).padStart(
    2, '0');
}

function timerHTML(item) {
  const seconds = item.started_at ? item.elapsed_seconds : item.result?.processing_seconds;
  return `<span class="timer" data-started="${item.status==='running'?esc(item.started_at||''):''}" data-elapsed="${seconds??''}">${duration(seconds)}</span>`;
}

function updateTimers() {
  document.querySelectorAll('.timer').forEach(el => {
    if (el.dataset.started) el.textContent = duration((Date.now() - Date.parse(el.dataset.started)) /
      1000);
  });
}

function toast(message, undoId) {
  const el = $('#toast');
  el.textContent = message;
  if (undoId) {
    const b = document.createElement('button');
    b.className = 'button ghost';
    b.textContent = 'Undo';
    b.addEventListener('click', async () => {
      try {
        await restoreAnalysis(undoId);
      } catch (error) {
        toast(error.message);
      }
    });
    el.append(' ', b);
  }
  el.classList.remove('hidden');
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => el.classList.add('hidden'), undoId ? 10000 : 6500);
}
async function restoreAnalysis(id) {
  const {item} = await api('/api/items/' + encodeURIComponent(id) + '/restore', {});
  await refresh();
  const position = state.items.find(entry => entry.id === id)?.queue_position;
  toast(position ? `Returned to the queue at #${position}.` :
    item.status === 'queued' ? 'Returned to the queue.' : 'Analysis restored.');
}
async function api(path, data) {
  const options = data === undefined ? {} : {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
      'X-Breviarium-Token': token
    },
    body: JSON.stringify(data)
  };
  const response = await fetch(path, options);
  const result = await response.json();
  if (!response.ok) throw new Error(result.error || 'The operation failed.');
  return result;
}
const empty = (title, description) =>
  `<div class="empty-state"><strong>${esc(title)}</strong><p>${esc(description)}</p></div>`;

function taxonomyHTML(r) {
  if (!r.macro_topic && !r.topics?.length && !r.micro_topics?.length) return '';
  return `<div class="result-card taxonomy-card"><h2>Topics</h2>${r.macro_topic?`<p><strong>Broad topic</strong> · ${esc(r.macro_topic)}</p>`:''}${r.topics?.length?`<p><strong>Topics</strong> · ${r.topics.map(esc).join(' · ')}</p>`:''}${r.micro_topics?.length?`<p><strong>Subtopics</strong> · ${r.micro_topics.map(esc).join(' · ')}</p>`:''}</div>`;
}

function descriptionEditorHTML(item, processing) {
  const busy = processing || descriptionJobs.has(item.id);
  return `<details class="description-editor" ${busy||!item.result?'open':''}><summary>Content description${['tiktok','instagram'].includes(item.description_origin)?' · '+platformName(item):item.description_origin==='manual'?' · added by you':''}</summary><label for="detail-description">Description text</label><textarea id="detail-description" rows="5" maxlength="20000" ${busy?'disabled':''} placeholder="Paste the post description">${esc(item.description||'')}</textarea><p class="field-help">The description is analyzed as a separate source. You can update it without analyzing the video again.</p>${item.description_needs_analysis?'<p class="description-pending">The current description is not yet included in the note.</p>':''}<div class="detail-actions"><button class="button secondary" id="save-description" ${busy?'disabled':''}>${descriptionJobs.has(item.id)?'Analyzing the description…':item.result?'Save and analyze description':'Save description'}</button>${item.source_kind==='link'?`<button class="button secondary" id="refresh-description" ${busy?'disabled':''}>Refresh description from ${platformName(item)}</button>`:''}</div></details>`;
}

function wireDescriptionEditor(item) {
  for (const [id, fromTikTok] of [
      ['save-description', false],
      ['refresh-description', true]
    ]) {
    $('#' + id)?.addEventListener('click', async () => {
      if (descriptionJobs.has(item.id)) return;
      descriptionJobs.add(item.id);
      for (const name of ['save-description', 'refresh-description', 'export-note'])
        if ($('#' + name)) $('#' + name).disabled = true;
      $('#' + id).textContent = fromTikTok ? 'Reading the description…' : 'Analyzing the description…';
      try {
        await api('/api/items/' + item.id + (fromTikTok ? '/refresh-description' : '/description'),
          fromTikTok ? {} : {
            description: $('#detail-description').value,
            analyze: !!item.result
          });
        toast(item.result ? 'Description analyzed. You can export the updated note to Obsidian.' :
          'Description saved.');
      } catch (error) {
        toast(error.message);
      } finally {
        descriptionJobs.delete(item.id);
        await refresh();
        if (activeDetail === item.id) await showDetail(item.id);
      }
    });
  }
}

function itemMetadata(item) {
  const time = item.finished_at && item.elapsed_seconds ? ` · ${duration(item.elapsed_seconds)}` : '';
  const stamp = item.analyzed_at ? analysisDate.format(new Date(item.analyzed_at)) : date(item.created_at);
  return `${esc(item.creator || 'Unknown creator')} · ${esc(stamp)}${time} · ${modeName(item.analysis_mode)}`;
}

function itemStatus(item) {
  const position = item.status === 'queued' && item.queue_position ? ` · #${item.queue_position}` : '';
  return `<span class="status ${esc(item.status)}">${esc((labels[item.status] || item.status) + position)}</span>`;
}

function itemRow(item) {
  return `<button type="button" class="item-row" data-item="${esc(item.id)}"><span class="item-info"><strong>${esc(item.title)}</strong><small>${itemMetadata(item)}</small></span>${itemStatus(item)}</button>`;
}

function wireItems(parent) {
  parent.querySelectorAll('[data-item]').forEach(b => b.addEventListener('click', () => {
    location.hash = 'item/' + b.dataset.item;
  }));
}

function renderFeatured(items) {
  const panel = $('#home-featured');
  if (panel) panel.querySelector('span').textContent = state.settings.vault_path ? 'Obsidian connected' :
    'Connect Obsidian';
}

function renderLists() {
  const items = state.items;
  renderFeatured(items);
  $('#archive-count').textContent = items.length;
  $('#recent-count').textContent = items.length || '';
  $('#queue-count').textContent = state.queue.pending;
  $('#stat-saved').textContent = items.filter(i => i.has_result).length;
  $('#stat-pending').textContent = state.queue.pending;
  $('#stat-running').textContent = items.filter(i => i.status === 'running').length;
  $('#recent-items').innerHTML = items.length ? items.slice(0, 4).map(itemRow).join('') : empty(
    'No videos yet.', 'Add a link or a file to get started.');
  wireItems($('#recent-items'));
  renderArchive();
  renderQueue();
  $('#alert-count').textContent = state.events.filter(e => !e.seen).length;
  renderNotifications(items);
  $('#trash-items').innerHTML = state.trash.length ? state.trash.map(i =>
    `<div class="trash-row"><span class="item-symbol" aria-hidden="true"><svg class="nav-icon"><use href="/static/icons.svg#trash"/></svg></span><div class="item-info"><strong>${esc(i.title)}</strong><small>Removed ${esc(date(i.deleted_at))}</small></div><button type="button" class="button primary" data-restore="${esc(i.id)}" aria-label="Restore ${esc(i.title)}">Restore</button></div>`
  ).join('') : empty('The trash is empty.', 'Analyses removed from the archive will appear here.');
  document.querySelectorAll('[data-restore]').forEach(b => b.addEventListener('click', async () => {
    try {
      await restoreAnalysis(b.dataset.restore);
    } catch (error) {
      toast(error.message);
    }
  }));
}

function renderNotifications(items) {
  const alerts = $('#alerts-list');
  const byId = new Map(items.map(item => [item.id, item]));
  const groups = new Map([['Needs attention', []], ['Completed', []], ['Activity', []]]);
  for (const event of state.events) {
    const warning = ['failed', 'interrupted', 'export_error', 'waiting_login'].includes(event.kind);
    const finished = ['completed', 'review'].includes(event.kind);
    groups.get(warning ? 'Needs attention' : finished ? 'Completed' : 'Activity').push(
      `<button type="button" class="item-row event-row ${event.seen ? '' : 'unread'}" data-item="${esc(event.item_id)}">
        <span class="item-symbol" aria-hidden="true">${warning ? '!' : finished ? '✓' : '·'}</span>
        <span class="item-info"><strong>${esc(event.message)}</strong><small>${esc(byId.get(event.item_id)?.title || 'Analysis')} · ${esc(date(event.created_at))}</small></span>
      </button>`
    );
  }
  alerts.innerHTML = state.events.length ? [...groups].filter(([, rows]) => rows.length).map(([title, rows]) =>
    `<section class="event-group"><h2>${title}</h2><div class="item-list">${rows.join('')}</div></section>`
  ).join('') : empty('No notifications yet.', 'Status updates will appear here.');
  $('#mark-seen').disabled = !state.events.some(event => !event.seen);
  wireItems(alerts);
}

const archiveActions = {
  running: ['pause', 'Pause'],
  paused: ['resume', 'Resume']
};

function archiveRow(item) {
  const action = archiveActions[item.status];
  const source = item.source_kind === 'file' ? 'Video file' : platformName(item);
  const topic = item.topics?.find(Boolean);
  return `<article class="archive-entry">
    <div class="archive-card-meta"><span>${esc(topic || source)}</span>${itemStatus(item)}</div>
    <h2>${esc(item.title)}</h2>
    <p>${itemMetadata(item)}${topic ? ' · ' + esc(source) : ''}</p>
    <div class="archive-card-actions">
      <button type="button" class="button ghost" data-item="${esc(item.id)}" aria-label="Open ${esc(item.title)}">Open</button>
      ${action ? `<button type="button" class="button secondary" data-job-id="${esc(item.id)}"
        data-job-action="${action[0]}" aria-label="${action[1]} ${esc(item.title)}">${action[1]}</button>` : ''}
    </div>
  </article>`;
}

function renderArchive() {
  if (!archiveLoaded) return;
  const query = $('#search').value.toLowerCase().trim(),
    filter = $('#status-filter').value;
  const items = state.items.filter(i => {
    const source = i.source_kind === 'file' ? 'Video file' : platformName(i);
    const match = (`${i.title} ${i.creator} ${source} ${i.preview} ${(i.topics||[]).join(' ')}`).toLowerCase()
      .includes(query);
    return match && (filter === 'all' || i.status === filter || (filter === 'active' && processingStates.includes(i.status)) || (filter === 'problem' && ['failed', 'interrupted', 'waiting_login'].includes(i.status)));
  });
  const archive = $('#archive-items');
  archive.setAttribute('aria-busy', 'false');
  const restricted = Boolean(query) || filter !== 'all';
  archive.innerHTML = items.length ? items.map(archiveRow).join('') : empty(restricted ?
    'No matching analyses.' : 'Your archive is empty.', restricted ?
    'Try changing the search or status filter.' : 'Add a video to get started.');
  const count = `${items.length} ${items.length === 1 ? 'analysis' : 'analyses'}`;
  if ($('#archive-results').textContent !== count) $('#archive-results').textContent = count;
  wireItems(archive);
  wireJobControls(archive);
}

function wireJobControls(root) {
  const messages = {
    pause: 'Pause requested.',
    resume: 'Analysis added back to the queue.',
    prioritize: 'Analysis moved to the top of the queue.',
    cancel: 'Cancellation requested.',
    retry: 'Analysis added back to the queue.',
    'remove-from-queue': 'Video moved to Trash.'
  };
  root.querySelectorAll('[data-job-action]').forEach(button => {
    const {jobAction, jobId} = button.dataset;
    button.disabled = pendingJobActions.has(jobId);
    button.addEventListener('click', async () => {
      if (pendingJobActions.has(jobId)) return;
      pendingJobActions.add(jobId);
      button.disabled = true;
      try {
        await api('/api/items/' + encodeURIComponent(jobId) + '/' + jobAction, {});
        toast(messages[jobAction], jobAction === 'remove-from-queue' ? jobId : undefined);
        if (jobAction === 'remove-from-queue' && activeDetail === jobId) location.hash = 'queue';
        await refresh();
      } catch (error) {
        toast(error.message);
      } finally {
        pendingJobActions.delete(jobId);
        document.querySelectorAll('[data-job-action]').forEach(control => {
          if (control.dataset.jobId === jobId) control.disabled = false;
        });
      }
    });
  });
}

function analysisPhase(item) {
  const stage = stageLabels[item.stage] || 'Preparing the analysis';
  const count = item.message?.match(/\b(\d+) (?:of|di) (\d+)\b/);
  return count ? `${stage} · ${count[1]} of ${count[2]}` : stage;
}

function moveToTopButton(item) {
  if (!state.queue.can_prioritize || item.status !== 'queued' || !(item.queue_position > 1)) return '';
  return `<button type="button" class="button secondary queue-action" data-job-id="${esc(item.id)}"
    data-job-action="prioritize" aria-label="Move ${esc(item.title)} to the top of the queue">Move to top</button>`;
}

const queuePhases = [
  ['Retrieve', ['queued', 'preparation', 'download', 'read']],
  ['Read media', ['audio', 'frames', 'vision', 'audio_filter']],
  ['Summarize', ['summary']],
  ['Save', ['saving']]
];

function queuePhaseRail(item, phase, percent) {
  const active = queuePhases.findIndex(([, stages]) => stages.includes(item.stage));
  return `<div class="queue-progress">
    <ol class="queue-phases" aria-label="Analysis phases">
      ${queuePhases.map(([label], index) => `<li${index === active ? ' aria-current="step"' :
        index < active ? ' class="done"' : ''}>${label}</li>`).join('')}
    </ol>
    <progress class="visually-hidden" max="100" value="${percent}" aria-label="Estimated analysis progress" aria-valuetext="${percent}% · ${esc(phase)}"></progress>
    <span class="queue-estimate" aria-hidden="true" title="Estimated progress">≈${percent}%</span>
  </div>`;
}

function renderQueueFailures() {
  const failures = state.items.filter(item => item.status === 'failed').slice(0, 3);
  $('#queue-attention').classList.toggle('hidden', !failures.length);
  const list = $('#queue-failures');
  list.innerHTML = failures.map(item => {
    const id = esc(item.id);
    const fallback = item.source_kind === 'link' ? 'Check the link and retry, or use a local video file.' :
      'Check that the video opens, then retry the analysis.';
    return `<article class="queue-entry queue-failure">
      <div class="item-info">
        <button type="button" class="queue-item-link" data-item="${id}"><strong>${esc(item.title)}</strong></button>
        <p>${esc(failureHints[item.failure_code] || fallback)}</p>
        <details><summary>Technical details</summary><p>${esc(item.message || 'Analysis failed.')}</p></details>
      </div>
      <button type="button" class="button secondary queue-action" data-job-id="${id}" data-job-action="retry" aria-label="Retry ${esc(item.title)}">Retry</button>
    </article>`;
  }).join('');
  wireItems(list);
  wireJobControls(list);
}

function renderQueue() {
  const active = state.items.filter(i => ['running', 'pausing'].includes(i.status));
  const waiting = state.items.filter(i => i.status === 'queued')
    .sort((a, b) => a.queue_position - b.queue_position);
  const paused = state.items.filter(i => i.status === 'paused');
  const login = state.items.filter(i => i.status === 'waiting_login');
  $('#queue-toggle').textContent = state.queue.paused ? 'Resume queue' : 'Pause queue';
  $('#queue-status').textContent = state.queue.paused ?
    'Queue paused. The current analysis will continue and queued videos will wait.' : waiting.length ?
    `${waiting.length} waiting. Position #1 runs next.` :
    login.length ? 'Waiting posts return to the queue after sign-in.' :
    'The queue is ready. You can add several links or files at once.';
  const queue = $('#queue-items');
  queue.innerHTML = [...active, ...waiting, ...paused, ...login].map(item => {
    const running = item.status === 'running';
    const id = esc(item.id);
    const phase = analysisPhase(item);
    const label = running ? phase : item.status === 'queued' ? 'Waiting' : labels[item.status];
    const percent = Math.min(99, Math.max(0, Math.round(Number(item.progress) || 0)));
    const position = running ? '<span class="pulse"></span>' :
      item.status === 'queued' && item.queue_position ?
        `<span aria-label="Queue position ${esc(item.queue_position)}">#${esc(item.queue_position)}</span>` : '';
    return `<div class="queue-entry ${running ? 'running' : ''}">
      <span class="queue-position" ${running?'aria-hidden="true"':''}>${position}</span>
      <div class="item-info">
        <button class="queue-item-link" type="button" data-item="${id}">
          <strong>${esc(item.title)}</strong><small>${esc(label)} · ${modeName(item.analysis_mode)}</small>
        </button>
      </div>
      <div class="queue-controls">
        ${running ? timerHTML(item) : ''}
        ${running ? `<button type="button" class="button secondary queue-action" data-job-id="${id}" data-job-action="pause">Pause</button>` : ''}
        ${item.status === 'paused' ? `<button type="button" class="button secondary queue-action" data-job-id="${id}" data-job-action="resume">Resume</button>` : ''}
        ${moveToTopButton(item)}
        ${running ? `<button type="button" class="button ghost queue-action" data-job-id="${id}" data-job-action="cancel">Cancel</button>` : ''}
        ${item.status === 'queued' ? `<button type="button" class="button ghost queue-action" data-job-id="${id}" data-job-action="remove-from-queue" aria-label="Remove ${esc(item.title)} from the queue">Remove</button>` : ''}
      </div>
      ${running ? queuePhaseRail(item, phase, percent) : ''}
    </div>`;
  }).join('') || empty('No videos in the queue.', 'Add a link or file to start an analysis.');
  wireItems(queue);
  wireJobControls(queue);
  renderQueueFailures();
  updateTimers();
}

function renderEngine() {
  const e = state.engine;
  $('#engine-status span:last-child').textContent = e.ready ? 'Ready · local' : e.message;
  $('#engine-status').classList.toggle('problem', !e.ready);
  $('#engine-details').textContent = e.message;
  $('#setup-banner').classList.toggle('hidden', e.ready);
  $('#setup-banner').textContent = e.state === 'missing' ?
    (windows ? 'Open “Install components Windows.cmd” in the app folder.' :
      'Open “Install components.command” in the app folder.') : e.message;
  $('#submit-video').disabled = busy || !e.ready;
}
async function refresh() {
  if (polling) return;
  polling = true;
  try {
    state = await api('/api/state');
    archiveLoaded = true;
    document.querySelector('.offline-banner')?.remove();
    renderEngine();
    const signature = JSON.stringify([state.items, state.events, state.trash, state.queue]);
    if (signature !== lastState) {
      lastState = signature;
      renderLists();
    }
    if (!settingsLoaded) {
      $('#vault-path').value = state.settings.vault_path || '';
      $('#export-folder').value = state.settings.export_folder || 'breviarium';
      $('#auto-export').checked = !!state.settings.auto_export;
      $('#default-mode').value = state.settings.analysis_mode || 'fast';
      $('#analysis-mode').value = state.settings.analysis_mode || 'fast';
      settingsLoaded = true;
      explainMode();
    }
    $('#tiktok-login').disabled = !!state.tiktok_login_running;
    $('#tiktok-login').textContent = state.tiktok_login_running ? 'Signing in…' : 'Sign in to TikTok ↗';
    $('#session-status').textContent = state.tiktok_login_running ?
      'Sign in in the TikTok window, then choose “Use this session”.' : state.tiktok_session ?
      'A TikTok session is saved on this computer.' :
      state.tiktok_cookie_file ? 'The saved TikTok session is invalid. Sign in again to resume waiting posts.' :
      'No session saved. Accessible public videos can be retrieved without an account.';
    $('#remove-session').disabled = !state.tiktok_cookie_file;
    $('#instagram-login').disabled = !!state.instagram_login_running;
    $('#instagram-login').textContent = state.instagram_login_running ? 'Signing in…' : 'Sign in to Instagram ↗';
    $('#instagram-session-status').textContent = state.instagram_login_running ?
      'Sign in in the Instagram window, then choose “Use this session”.' : state.instagram_session ?
      'An Instagram session is saved on this computer.' : 'No Instagram session saved.';
    $('#remove-instagram-session').disabled = !state.instagram_session;
    renderTelegram(state.telegram || {});
    if (activeDetail) {
      const i = state.items.find(i => i.id === activeDetail);
      const key = i ? JSON.stringify([i.updated_at, i.status, i.title, i.obsidian_path, i.queue_position]) : '';
      if (key !== detailSignature) {
        detailSignature = key;
        await showDetail(activeDetail);
      }
      const bar = $('#detail-content .progress-track');
      if (bar && i?.id === activeDetail && i.status === 'running') bar.value = i.progress;
    }
  } catch (error) {
    if (!document.querySelector('.offline-banner')) {
      const b = document.createElement('div');
      b.className = 'offline-banner';
      b.textContent = 'Connection lost. Check that Breviarium is running.';
      document.body.prepend(b);
    }
  } finally {
    polling = false;
  }
}

function route() {
  const hash = location.hash.slice(1) || 'home';
  const page = hash.startsWith('item/') ? 'detail' : (['home', 'queue', 'archive', 'alerts', 'trash',
    'settings'
  ].includes(hash) ? hash : 'home');
  document.querySelectorAll('.view').forEach(v => v.classList.toggle('hidden', v.id !== 'view-' + page));
  document.querySelectorAll('[data-nav]').forEach(link => {
    const selected = link.dataset.nav === (page === 'detail' ? 'archive' : page);
    link.classList.toggle('active', selected);
    if (selected) link.setAttribute('aria-current', 'page');
    else link.removeAttribute('aria-current');
  });
  if (page === 'home' || page === 'queue') {
    const mount = $('#' + page + '-capture');
    const capture = $('#capture-card');
    if (capture.parentElement !== mount) mount.append(capture);
  }
  $('#page-label').textContent = {
    home: 'New analysis',
    queue: 'Queue',
    archive: 'Archive',
    alerts: 'Notifications',
    trash: 'Trash',
    settings: 'Settings',
    detail: 'Your analysis'
  } [page];
  activeDetail = page === 'detail' ? hash.split('/')[1] : '';
  detailSignature = '';
  if (activeDetail) showDetail(activeDetail).catch(e => toast(e.message));
  window.scrollTo({
    top: 0,
    behavior: 'instant'
  });
}

function showDuplicate(item) {
  duplicateItem = item;
  $('#duplicate-description').textContent = item.title + (item.creator ? ' · ' + item.creator : '');
  $('#duplicate-retry').disabled = processingStates.includes(item.status) || pausedStates.includes(item.status);
  $('#duplicate-dialog').showModal();
}

function setInputMode(mode) {
  inputMode = mode;
  for (const tab of ['link', 'file']) {
    $('#tab-' + tab).setAttribute('aria-selected', String(tab === mode));
    $('#tab-' + tab).tabIndex = tab === mode ? 0 : -1;
    $('#panel-' + tab).classList.toggle('hidden', tab !== mode);
  }
}

function setFiles(files) {
  const list = Array.from(files || []);
  if (!list.length) return;
  if (list.some(f => f.size > 512 * 1024 * 1024)) {
    toast('Each video must be smaller than 512 MB.');
    return;
  }
  selectedFiles = list;
  $('#file-label').textContent = list.length === 1 ? list[0].name :
    `${list.length} videos selected · ${list.map(f=>f.name).join(', ')}`;
}

function explainMode() {
  $('#mode-explanation').textContent = $('#analysis-mode').value === 'deep' ?
    'Two speech recognition passes, music separation where they disagree, and additional checks on images and on-screen text. Takes longer.' :
    'One speech model, on-screen text recognition and analysis of representative scenes. Best for clear audio and readable slides.';
}
async function uploadFile(file, index, total) {
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    xhr.open('POST', '/api/uploads?filename=' + encodeURIComponent(file.name));
    xhr.setRequestHeader('X-Breviarium-Token', token);
    xhr.setRequestHeader('Content-Type', 'application/octet-stream');
    xhr.upload.onprogress = e => {
      if (e.lengthComputable) $('#capture-message').textContent =
        `Uploading ${index+1} of ${total} · ${Math.round(e.loaded/e.total*100)}%`;
    };
    xhr.onload = () => {
      try {
        const value = JSON.parse(xhr.responseText);
        if (xhr.status >= 400) reject(new Error(value.error));
        else resolve(value);
      } catch {
        reject(new Error('Upload failed.'));
      }
    };
    xhr.onerror = () => reject(new Error('Upload interrupted. Try again.'));
    xhr.send(file);
  });
}

function extractLinks(text) {
  const links = text.match(/(?:https?:\/\/)?(?:(?:(?:www|vm|vt|m)\.)?tiktok\.com|(?:(?:www|m)\.)?instagram\.com)\/[^\s<>"“”]+/gi) || [];
  return [...new Set(links.map(s => (/^https?:/i.test(s) ? s : 'https://' + s).replace(/[),.;!?]+$/, '')))];
}
$('#capture-form').addEventListener('submit', async event => {
  event.preventDefault();
  if (busy) return;
  const message = $('#capture-message');
  message.classList.remove('error');
  message.textContent = '';
  const source = inputMode;
  const links = extractLinks($('#video-url').value);
  if (source === 'link' && !links.length) {
    message.textContent = 'Paste at least one valid TikTok or Instagram link.';
    message.classList.add('error');
    $('#video-url').focus();
    return;
  }
  if (source === 'file' && !selectedFiles.length) {
    message.textContent = 'Choose at least one video file.';
    message.classList.add('error');
    $('#video-file').focus();
    return;
  }
  busy = true;
  renderEngine();
  const inputs = source === 'link' ? links : [...selectedFiles];
  const description = $('#video-description').value.trim();
  if (description && inputs.length > 1) {
    busy = false;
    renderEngine();
    message.textContent =
      'Select one video to add a description now. You can edit each description later.';
    return;
  }
  const addedIds = [], duplicates = [], errors = [];
  try {
    for (let index = 0; index < inputs.length; index++) {
      try {
        const payload = {
          creator: $('#creator').value.trim(),
          analysis_mode: $('#analysis-mode').value,
          description
        };
        if (source === 'link') {
          payload.url = inputs[index];
          message.textContent = `Adding to queue · ${index+1} of ${inputs.length}`;
        } else {
          const upload = await uploadFile(inputs[index], index, inputs.length);
          if (upload.duplicate) {
            duplicates.push(upload.item);
            continue;
          }
          payload.upload_id = upload.upload_id;
          if (replacementItem) payload.replace_item = replacementItem;
        }
        const result = await api('/api/jobs', payload);
        if (result.duplicate) duplicates.push(result.item);
        else addedIds.push(result.item.id);
      } catch (error) {
        errors.push(error.message);
      }
    }
    if (addedIds.length) {
      $('#video-description').value = '';
      $('#video-url').value = '';
      $('#creator').value = '';
      selectedFiles = [];
      $('#video-file').value = '';
      $('#file-label').textContent = 'Drop your videos here';
      replacementItem = null;
      location.hash = 'queue';
    } else if (duplicates.length === 1) showDuplicate(duplicates[0]);
    else if (duplicates.length) toast('These videos are already in the archive.');
    if (errors.length) {
      message.textContent = [...new Set(errors)].join(' ');
      message.classList.add('error');
    }
    await refresh();
    if (addedIds.length) {
      const position = addedIds.length === 1 ? state.items.find(item => item.id === addedIds[0])?.queue_position : null;
      const confirmation = position ? `Added to the queue at #${position}.` :
        `${addedIds.length} ${addedIds.length === 1 ? 'video added' : 'videos added'} to the queue.`;
      toast(confirmation + (duplicates.length ? ` ${duplicates.length} already in the archive.` : ''));
    }
  } finally {
    busy = false;
    renderEngine();
    if (!errors.length) message.textContent = '';
  }
});

function claimsHTML(claims, kind = 'p', sources = []) {
  return (claims || []).map(c => {
    const times = (c.sources || []).map(id => sources.find(s => s.id === id)).filter(Boolean).slice(0, 2)
      .map(s => s.kind === 'description' ? 'Description' : s.media_kind === 'image' ? 'Image '+s.media_index : s.media_index ? 'Video '+s.media_index+' · '+duration(s.local_seconds ?? s.seconds ?? 0) : typeof s.seconds === 'number' ? duration(s
        .seconds) : '');
    const text = kind === 'li' ? c.text.replace(/^\s*\d+[.)]\s+/, '') : c.text;
    return `<${kind}>${esc(text)} ${times.length?`<span class="source-ref">${esc([...new Set(times)].join(' · '))}</span>`:''}</${kind}>`;
  }).join('');
}
async function moveToTrash(id) {
  try {
    await api('/api/items/' + id + '/delete', {});
    if (activeDetail === id) location.hash = 'archive';
    await refresh();
    toast('Analysis moved to trash.', id);
  } catch (error) {
    toast(error.message);
  }
}
async function showDetail(id) {
  const item = await api('/api/items/' + encodeURIComponent(id));
  if (activeDetail !== id) return;
  const r = item.result,
    processing = processingStates.includes(item.status),
    paused = pausedStates.includes(item.status);
  const title = r && !processing && !paused
    ? '<button type="button" id="edit-detail-title" class="title-edit-button" title="Edit title">' +
      '<span>' + esc(item.title) + '</span><span class="title-edit-icon" aria-hidden="true">✎</span></button>'
    : esc(item.title);
  const dateLabel = item.analyzed_at
    ? 'Analyzed ' + analysisDate.format(new Date(item.analyzed_at))
    : 'Added ' + date(item.created_at);
  const videoUrl = item.source_url || '';
  let html =
    `<div class="detail-top"><span class="eyebrow">${item.source_kind==='link'? 'FROM '+platformName(item).toUpperCase():'FROM A VIDEO FILE'}</span><span class="status ${esc(item.status)}">${esc(labels[item.status])}</span></div><h1 class="detail-title">${title}</h1><div class="detail-meta"><span>${esc(item.creator||'Unknown creator')}</span><span>${esc(dateLabel)}</span><span>${modeName(item.analysis_mode)}</span></div>`;
  if (/^https?:\/\//i.test(videoUrl)) html +=
    `<div class="detail-actions"><a class="button secondary" href="${esc(videoUrl)}" target="_blank" rel="noopener noreferrer">Open original video ↗</a></div>`;
  if (processing && !paused) html +=
    `<div class="result-card${item.status === 'running' ? ' current-analysis' : ''}"><div class="progress-header"><h2>${item.status==='queued'?`Queue position ${item.queue_position?'#'+esc(item.queue_position):'—'}`:esc(analysisPhase(item))}</h2>${item.status==='running'?timerHTML(item):'<span class="status queued">Waiting</span>'}</div><progress class="progress-track" max="100" value="${Number(item.progress)||0}" aria-label="Estimated analysis progress"></progress><p>${item.status==='queued'?'The timer starts when this video begins processing.':'You can add more videos while the analysis runs.'}</p><div class="detail-actions">${moveToTopButton(item)}<button class="button secondary" data-job-id="${esc(id)}" data-job-action="${item.status === 'queued' ? 'remove-from-queue' : 'cancel'}">${item.status==='queued'?'Remove from queue':'Cancel analysis'}</button>${item.status === 'running' ? `<button class="button secondary" data-job-id="${esc(id)}" data-job-action="pause">Pause</button>` : ''}<a class="button ghost" href="#queue">Open queue ↗</a></div></div>`;
  if (paused) html +=
    `<div class="result-card"><h2>${labels[item.status]}</h2><p>Resuming starts the analysis again using any saved media.</p>${item.status === 'paused' ? `<div class="detail-actions"><button class="button primary" data-job-id="${esc(id)}" data-job-action="resume">Resume analysis</button></div>` : ''}</div>`;
  if (item.finished_at || r?.processing_seconds) html +=
    `<div class="time-card"><div><span class="stat-caption">${item.elapsed_estimated?'RECORDED TIME · ESTIMATE':'ANALYSIS TIME'}</span>${timerHTML(item)}</div><div><span class="stat-caption">MODE</span><span class="mode-label">${modeName(item.analysis_mode)}</span></div></div>`;
  if (item.status === 'waiting_login') html +=
    `<div class="notice warning">${esc(item.message)} The post will return to the queue after you sign in again.</div><div class="detail-actions"><a href="#settings" class="button primary">Open settings ↗</a><button class="button secondary" id="replace-file">Use a file for this video</button></div>`;
  if (['failed', 'interrupted'].includes(item.status)) html +=
    `<div class="notice warning">${item.status==='failed' && stageLabels[item.stage]?`<strong>${esc(stageLabels[item.stage])}</strong><br>`:''}${esc(item.message)}${failureHints[item.failure_code]?'<br>'+esc(failureHints[item.failure_code]):''}${r?'<br>The previous result is still available.':''}</div><div class="detail-actions"><button class="button primary" id="retry-job">Retry</button>${item.source_kind==='link'?'<button class="button secondary" id="replace-file">Use a file for this video</button>':''}</div>`;
  if (item.status === 'duplicate') html +=
    `<a class="button primary" href="#item/${esc(item.duplicate_of)}">Open existing analysis ↗</a>`;
  if (r) {
    if (!['completed', 'review'].includes(item.status)) {
      html += `<p class="detail-note">Saved note · ${r.warnings?.length ? 'Completed' : 'Ready'}</p>`;
    }
    if (processing) html +=
      '<div class="notice">The previous result stays available until the new analysis finishes.</div>';
    html +=
      `<div class="detail-actions"><button class="button primary" id="export-note" ${descriptionJobs.has(item.id)?'disabled':''}>Export to Obsidian ↗</button><a class="button secondary" href="/api/items/${esc(id)}/download">Note and images ↓</a>${!processing&&!paused&&!['failed','interrupted','waiting_login'].includes(item.status)?'<button class="button secondary" id="retry-job">Reanalyze</button>':''}</div>`;
    if (!processing && !paused) html +=
      `<div class="detail-actions"><select id="retry-mode" aria-label="Reanalysis mode"><option value="fast" ${item.analysis_mode==='fast'?'selected':''}>Quick</option>${windows?'':`<option value="deep" ${item.analysis_mode==='deep'?'selected':''}>Deep</option>`}</select></div>`;
    if (item.obsidian_path) html += '<p class="detail-note">✓ Note exported to Obsidian</p>';
    html +=
      `<div class="creator-edit"><input id="detail-creator" value="${esc(item.creator)}" placeholder="@creator_name" aria-label="Creator name" maxlength="100"><button class="button secondary" id="save-creator">Save creator</button>${item.source_kind==='link'?`<button class="button secondary" id="refresh-creator">Refresh from ${platformName(item)}</button>`:''}</div>`;
    if (r.warnings?.length) html +=
      `<div class="notice warning"><strong>Analysis warnings</strong><ul class="warning-list">${r.warnings.map(w=>'<li>'+esc(w)+'</li>').join('')}</ul></div>`;
    html += descriptionEditorHTML(item, processing) + taxonomyHTML(r);
    html +=
      `<div class="result-card"><h2>Summary</h2>${claimsHTML(r.summary,'p',r.sources)||'<p>There was not enough content for a summary.</p>'}</div>`;
    if (r.points?.length) html +=
      `<div class="result-card"><h2>Key points</h2><ul>${claimsHTML(r.points,'li',r.sources)}</ul></div>`;
    for (const block of r.lists || []) {
      const tag = block.kind === 'steps' ? 'ol' : 'ul';
      html +=
        `<div class="result-card"><h2>${esc(block.title)}</h2><${tag}>${claimsHTML(block.items,'li',r.sources)}</${tag}></div>`;
    }
    if (r.description_points?.length) html +=
      `<div class="result-card"><h2>From the post description</h2><p class="field-help">Information from the post description, separate from speech and images.</p><ul>${claimsHTML(r.description_points,'li',r.sources)}</ul></div>`;
    if (r.frames?.length) html +=
      `<div class="result-card"><h2>Key images · ${r.frames.length}</h2><div class="image-grid">${r.frames.map(f=>`<button class="frame-card" data-image="${esc(f.file)}" data-caption="${esc(f.timestamp+' · '+f.caption)}"><img loading="lazy" src="/assets/${encodeURI(f.file)}" alt="${esc(f.caption||'Frame from the video')}"><span><strong>${esc(f.timestamp)}</strong> · ${esc(f.caption)}</span></button>`).join('')}</div></div>`;
    if (r.analysis_mode === 'fast' && r.coverage?.ocr_frames) html +=
      `<p class="detail-note">Quick analysis read on-screen text in ${r.coverage.ocr_frames} frames and inspected ${r.coverage.vision_frames} scenes.</p>`;
    html +=
      '<p class="detail-note">Based on the content and post description. The full transcript is discarded.</p>';
  }
  if (!r) html += descriptionEditorHTML(item, processing);
  html +=
    '<div class="detail-actions"><button class="button danger" id="delete-analysis">⌫ Delete analysis</button></div>';
  $('#detail-content').innerHTML = html;
  wireDescriptionEditor(item);
  $('#edit-detail-title')?.addEventListener('click', () => {
    titleItem = item.id;
    $('#title-input').value = item.title;
    $('#title-error').hidden = true;
    $('#title-dialog').showModal();
    $('#title-input').select();
  });
  updateTimers();
  $('#delete-analysis').addEventListener('click', () => moveToTrash(id));
  $('#retry-job')?.addEventListener('click', async () => {
    try {
      await api('/api/items/' + id + '/retry', {
        analysis_mode: $('#retry-mode')?.value || item.analysis_mode || 'fast'
      });
      location.hash = 'queue';
      await refresh();
    } catch (error) {
      toast(error.message);
    }
  });
  wireJobControls($('#detail-content'));
  $('#replace-file')?.addEventListener('click', () => {
    replacementItem = id;
    setInputMode('file');
    location.hash = 'home';
    toast('Choose a file to attach to this analysis.');
  });
  $('#save-creator')?.addEventListener('click', async () => {
    try {
      await api('/api/items/' + id + '/creator', {
        creator: $('#detail-creator').value
      });
      toast('Creator updated.');
      await refresh();
    } catch (error) {
      toast(error.message);
    }
  });
  $('#refresh-creator')?.addEventListener('click', async () => {
    const b = $('#refresh-creator');
    b.disabled = true;
    b.textContent = 'Reading username…';
    try {
      await api('/api/items/' + id + '/refresh-creator', {});
      toast('Username updated from ' + platformName(item) + '.');
      await refresh();
    } catch (error) {
      toast(error.message);
    } finally {
      if (b.isConnected) {
        b.disabled = false;
        b.textContent = 'Refresh from ' + platformName(item);
      }
    }
  });
  $('#export-note')?.addEventListener('click', async () => {
    const b = $('#export-note');
    b.disabled = true;
    b.textContent = 'Finding related notes and preparing the export…';
    try {
      await api('/api/items/' + id + '/export', {});
      toast('Note and images saved in Obsidian.');
      await refresh();
    } catch (error) {
      toast(error.message);
    } finally {
      b.disabled = false;
      b.textContent = 'Export to Obsidian ↗';
    }
  });
  document.querySelectorAll('[data-image]').forEach(b => b.addEventListener('click', () => {
    $('#large-image').src = '/assets/' + encodeURI(b.dataset.image);
    $('#large-caption').textContent = b.dataset.caption;
    $('#image-dialog').showModal();
  }));
}
$('#cancel-title').addEventListener('click', () => $('#title-dialog').close());
$('#title-dialog').addEventListener('cancel', e => {
  if ($('#save-title').disabled) e.preventDefault();
});
$('#title-form').addEventListener('submit', async e => {
  e.preventDefault();
  const button = $('#save-title'), errorBox = $('#title-error');
  if (button.disabled || !titleItem) return;
  const id = titleItem;
  button.disabled = $('#cancel-title').disabled = true;
  button.textContent = 'Saving…';
  errorBox.hidden = true;
  try {
    const {item} = await api('/api/items/' + encodeURIComponent(id) + '/title', {
      title: $('#title-input').value
    });
    $('#title-dialog').close();
    const currentTitle = $('#edit-detail-title span');
    if (activeDetail === id && currentTitle) currentTitle.textContent = item.title;
    toast(item.obsidian_path ? 'Title updated in Breviarium and Obsidian.' : 'Title updated.');
    await refresh();
  } catch (error) {
    errorBox.textContent = error.message;
    errorBox.hidden = false;
  } finally {
    button.disabled = $('#cancel-title').disabled = false;
    button.textContent = 'Save';
  }
});
$('#settings-form').addEventListener('submit', async e => {
  e.preventDefault();
  const message = $('#settings-message');
  try {
    state.settings = await api('/api/settings', {
      vault_path: $('#vault-path').value,
      export_folder: $('#export-folder').value,
      auto_export: $('#auto-export').checked,
      analysis_mode: $('#default-mode').value
    });
    message.classList.remove('error');
    message.textContent = 'Settings saved.';
  } catch (error) {
    message.classList.add('error');
    message.textContent = error.message;
  }
});
$('#pick-vault').addEventListener('click', async () => {
  try {
    const value = await api('/api/pick-vault', {});
    if (value.path) $('#vault-path').value = value.path;
  } catch (error) {
    toast(error.message);
  }
});
$('#queue-toggle').addEventListener('click', async () => {
  try {
    await api('/api/queue', {
      paused: !state.queue.paused
    });
    await refresh();
  } catch (error) {
    toast(error.message);
  }
});
$('#tiktok-cookies').addEventListener('change', async e => {
  const file = e.target.files[0];
  if (!file) return;
  const m = $('#session-message');
  try {
    if (file.size > 90000) throw new Error(
      'The file must contain only the TikTok session and be smaller than 90 KB.');
    await api('/api/tiktok-session', {
      cookies: await file.text()
    });
    m.textContent = 'TikTok session imported. You can retry the links.';
    m.classList.remove('error');
    await refresh();
  } catch (error) {
    m.textContent = error.message;
    m.classList.add('error');
  } finally {
    e.target.value = '';
  }
});
$('#tiktok-login').addEventListener('click', async () => {
  const b = $('#tiktok-login');
  b.disabled = true;
  try {
    await api('/api/tiktok-login', {});
    toast('Sign in in the TikTok window, then choose “Use this session”.');
    await refresh();
  } catch (error) {
    toast(error.message);
    b.disabled = false;
  }
});
$('#remove-session').addEventListener('click', async () => {
  try {
    await api('/api/tiktok-session', {
      remove: true
    });
    await refresh();
    toast('TikTok session removed.');
  } catch (error) {
    toast(error.message);
  }
});
$('#instagram-cookies').addEventListener('change', async e => {
  const file = e.target.files[0];
  if (!file) return;
  const m = $('#instagram-session-message');
  try {
    if (file.size > 90000) throw new Error(
      'The file must contain only the Instagram session and be smaller than 90 KB.');
    await api('/api/instagram-session', {
      cookies: await file.text()
    });
    m.textContent = 'Instagram session imported. You can retry the links.';
    m.classList.remove('error');
    await refresh();
  } catch (error) {
    m.textContent = error.message;
    m.classList.add('error');
  } finally {
    e.target.value = '';
  }
});
$('#instagram-login').addEventListener('click', async () => {
  const b = $('#instagram-login');
  b.disabled = true;
  try {
    await api('/api/instagram-login', {});
    toast('Sign in in the Instagram window, then choose “Use this session”.');
    await refresh();
  } catch (error) {
    toast(error.message);
    b.disabled = false;
  }
});
$('#remove-instagram-session').addEventListener('click', async () => {
  try {
    await api('/api/instagram-session', {
      remove: true
    });
    await refresh();
    toast('Instagram session removed.');
  } catch (error) {
    toast(error.message);
  }
});
let telegramPairURL = '';

function renderTelegram(bot) {
  if (!bot.configured || bot.paired || !bot.pending_pair) telegramPairURL = '';
  const open = $('#telegram-open');
  const openURL = bot.paired ? 'https://t.me/' + bot.username : telegramPairURL;
  open.classList.toggle('hidden', !openURL);
  if (openURL) open.href = openURL;
  else open.removeAttribute('href');
  $('#telegram-form').classList.toggle('hidden', !!bot.configured);
  $('#telegram-actions').classList.toggle('hidden', !bot.configured);
  $('#telegram-pair').classList.toggle('hidden', !bot.configured || !!bot.paired || !!openURL);
  const status = bot.paired ? '@' + bot.username + ' connected. You can send links in the private chat.' :
    bot.configured ? (bot.pending_pair ? 'Open the bot and press Start to pair your account.' :
      'Generate a new link to pair your Telegram account.') : 'No bot connected.';
  $('#telegram-status').textContent = bot.error || status;
}

async function telegramAction(button, action, payload = {}) {
  const message = $('#telegram-message');
  button.disabled = true;
  message.classList.remove('error');
  message.textContent = action === 'connect' ? 'Contacting Telegram…' : '';
  try {
    const result = await api('/api/telegram/' + action, payload);
    if (result.pair_url) telegramPairURL = result.pair_url;
    message.textContent = action === 'disconnect' ? 'Bot disconnected.' : '';
    await refresh();
  } catch (error) {
    message.classList.add('error');
    message.textContent = error.message;
  } finally {
    button.disabled = false;
  }
}

$('#telegram-form').addEventListener('submit', async event => {
  event.preventDefault();
  const input = $('#telegram-token');
  const token = input.value.trim();
  input.value = '';
  await telegramAction(event.submitter, 'connect', {token});
});
$('#telegram-pair').addEventListener('click', event => telegramAction(event.currentTarget, 'pair'));
$('#telegram-disconnect').addEventListener('click', event => telegramAction(event.currentTarget, 'disconnect'));

$('#engine-status').addEventListener('click', () => location.hash = 'settings');
$('#mark-seen').addEventListener('click', async () => {
  try {
    await api('/api/events/seen', {});
    await refresh();
  } catch (error) {
    toast(error.message);
  }
});
$('#search').addEventListener('input', renderArchive);
$('#status-filter').addEventListener('change', renderArchive);
if (windows) {
  document.querySelectorAll('select option[value="deep"]').forEach(option => option.remove());
  $('#deep-policy').remove();
  for (const [key, name] of [['tiktok', 'TikTok'], ['instagram', 'Instagram']]) {
    $('#' + key + '-login').classList.add('hidden');
    $('#' + key + '-session-copy').textContent =
      'To use your ' + name + ' account, import a Netscape .txt session file.';
  }
  $('#telegram-login-copy').textContent =
    'Telegram keeps incoming messages for up to 24 hours while your PC is off. Reopen Breviarium to retrieve them.';
}
$('#analysis-mode').addEventListener('change', explainMode);
document.querySelectorAll('[data-input]').forEach(b => b.addEventListener('click', () => setInputMode(b
  .dataset.input)));
$('.tabs').addEventListener('keydown', event => {
  const next = {ArrowLeft: 'link', ArrowRight: 'file', Home: 'link', End: 'file'}[event.key];
  if (!next) return;
  event.preventDefault();
  setInputMode(next);
  $('#tab-' + next).focus();
});
$('#video-file').addEventListener('change', e => setFiles(e.target.files));
$('#dropzone').addEventListener('dragover', e => {
  e.preventDefault();
  $('#dropzone').classList.add('dragover');
});
$('#dropzone').addEventListener('dragleave', () => $('#dropzone').classList.remove('dragover'));
$('#dropzone').addEventListener('drop', e => {
  e.preventDefault();
  $('#dropzone').classList.remove('dragover');
  setFiles(e.dataTransfer.files);
});
$('#duplicate-cancel').addEventListener('click', () => $('#duplicate-dialog').close());
$('#duplicate-open').addEventListener('click', () => {
  $('#duplicate-dialog').close();
  location.hash = 'item/' + (duplicateItem.duplicate_of || duplicateItem.id);
});
$('#duplicate-retry').addEventListener('click', async () => {
  try {
    await api('/api/items/' + duplicateItem.id + '/retry', {
      analysis_mode: $('#analysis-mode').value
    });
    $('#duplicate-dialog').close();
    location.hash = 'queue';
    await refresh();
  } catch (error) {
    toast(error.message);
  }
});
$('#close-image').addEventListener('click', () => $('#image-dialog').close());
window.addEventListener('hashchange', route);
route();
refresh();
setInterval(refresh, 2000);
setInterval(updateTimers, 1000);
