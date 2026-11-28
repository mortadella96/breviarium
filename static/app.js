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
  lastState = '',
  polling = false,
  toastTimer, replacementItem = null, titleItem = null;
const labels = {
  queued: 'In coda',
  running: 'In analisi',
  pausing: 'Messa in pausa…',
  paused: 'In pausa',
  waiting_login: 'In attesa di accesso a TikTok',
  completed: 'Pronto',
  review: 'Completato',
  failed: 'Fallito',
  interrupted: 'Interrotto',
  duplicate: 'Già presente'
};
const esc = value => String(value ?? '').replace(/[&<>"']/g, c => ({
  '&': '&amp;',
  '<': '&lt;',
  '>': '&gt;',
  '"': '&quot;',
  "'": '&#39;'
} [c]));
const date = value => new Date(value).toLocaleDateString('it-IT', {
  day: 'numeric',
  month: 'short'
});
const analysisDate = new Intl.DateTimeFormat('it-IT', {
  dateStyle: 'short',
  timeStyle: 'medium',
  timeZone: 'Europe/Rome'
});
const stageLabels = {
  queued: 'Avvio del motore locale',
  download: 'Recupero del post',
  read: 'Lettura del file video',
  audio: 'Lettura dell’audio',
  frames: 'Estrazione di immagini e scritte',
  vision: 'Analisi delle immagini',
  audio_filter: 'Distinzione della voce dalla musica',
  summary: 'Sintesi e controllo delle fonti',
  saving: 'Salvataggio dell’analisi'
};
const failureHints = {
  model_unavailable: 'Controlla lo stato dei componenti locali nelle impostazioni.',
  invalid_media: 'Prova a esportare il video in MP4 e a caricarlo di nuovo.',
  timeout: 'Se si ripete, prova con una clip più breve o con il file locale.',
  model_output: 'Puoi riprovare con i file già salvati nella scheda.',
};
const modeName = value => value === 'deep' ? 'Approfondita' : 'Rapida';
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
    b.textContent = 'Annulla';
    b.addEventListener('click', async () => {
      try {
        await api('/api/items/' + undoId + '/restore', {});
        await refresh();
        toast('Analisi ripristinata.');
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
  if (!response.ok) throw new Error(result.error || 'L’operazione non è riuscita.');
  return result;
}
const empty = (title, description) =>
  `<div class="empty-state"><span class="empty-icon">✳</span><strong>${esc(title)}</strong><p>${esc(description)}</p></div>`;

function taxonomyHTML(r) {
  if (!r.macro_topic && !r.topics?.length && !r.micro_topics?.length) return '';
  return `<div class="result-card taxonomy-card"><h2>Argomenti</h2>${r.macro_topic?`<p><strong>Macroargomento</strong> · ${esc(r.macro_topic)}</p>`:''}${r.topics?.length?`<p><strong>Argomenti</strong> · ${r.topics.map(esc).join(' · ')}</p>`:''}${r.micro_topics?.length?`<p><strong>Microargomenti</strong> · ${r.micro_topics.map(esc).join(' · ')}</p>`:''}</div>`;
}

function descriptionEditorHTML(item, processing) {
  const busy = processing || descriptionJobs.has(item.id);
  return `<details class="description-editor" ${busy||!item.result?'open':''}><summary>Descrizione del contenuto${['tiktok','instagram'].includes(item.description_origin)?' · '+platformName(item):item.description_origin==='manual'?' · inserita da te':''}</summary><label for="detail-description">Testo della descrizione</label><textarea id="detail-description" rows="5" maxlength="20000" ${busy?'disabled':''} placeholder="Incolla la descrizione del post">${esc(item.description||'')}</textarea><p class="field-help">La descrizione viene analizzata come fonte separata. Per aggiornarla non serve rileggere tutto il video.</p>${item.description_needs_analysis?'<p class="description-pending">La descrizione attuale non è ancora inclusa nell’appunto.</p>':''}<div class="detail-actions"><button class="button secondary" id="save-description" ${busy?'disabled':''}>${descriptionJobs.has(item.id)?'Analizzo la descrizione…':item.result?'Salva e analizza descrizione':'Salva descrizione'}</button>${item.source_kind==='link'?`<button class="button secondary" id="refresh-description" ${busy?'disabled':''}>Rileggi descrizione da ${platformName(item)}</button>`:''}</div></details>`;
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
      $('#' + id).textContent = fromTikTok ? 'Leggo la descrizione…' : 'Analizzo la descrizione…';
      try {
        await api('/api/items/' + item.id + (fromTikTok ? '/refresh-description' : '/description'),
          fromTikTok ? {} : {
            description: $('#detail-description').value,
            analyze: !!item.result
          });
        toast(item.result ? 'Descrizione analizzata. Puoi inviare la nota aggiornata a Obsidian.' :
          'Descrizione salvata.');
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

function itemRow(item) {
  const time = item.finished_at && item.elapsed_seconds ? ` · ${duration(item.elapsed_seconds)}` : '';
  const stamp = item.analyzed_at ? analysisDate.format(new Date(item.analyzed_at)) : date(item.created_at);
  return `<button class="item-row" data-item="${esc(item.id)}"><span class="item-symbol">${item.thumbnail?`<img loading="lazy" src="/assets/${encodeURI(item.thumbnail)}" alt="">`:(item.source_kind==='link'?'↗':'▧')}</span><span class="item-info"><strong>${esc(item.title)}</strong><small>${esc(item.creator||'Creator non indicato')} · ${esc(stamp)}${time} · ${modeName(item.analysis_mode)}</small></span><span class="status ${esc(item.status)}">${esc(labels[item.status]||item.status)}</span><span class="item-arrow">↗</span></button>`;
}

function wireItems(parent) {
  parent.querySelectorAll('[data-item]').forEach(b => b.addEventListener('click', () => {
    location.hash = 'item/' + b.dataset.item;
  }));
}

function renderFeatured(items) {
  const panel = $('#home-featured');
  if (panel) panel.querySelector('span').textContent = state.settings.vault_path ? 'Obsidian collegato' :
    'Collega Obsidian';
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
    'La tua raccolta comincia da un video.', 'Aggiungi un link o un file. Le idee rimangono qui.');
  wireItems($('#recent-items'));
  renderArchive();
  renderQueue();
  $('#alert-count').textContent = state.events.filter(e => !e.seen).length;
  $('#alerts-list').innerHTML = state.events.length ? state.events.map(e => {
    const item = items.find(i => i.id === e.item_id);
    return `<button class="item-row event-row ${e.seen?'':'unread'}" data-item="${esc(e.item_id)}"><span class="item-symbol">${['failed','interrupted','export_error','waiting_login'].includes(e.kind)?'!':'✓'}</span><span class="item-info"><strong>${esc(e.message)}</strong><small>${esc(item?.title||'Analisi')} · ${date(e.created_at)}</small></span><span class="item-arrow">↗</span></button>`;
  }).join('') : empty('Tutto tranquillo.', 'Qui troverai gli aggiornamenti sulle tue analisi.');
  wireItems($('#alerts-list'));
  $('#trash-items').innerHTML = state.trash.length ? state.trash.map(i =>
    `<div class="trash-row"><span class="item-symbol">⌫</span><strong>${esc(i.title)}</strong><button class="button secondary" data-restore="${esc(i.id)}">Ripristina</button></div>`
  ).join('') : empty('Il cestino è vuoto.', 'Le analisi che elimini dall’archivio appariranno qui.');
  document.querySelectorAll('[data-restore]').forEach(b => b.addEventListener('click', async () => {
    try {
      await api('/api/items/' + b.dataset.restore + '/restore', {});
      await refresh();
      toast('Analisi ripristinata.');
    } catch (error) {
      toast(error.message);
    }
  }));
}

const archiveActions = {
  running: ['pause', 'Pausa'],
  paused: ['resume', 'Riprendi'],
  failed: ['retry', 'Riprova'],
  interrupted: ['retry', 'Riprova'],
  completed: ['retry', 'Rielabora'],
  review: ['retry', 'Rielabora']
};

function archiveRow(item) {
  const action = archiveActions[item.status];
  if (!action) return itemRow(item);
  const [command, label] = action;
  return `<div class="archive-entry">
    ${itemRow(item)}
    <button type="button" class="button secondary archive-action" data-job-id="${esc(item.id)}"
      data-job-action="${command}" aria-label="${label} ${esc(item.title)}">${label}</button>
  </div>`;
}

function renderArchive() {
  const query = $('#search').value.toLowerCase().trim(),
    filter = $('#status-filter').value;
  const items = state.items.filter(i => {
    const match = (`${i.title} ${i.creator} ${i.preview} ${(i.topics||[]).join(' ')}`).toLowerCase()
      .includes(query);
    return match && (filter === 'all' || i.status === filter || (filter === 'active' && processingStates.includes(i.status)) || (filter === 'problem' && ['failed', 'interrupted', 'waiting_login'].includes(i.status)));
  });
  const archive = $('#archive-items');
  archive.innerHTML = items.length ? items.map(archiveRow).join('') : empty(query ?
    'Nessuna analisi trovata.' : 'Il tuo archivio è ancora vuoto.', query ?
    'Prova un altro titolo, creator o argomento.' : 'Aggiungi un video per iniziare.');
  wireItems(archive);
  wireJobControls(archive);
}

function wireJobControls(root) {
  const messages = {
    pause: 'Pausa richiesta.',
    resume: 'Analisi rimessa in coda.',
    retry: 'Analisi rimessa in coda.',
    cancel: 'Interruzione richiesta.'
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
        toast(messages[jobAction]);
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

function renderQueue() {
  const active = state.items.filter(i => ['running', 'pausing'].includes(i.status));
  const waiting = state.items.filter(i => i.status === 'queued')
    .sort((a, b) => a.queue_position - b.queue_position);
  const paused = state.items.filter(i => i.status === 'paused');
  const login = state.items.filter(i => i.status === 'waiting_login');
  $('#queue-toggle').textContent = state.queue.paused ? 'Riprendi la coda' : 'Metti in pausa la coda';
  $('#queue-status').textContent = state.queue.paused ?
    'Coda in pausa. L’analisi già avviata continua; i prossimi video aspettano.' : waiting.length ?
    `${waiting.length} video in attesa. I video vengono analizzati nell’ordine in cui li aggiungi.` :
    login.length ? 'I post in attesa torneranno in coda dopo l’accesso a TikTok.' :
    'La coda è pronta. Puoi aggiungere più link o più file insieme.';
  const queue = $('#queue-items');
  queue.innerHTML = [...active, ...waiting, ...paused, ...login].map(item => {
    const running = item.status === 'running';
    const id = esc(item.id);
    const label = running ? item.message : item.status === 'queued' ? 'In attesa' : labels[item.status];
    const position = running ? '<span class="pulse"></span>' :
      item.status === 'queued' ? String(item.queue_position).padStart(2, '0') : '';
    return `<div class="queue-entry ${running ? 'running' : ''}">
      <span class="queue-position" aria-hidden="true">${position}</span>
      <span class="item-info" data-item="${id}" role="button" tabindex="0">
        <strong>${esc(item.title)}</strong><small>${esc(label)} · ${modeName(item.analysis_mode)}</small>
        ${running ? `<div class="queue-progress"><span style="width:${Number(item.progress) || 0}%"></span></div>` : ''}
      </span>
      ${running ? timerHTML(item) : ''}
      ${running ? `<button class="button secondary queue-action" data-job-id="${id}" data-job-action="pause">Pausa</button>` : ''}
      ${item.status === 'paused' ? `<button class="button secondary queue-action" data-job-id="${id}" data-job-action="resume">Riprendi</button>` : ''}
      ${running || item.status === 'queued' ? `<button class="queue-remove" data-job-id="${id}" data-job-action="cancel" aria-label="${running ? 'Interrompi analisi' : 'Rimuovi dalla coda'}">×</button>` : ''}
    </div>`;
  }).join('') || empty('Nessun video in attesa.', 'Il prossimo può arrivare da un link o da un file.');
  wireItems(queue);
  queue.querySelectorAll('[data-item]').forEach(b => b.addEventListener('keydown', e => {
    if (e.key === 'Enter') location.hash = 'item/' + b.dataset.item;
  }));
  wireJobControls(queue);
  updateTimers();
}

function renderEngine() {
  const e = state.engine;
  $('#engine-status span:last-child').textContent = e.ready ? 'Pronto · in locale' : e.message;
  $('#engine-status').classList.toggle('problem', !e.ready);
  $('#engine-details').textContent = e.message;
  $('#setup-banner').classList.toggle('hidden', e.ready);
  $('#setup-banner').textContent = e.state === 'missing' ?
    (windows ? 'Apri “Installa componenti Windows.cmd” nella cartella dell’app.' :
      'Apri “Installa componenti.command” nella cartella dell’app.') : e.message;
  $('#submit-video').disabled = busy || !e.ready;
}
async function refresh() {
  if (polling) return;
  polling = true;
  try {
    state = await api('/api/state');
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
    $('#tiktok-login').textContent = state.tiktok_login_running ? 'Accesso in corso…' : 'Accedi a TikTok ↗';
    $('#session-status').textContent = state.tiktok_login_running ?
      'Completa l’accesso nella finestra TikTok, poi scegli “Usa questa sessione”.' : state.tiktok_session ?
      'Sessione TikTok presente su questo computer.' :
      state.tiktok_cookie_file ? 'Il file salvato non contiene un accesso TikTok utilizzabile. Accedi di nuovo per riprendere i post in attesa.' :
      'Nessuna sessione presente. I video pubblici accessibili vengono recuperati senza account.';
    $('#remove-session').disabled = !state.tiktok_cookie_file;
    $('#instagram-login').disabled = !!state.instagram_login_running;
    $('#instagram-login').textContent = state.instagram_login_running ? 'Accesso in corso…' : 'Accedi a Instagram ↗';
    $('#instagram-session-status').textContent = state.instagram_login_running ?
      'Completa l’accesso nella finestra Instagram e scegli “Usa questa sessione”.' : state.instagram_session ?
      'Sessione Instagram presente su questo computer.' : 'Nessuna sessione Instagram presente.';
    $('#remove-instagram-session').disabled = !state.instagram_session;
    renderTelegram(state.telegram || {});
    if (activeDetail) {
      const i = state.items.find(i => i.id === activeDetail);
      const key = i ? JSON.stringify([i.updated_at, i.status, i.title, i.obsidian_path, i.queue_position]) : '';
      if (key !== detailSignature) {
        detailSignature = key;
        await showDetail(activeDetail);
      }
    }
  } catch (error) {
    if (!document.querySelector('.offline-banner')) {
      const b = document.createElement('div');
      b.className = 'offline-banner';
      b.textContent = 'Connessione all’app interrotta. Controlla che breviarium sia aperta.';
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
  document.querySelectorAll('[data-nav]').forEach(a => a.classList.toggle('active', a.dataset.nav === (
    page === 'detail' ? 'archive' : page)));
  $('#page-label').textContent = {
    home: 'Nuova analisi',
    queue: 'Coda',
    archive: 'Archivio',
    alerts: 'Avvisi',
    trash: 'Cestino',
    settings: 'Impostazioni',
    detail: 'La tua analisi'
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
    $('#panel-' + tab).classList.toggle('hidden', tab !== mode);
  }
}

function setFiles(files) {
  const list = Array.from(files || []);
  if (!list.length) return;
  if (list.some(f => f.size > 512 * 1024 * 1024)) {
    toast('Ogni video deve essere più piccolo di 512 MB.');
    return;
  }
  selectedFiles = list;
  $('#file-label').textContent = list.length === 1 ? list[0].name :
    `${list.length} video selezionati · ${list.map(f=>f.name).join(', ')}`;
}

function explainMode() {
  $('#mode-explanation').textContent = $('#analysis-mode').value === 'deep' ?
    'Due riconoscitori vocali, attenuazione della musica dove non concordano e più passaggi sulle scritte e sulle immagini. Richiede più tempo.' :
    'Un riconoscitore vocale, lettura delle scritte nei fotogrammi e analisi delle scene rappresentative. Ideale per audio chiaro e slide leggibili.';
}
async function uploadFile(file, index, total) {
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    xhr.open('POST', '/api/uploads?filename=' + encodeURIComponent(file.name));
    xhr.setRequestHeader('X-Breviarium-Token', token);
    xhr.setRequestHeader('Content-Type', 'application/octet-stream');
    xhr.upload.onprogress = e => {
      if (e.lengthComputable) $('#capture-message').textContent =
        `Caricamento ${index+1} di ${total} · ${Math.round(e.loaded/e.total*100)}%`;
    };
    xhr.onload = () => {
      try {
        const value = JSON.parse(xhr.responseText);
        if (xhr.status >= 400) reject(new Error(value.error));
        else resolve(value);
      } catch {
        reject(new Error('Caricamento non riuscito.'));
      }
    };
    xhr.onerror = () => reject(new Error('Caricamento interrotto. Riprova.'));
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
  const links = extractLinks($('#video-url').value);
  if (inputMode === 'link' && !links.length) {
    message.textContent = 'Incolla uno o più link TikTok o Instagram validi.';
    return;
  }
  if (inputMode === 'file' && !selectedFiles.length) {
    message.textContent = 'Scegli almeno un file video.';
    return;
  }
  busy = true;
  renderEngine();
  const inputs = inputMode === 'link' ? links : [...selectedFiles];
  const description = $('#video-description').value.trim();
  if (description && inputs.length > 1) {
    busy = false;
    renderEngine();
    message.textContent =
      'Per aggiungere una descrizione seleziona un solo video. Puoi aggiungerla alle altre analisi dopo.';
    return;
  }
  let added = 0,
    duplicates = [],
    errors = [];
  try {
    for (let index = 0; index < inputs.length; index++) {
      try {
        const payload = {
          creator: $('#creator').value.trim(),
          analysis_mode: $('#analysis-mode').value,
          description
        };
        if (inputMode === 'link') {
          payload.url = inputs[index];
          message.textContent = `Aggiunta alla coda · ${index+1} di ${inputs.length}`;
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
        else added++;
      } catch (error) {
        errors.push(error.message);
      }
    }
    if (added) {
      $('#video-description').value = '';
      $('#video-url').value = '';
      $('#creator').value = '';
      selectedFiles = [];
      $('#video-file').value = '';
      $('#file-label').textContent = 'Trascina qui i tuoi video';
      replacementItem = null;
      location.hash = 'queue';
      toast(
        `${added} ${added===1?'video aggiunto':'video aggiunti'} alla coda.${duplicates.length?' '+duplicates.length+' già presenti.':''}`
      );
    } else if (duplicates.length === 1) showDuplicate(duplicates[0]);
    else if (duplicates.length) toast('Tutti questi video sono già presenti nell’archivio.');
    if (errors.length) {
      message.textContent = [...new Set(errors)].join(' ');
      message.classList.add('error');
    }
    await refresh();
  } finally {
    busy = false;
    renderEngine();
    if (!errors.length) message.textContent = '';
  }
});

function claimsHTML(claims, kind = 'p', sources = []) {
  return (claims || []).map(c => {
    const times = (c.sources || []).map(id => sources.find(s => s.id === id)).filter(Boolean).slice(0, 2)
      .map(s => s.kind === 'description' ? 'Descrizione' : s.media_kind === 'image' ? 'Immagine '+s.media_index : s.media_index ? 'Video '+s.media_index+' · '+duration(s.local_seconds ?? s.seconds ?? 0) : typeof s.seconds === 'number' ? duration(s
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
    toast('Analisi spostata nel cestino.', id);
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
    ? '<button type="button" id="edit-detail-title" class="title-edit-button" title="Modifica titolo">' +
      '<span>' + esc(item.title) + '</span><span class="title-edit-icon" aria-hidden="true">✎</span></button>'
    : esc(item.title);
  const dateLabel = item.analyzed_at
    ? 'Analizzato il ' + analysisDate.format(new Date(item.analyzed_at))
    : 'Aggiunto il ' + date(item.created_at);
  let html =
    `<div class="detail-top"><span class="eyebrow">${item.source_kind==='link'?'DA '+platformName(item).toUpperCase():'DA UN FILE VIDEO'}</span><span class="status ${esc(item.status)}">${esc(labels[item.status])}</span></div><h1 class="detail-title">${title}</h1><div class="detail-meta"><span>${esc(item.creator||'Creator non indicato')}</span><span>${esc(dateLabel)}</span><span>${modeName(item.analysis_mode)}</span>${item.source_url?`<a class="mini-link" href="${esc(item.source_url)}" target="_blank" rel="noreferrer">Post originale ↗</a>`:''}</div>`;
  if (processing && !paused) html +=
    `<div class="result-card"><div class="progress-header"><h2>${item.status==='queued'?`Posizione in coda: ${item.queue_position||'—'}`:esc(item.message)}</h2>${item.status==='running'?timerHTML(item):'<span class="status queued">In attesa</span>'}</div><progress class="progress-track" max="100" value="${Number(item.progress)||0}" aria-label="Avanzamento analisi"></progress><p>${item.status==='queued'?'Il timer parte quando inizia l’elaborazione di questo video.':'Puoi aggiungere altri video mentre l’analisi continua.'}</p><div class="detail-actions"><button class="button secondary" data-job-id="${esc(id)}" data-job-action="cancel">${item.status==='queued'?'Rimuovi dalla coda':'Interrompi analisi'}</button>${item.status === 'running' ? `<button class="button secondary" data-job-id="${esc(id)}" data-job-action="pause">Metti in pausa</button>` : ''}<a class="button ghost" href="#queue">Apri coda ↗</a></div></div>`;
  if (paused) html +=
    `<div class="result-card"><h2>${labels[item.status]}</h2><p>Quando riprendi, l’analisi ricomincia dall’inizio usando il contenuto già disponibile.</p>${item.status === 'paused' ? `<div class="detail-actions"><button class="button primary" data-job-id="${esc(id)}" data-job-action="resume">Riprendi analisi</button></div>` : ''}</div>`;
  if (item.finished_at || r?.processing_seconds) html +=
    `<div class="time-card"><div><span class="stat-caption">${item.elapsed_estimated?'TEMPO REGISTRATO · STIMA':'TEMPO DI ANALISI'}</span>${timerHTML(item)}</div><div><span class="stat-caption">MODALITÀ</span><span class="mode-label">${modeName(item.analysis_mode)}</span></div></div>`;
  if (item.status === 'waiting_login') html +=
    `<div class="notice warning">${esc(item.message)} Il post tornerà in coda dopo un nuovo accesso.</div><div class="detail-actions"><a href="#settings" class="button primary">Apri impostazioni ↗</a><button class="button secondary" id="replace-file">Usa il file per questo video</button></div>`;
  if (['failed', 'interrupted'].includes(item.status)) html +=
    `<div class="notice warning">${item.status==='failed' && stageLabels[item.stage]?`<strong>${esc(stageLabels[item.stage])}</strong><br>`:''}${esc(item.message)}${failureHints[item.failure_code]?'<br>'+esc(failureHints[item.failure_code]):''}${r?'<br>Il risultato precedente è ancora disponibile.':''}</div><div class="detail-actions"><button class="button primary" id="retry-job">Riprova</button>${item.source_kind==='link'?'<button class="button secondary" id="replace-file">Usa il file per questo video</button>':''}</div>`;
  if (item.status === 'duplicate') html +=
    `<a class="button primary" href="#item/${esc(item.duplicate_of)}">Apri analisi esistente ↗</a>`;
  if (r) {
    if (!['completed', 'review'].includes(item.status)) {
      html += `<p class="detail-note">Appunto salvato · ${r.warnings?.length ? 'Completato' : 'Pronto'}</p>`;
    }
    if (processing) html +=
      '<div class="notice">Il risultato precedente resta disponibile fino al completamento della nuova analisi.</div>';
    html +=
      `<div class="detail-actions"><button class="button primary" id="export-note" ${descriptionJobs.has(item.id)?'disabled':''}>Invia a Obsidian ↗</button><a class="button secondary" href="/api/items/${esc(id)}/download">Nota e immagini ↓</a>${!processing&&!paused&&!['failed','interrupted','waiting_login'].includes(item.status)?'<button class="button secondary" id="retry-job">Rielabora</button>':''}</div>`;
    if (!processing && !paused) html +=
      `<div class="detail-actions"><select id="retry-mode" aria-label="Modalità per la rielaborazione"><option value="fast" ${item.analysis_mode==='fast'?'selected':''}>Rapida</option>${windows?'':`<option value="deep" ${item.analysis_mode==='deep'?'selected':''}>Approfondita</option>`}</select></div>`;
    if (item.obsidian_path) html += '<p class="detail-note">✓ Nota inviata a Obsidian</p>';
    html +=
      `<div class="creator-edit"><input id="detail-creator" value="${esc(item.creator)}" placeholder="@nome_creator" aria-label="Nome del creator" maxlength="100"><button class="button secondary" id="save-creator">Salva creator</button>${item.source_kind==='link'?`<button class="button secondary" id="refresh-creator">Rileggi da ${platformName(item)}</button>`:''}</div>`;
    if (r.warnings?.length) html +=
      `<div class="notice warning"><strong>Avvisi dell’analisi</strong><ul class="warning-list">${r.warnings.map(w=>'<li>'+esc(w)+'</li>').join('')}</ul></div>`;
    html += descriptionEditorHTML(item, processing) + taxonomyHTML(r);
    html +=
      `<div class="result-card"><h2>Riassunto</h2>${claimsHTML(r.summary,'p',r.sources)||'<p>Contenuto insufficiente per un riassunto.</p>'}</div>`;
    if (r.points?.length) html +=
      `<div class="result-card"><h2>Punti importanti</h2><ul>${claimsHTML(r.points,'li',r.sources)}</ul></div>`;
    for (const block of r.lists || []) {
      const tag = block.kind === 'steps' ? 'ol' : 'ul';
      html +=
        `<div class="result-card"><h2>${esc(block.title)}</h2><${tag}>${claimsHTML(block.items,'li',r.sources)}</${tag}></div>`;
    }
    if (r.description_points?.length) html +=
      `<div class="result-card"><h2>Dalla descrizione del contenuto</h2><p class="field-help">Informazioni del post, distinte dal parlato e dalle immagini.</p><ul>${claimsHTML(r.description_points,'li',r.sources)}</ul></div>`;
    if (r.frames?.length) html +=
      `<div class="result-card"><h2>Immagini essenziali · ${r.frames.length}</h2><div class="image-grid">${r.frames.map(f=>`<button class="frame-card" data-image="${esc(f.file)}" data-caption="${esc(f.timestamp+' · '+f.caption)}"><img loading="lazy" src="/assets/${encodeURI(f.file)}" alt="${esc(f.caption||'Fotogramma estratto dal video')}"><span><strong>${esc(f.timestamp)}</strong> · ${esc(f.caption)}</span></button>`).join('')}</div></div>`;
    if (r.analysis_mode === 'fast' && r.coverage?.ocr_frames) html +=
      `<p class="detail-note">Analisi rapida: lettura delle scritte in ${r.coverage.ocr_frames} fotogrammi e analisi visiva in ${r.coverage.vision_frames} scene.</p>`;
    html +=
      '<p class="detail-note">Solo contenuto e descrizione del post. Nessuna ricerca esterna. Trascrizione completa non conservata.</p>';
  }
  if (!r) html += descriptionEditorHTML(item, processing);
  html +=
    '<div class="detail-actions"><button class="button danger" id="delete-analysis">⌫ Elimina analisi</button></div>';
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
    toast('Scegli il file da associare a questa analisi.');
  });
  $('#save-creator')?.addEventListener('click', async () => {
    try {
      await api('/api/items/' + id + '/creator', {
        creator: $('#detail-creator').value
      });
      toast('Creator aggiornato.');
      await refresh();
    } catch (error) {
      toast(error.message);
    }
  });
  $('#refresh-creator')?.addEventListener('click', async () => {
    const b = $('#refresh-creator');
    b.disabled = true;
    b.textContent = 'Lettura username…';
    try {
      await api('/api/items/' + id + '/refresh-creator', {});
      toast('Username aggiornato da ' + platformName(item) + '.');
      await refresh();
    } catch (error) {
      toast(error.message);
    } finally {
      if (b.isConnected) {
        b.disabled = false;
        b.textContent = 'Rileggi da ' + platformName(item);
      }
    }
  });
  $('#export-note')?.addEventListener('click', async () => {
    const b = $('#export-note');
    b.disabled = true;
    b.textContent = 'Cerco collegamenti e preparo la nota…';
    try {
      await api('/api/items/' + id + '/export', {});
      toast('Nota e immagini salvate in Obsidian.');
      await refresh();
    } catch (error) {
      toast(error.message);
    } finally {
      b.disabled = false;
      b.textContent = 'Invia a Obsidian ↗';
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
  button.textContent = 'Salvataggio…';
  errorBox.hidden = true;
  try {
    const {item} = await api('/api/items/' + encodeURIComponent(id) + '/title', {
      title: $('#title-input').value
    });
    $('#title-dialog').close();
    const currentTitle = $('#edit-detail-title span');
    if (activeDetail === id && currentTitle) currentTitle.textContent = item.title;
    toast(item.obsidian_path ? 'Titolo aggiornato anche in Obsidian.' : 'Titolo aggiornato.');
    await refresh();
  } catch (error) {
    errorBox.textContent = error.message;
    errorBox.hidden = false;
  } finally {
    button.disabled = $('#cancel-title').disabled = false;
    button.textContent = 'Salva';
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
    message.textContent = 'Impostazioni salvate.';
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
      'Il file deve contenere soltanto la sessione TikTok e deve essere più piccolo di 90 KB.');
    await api('/api/tiktok-session', {
      cookies: await file.text()
    });
    m.textContent = 'Sessione TikTok importata. Puoi riprovare i link.';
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
    toast('Completa l’accesso nella finestra TikTok e scegli “Usa questa sessione”.');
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
    toast('Sessione TikTok rimossa.');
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
      'Il file deve contenere soltanto la sessione Instagram e deve essere più piccolo di 90 KB.');
    await api('/api/instagram-session', {
      cookies: await file.text()
    });
    m.textContent = 'Sessione Instagram importata. Puoi riprovare i link.';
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
    toast('Completa l’accesso nella finestra Instagram e scegli “Usa questa sessione”.');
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
    toast('Sessione Instagram rimossa.');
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
  const status = bot.paired ? '@' + bot.username + ' collegato. Puoi inviare link nella chat privata.' :
    bot.configured ? (bot.pending_pair ? 'Apri il bot e premi Avvia per associare il tuo account.' :
      'Genera un nuovo link per associare il tuo account Telegram.') : 'Nessun bot collegato.';
  $('#telegram-status').textContent = bot.error || status;
}

async function telegramAction(button, action, payload = {}) {
  const message = $('#telegram-message');
  button.disabled = true;
  message.classList.remove('error');
  message.textContent = action === 'connect' ? 'Contatto Telegram…' : '';
  try {
    const result = await api('/api/telegram/' + action, payload);
    if (result.pair_url) telegramPairURL = result.pair_url;
    message.textContent = action === 'disconnect' ? 'Bot scollegato.' : '';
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
  await api('/api/events/seen', {});
  await refresh();
});
$('#search').addEventListener('input', renderArchive);
$('#status-filter').addEventListener('change', renderArchive);
if (windows) {
  document.querySelectorAll('select option[value="deep"]').forEach(option => option.remove());
  $('#deep-policy').remove();
  for (const [key, name] of [['tiktok', 'TikTok'], ['instagram', 'Instagram']]) {
    $('#' + key + '-login').classList.add('hidden');
    $('#' + key + '-session-copy').textContent =
      'Per usare il tuo account ' + name + ', importa un file di sessione Netscape .txt.';
  }
  $('#telegram-login-copy').textContent =
    'Con il PC spento Telegram conserva gli invii fino a 24 ore. Riapri Breviarium per recuperarli.';
}
$('#analysis-mode').addEventListener('change', explainMode);
document.querySelectorAll('[data-input]').forEach(b => b.addEventListener('click', () => setInputMode(b
  .dataset.input)));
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
