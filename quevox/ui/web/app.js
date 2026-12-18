// Quévox front-end. Talks to Python through window.pywebview.api (see quevox/ui/app.py).
const $ = s => document.querySelector(s);
const $$ = s => [...document.querySelectorAll(s)];
const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
let api = null;

const state = {
  voices: [], settings: {}, current: null, detail: null, filter: 'All', query: '',
  snap: {}, toneTimer: null, reference: null, view: 'voices',
  hist: { in: [], out: [] },   // level history for the scope, newest last (dB)
};
const HIST = 150;             // polls kept (~12 s at 80 ms)

// ------------------------------------------------------------------ boot
window.addEventListener('pywebviewready', boot);
if (window.pywebview?.api) boot();

async function boot() {
  if (api) return;
  api = window.pywebview.api;
  icon();
  wire();
  const d = await api.init();
  Object.assign(state, { voices: d.voices, settings: d.settings, current: d.current, detail: d.detail });
  $('#about-version').textContent = `v${d.version}`;
  renderTabs(); renderVoices(); renderPanel(); renderSounds(d.sounds); renderSettings(); renderAiPack(d.ai_pack);
  const v = location.hash.slice(1);
  if (['soundboard', 'settings'].includes(v)) showView(v);
  if (d.first_run_cable) toast('Set up the virtual microphone so other apps can hear your voice.', 'info', 9000);
  loop();
}

// ------------------------------------------------------------------ polling
async function loop() {
  try { applySnap(await api.poll()); } catch (e) { /* window closing */ }
  setTimeout(loop, document.hidden ? 1000 : 80);  // in the tray: barely poll
}

function applySnap(s) {
  const prev = state.snap; state.snap = s;
  const p = $('#power'); p.classList.toggle('on', s.voice_enabled); p.setAttribute('aria-pressed', s.voice_enabled);
  $('#power-label').textContent = s.voice_enabled ? 'Voice on' : 'Voice off';
  $('#t-hear').checked = s.hear_myself; $('#t-mute').checked = s.mic_muted;

  for (const [k, db] of [['in', s.input_db], ['out', s.output_db]]) {
    const h = state.hist[k]; h.push(db); if (h.length > HIST) h.shift();
  }
  if (!document.hidden) drawScope();  // only when new levels arrive: no 60 fps redraws next to a game
  $('#lat-ms').textContent = s.latency_ms ?? '—';
  $('#fig-gpu').textContent = s.gpu_pct == null ? '—' : `${s.gpu_pct}%`;
  $('#fig-block').textContent = s.block_ms ?? '—';
  const note = s.tuned_note || ''; $('#lat-note').textContent = note; $('#lat-note').classList.toggle('hidden', !note);

  const st = $('.state'); st.classList.toggle('live', s.running); st.classList.toggle('off', !s.running);
  $('#state-text').textContent = !s.running ? 'Audio stopped' : s.engine || 'Running';
  $('#route-mic').textContent = s.output?.app_mic || s.output?.device || 'No virtual microphone';
  $('#status').textContent = s.status || '';

  if (s.current !== state.current) { state.current = s.current; markActive(); refreshDetail(); }
  $('#loading').classList.toggle('hidden', !s.loading);
  $('#loading-name').textContent = s.loading ? `Loading ${s.loading} on the GPU…` : '';

  const b = s.banner; $('#banner').classList.toggle('hidden', !b);
  if (b && JSON.stringify(b) !== JSON.stringify(prev.banner)) {
    $('#banner-text').textContent = b.text; $('#banner-btn').textContent = b.label; $('#banner-btn').dataset.action = b.action;
  }
  const dl = s.download; $('#dlbar').classList.toggle('hidden', !dl);
  if (dl) {
    $('#dl-fill').style.width = (dl.total ? dl.done / dl.total * 100 : 0) + '%';
    $('#dl-text').textContent = `${(dl.done / 1e6).toFixed(0)} / ${(dl.total / 1e6).toFixed(0)} MB`;
  }
  if (prev.download && !dl) refreshVoices();
  if (s.recording) updateRecording(s.recording);
  for (const t of s.toasts || []) toast(t.text, t.kind);
}

// ------------------------------------------------------------------ scope: level history of mic and voice
function drawScope() {
  const c = $('#scope'), dpr = devicePixelRatio || 1;
  const w = c.clientWidth, h = c.clientHeight;
  if (c.width !== w * dpr || c.height !== h * dpr) { c.width = w * dpr; c.height = h * dpr; }
  const g = c.getContext('2d');
  g.setTransform(dpr, 0, 0, dpr, 0, 0);
  g.clearRect(0, 0, w, h);
  const mid = h / 2 + 8, amp = h / 2 - 16, step = w / (HIST - 1);
  const lvl = db => Math.max(0, Math.min(1, (db + 60) / 54));
  g.strokeStyle = '#ffffff10'; g.lineWidth = 1;
  g.beginPath(); g.moveTo(0, mid + .5); g.lineTo(w, mid + .5); g.stroke();
  const draw = (hist, color, fill) => {
    const n = hist.length; if (n < 2) return;
    const x0 = w - (n - 1) * step;
    g.beginPath();
    hist.forEach((db, i) => { const x = x0 + i * step, y = mid - lvl(db) * amp; i ? g.lineTo(x, y) : g.moveTo(x, y); });
    for (let i = n - 1; i >= 0; i--) g.lineTo(x0 + i * step, mid + lvl(hist[i]) * amp * .5);
    g.closePath();
    g.fillStyle = fill; g.fill();
    g.beginPath();
    hist.forEach((db, i) => { const x = x0 + i * step, y = mid - lvl(db) * amp; i ? g.lineTo(x, y) : g.moveTo(x, y); });
    g.strokeStyle = color; g.lineWidth = 1.5; g.stroke();
  };
  draw(state.hist.in, '#6b6b69', '#ffffff08');
  draw(state.hist.out, '#b8f5d0', '#b8f5d018');
}

// ------------------------------------------------------------------ voices
function filtered() {
  const q = state.query.trim().toLowerCase();
  return state.voices.filter(v => (state.filter === 'All' || v.category === state.filter) &&
    (!q || `${v.name} ${v.description} ${v.category}`.toLowerCase().includes(q)));
}

function renderTabs() {
  const counts = {};
  state.voices.forEach(v => counts[v.category] = (counts[v.category] || 0) + 1);
  const cats = ['All', ...Object.keys(counts)];
  if (!cats.includes(state.filter)) state.filter = 'All';
  $('#chips').innerHTML = cats.map(c => `<button class="tab${c === state.filter ? ' on' : ''}" data-cat="${esc(c)}">${esc(c)}<span class="n">${c === 'All' ? state.voices.length : counts[c]}</span></button>`).join('');
}

function renderVoices() {
  const list = filtered();
  $('#voice-grid').innerHTML = list.length ? list.map(v => `
    <button class="v${v.key === state.current ? ' on' : ''}" data-key="${esc(v.key)}" title="${esc(v.description)}">
      <span data-ic>${svg(v.icon, 18)}</span>
      <span><b>${esc(v.name)}</b><small>${esc(v.category)}</small></span>
      ${v.needs_download ? '<span class="tag get">Get</span>' : v.ai ? '<span class="tag">AI</span>' : '<span></span>'}
    </button>`).join('')
    : `<div class="empty">No voice matches “${esc(state.query)}”.</div>`;
}

function markActive() { $$('.v').forEach(c => c.classList.toggle('on', c.dataset.key === state.current)); }

async function selectVoice(key) {
  state.current = key; markActive();
  state.detail = await api.select_voice(key);
  renderPanel();
}

async function refreshDetail() {
  state.detail = state.current ? await api.detail(state.current) : null;
  renderPanel();
}

async function refreshVoices() {
  state.voices = await api.voices();
  renderTabs(); renderVoices();
}

function renderPanel() {
  const v = state.voices.find(x => x.key === state.current);
  $('#ins-cat').textContent = v ? v.category + (v.ai ? ' · AI voice' : '') : 'No voice';
  $('#ins-name').textContent = v?.name || 'Pick a voice';
  $('#ins-desc').textContent = v?.description || 'Choose a voice to start.';
  $('#ai-box').classList.toggle('hidden', !v?.ai);
  $('#delete-voice').classList.toggle('hidden', !v?.user);
  if (!v?.ai) return;
  const s = state.settings, d = state.detail || { pitch: 0, formant: 0 };
  $('#seg-perf').innerHTML = s.profiles.map(m => `<button data-perf="${m.key}" class="${m.key === s.ai_profile ? 'on' : ''}">${m.label}</button>`).join('');
  $('#perf-hint').textContent = s.profiles.find(m => m.key === s.ai_profile)?.hint || '';
  // the profile bounds the latency mode and step count: show what is really used
  const prof = s.profiles.find(m => m.key === s.ai_profile) || {};
  const floor = prof.min_block_ms || 0;
  $('#seg-latency').innerHTML = s.latency_modes.map(m => {
    const used = m.key === s.ai_latency, capped = m.block_ms < floor;
    return `<button data-lat="${m.key}" class="${used ? 'on' : ''}${capped ? ' capped' : ''}" title="${capped ? `${prof.label} uses at least ${floor} ms blocks` : `${m.block_ms} ms blocks`}">${m.label}</button>`;
  }).join('');
  const mode = s.latency_modes.find(m => m.key === s.ai_latency);
  const block = Math.max(mode?.block_ms || 0, floor);
  $('#lat-hint').textContent = mode ? (block > mode.block_ms ? `${block} ms blocks in ${prof.label}` : `${block} ms blocks`) : '';
  setRange('#steps', s.diffusion_steps); stepsLabel();
  setRange('#pitch', d.pitch); setRange('#formant', d.formant);
  toneLabels();
}

function stepsLabel() {
  const s = state.settings, v = +$('#steps').value;
  const max = (s.profiles.find(m => m.key === s.ai_profile) || {}).max_steps;
  $('#steps-val').textContent = max && v > max ? `${max} steps in ${s.profiles.find(m => m.key === s.ai_profile).label}` : `${v} steps`;
}

function setRange(sel, value) { const el = $(sel); el.value = value; paintRange(el); }

function paintRange(el) {
  const min = +el.min, max = +el.max, pct = (+el.value - min) / (max - min) * 100;
  if (el.classList.contains('mid')) { el.style.setProperty('--lo', Math.min(pct, 50) + '%'); el.style.setProperty('--hi', Math.max(pct, 50) + '%'); }
  else el.style.setProperty('--p', pct + '%');
}

function toneLabels() {
  const f = v => (v > 0 ? '+' : '') + (+v).toFixed(1) + ' st';
  $('#pitch-val').textContent = f($('#pitch').value);
  $('#formant-val').textContent = f($('#formant').value);
}

function sendTone(save) {
  api.set_tone(+$('#pitch').value, +$('#formant').value, save);
  if (save && state.detail) { state.detail.pitch = +$('#pitch').value; state.detail.formant = +$('#formant').value; }
}

// ------------------------------------------------------------------ soundboard
function renderSounds(list) {
  const dir = state.settings.soundboard_dir;
  $('#sb-sub').textContent = dir ? `${list.length} sounds from ${dir}` : 'Choose a folder of wav, flac, ogg or mp3 files. They play straight into your mic.';
  $('#pads').innerHTML = list.length ? list.map((s, i) => `
    <button class="pad" data-path="${esc(s.path)}"><small>${String(i + 1).padStart(2, '0')}</small><b>${esc(s.name)}</b></button>`).join('')
    : `<div class="empty">${dir ? 'No sounds in this folder.' : 'No folder chosen yet.'}</div>`;
}

// ------------------------------------------------------------------ settings
async function renderSettings() {
  const s = state.settings, d = await api.devices();
  const opts = (list, cur, extra) => [...extra, ...list.map(n => [n, n])].map(([v, l]) => `<option value="${esc(v)}"${v === cur ? ' selected' : ''}>${esc(l)}</option>`).join('');
  $('#s-input').innerHTML = opts(d.inputs, s.input_device, [['', 'System default']]);
  $('#s-output').innerHTML = opts(d.outputs, s.output_device, [['virtual', 'Virtual microphone (recommended)']]);
  $('#s-monitor').innerHTML = opts(d.outputs, s.monitor_device, [['', 'System default']]);
  for (const k of ['input_gain_db', 'output_gain_db', 'monitor_gain_db']) { setRange(`#s-${k}`, s[k]); gainLabel(k); }
  $('#s-gpu_priority').value = s.gpu_priority;
  for (const k of ['autostart', 'start_minimized', 'close_to_tray']) $(`#s-${k}`).checked = !!s[k];
  $('#s-autostart').disabled = s.packaged;
  $('#cables').innerHTML = d.cables.length
    ? d.cables.map(c => `<div class="item"><i></i><div>${esc(c.label)}<small>Apps pick the mic “${esc(c.capture)}”</small></div></div>`).join('')
    : '<div class="item bad"><i></i>No virtual microphone installed</div>';
  const names = { toggle_voice: 'Voice on / off', toggle_hear_myself: 'Hear myself', toggle_mute: 'Mute mic', stop_sounds: 'Stop sounds' };
  $('#hotkeys').innerHTML = Object.entries(s.hotkeys).map(([k, v]) => `
    <div class="hk"><span>${names[k] || k}</span><input data-hk="${k}" value="${esc(v)}" spellcheck="false" placeholder="none">
    ${s.hotkey_errors[k] ? `<div class="err">${esc(s.hotkey_errors[k])}</div>` : ''}</div>`).join('');
}

function gainLabel(k) { const v = +$(`#s-${k}`).value; $(`#v-${k}`).textContent = (v > 0 ? '+' : '') + v.toFixed(1) + ' dB'; }

function renderAiPack(installed) {
  $('#ai-pack').innerHTML = installed
    ? '<div class="item"><i></i><div>AI voice pack installed<small>Whisper-small, DiT, BigVGAN on ONNX Runtime + DirectML</small></div></div>'
    : '<div class="item bad"><i></i>AI voice pack not installed (820 MB)</div><div class="acts wrap"><button class="btn sm" id="get-pack">Download AI voices</button></div>';
  $('#get-pack')?.addEventListener('click', () => api.download_ai_pack());
}

async function saveSettings() {
  const data = {
    input_device: $('#s-input').value, output_device: $('#s-output').value, monitor_device: $('#s-monitor').value,
    gpu_priority: $('#s-gpu_priority').value,
    input_gain_db: +$('#s-input_gain_db').value, output_gain_db: +$('#s-output_gain_db').value, monitor_gain_db: +$('#s-monitor_gain_db').value,
    autostart: $('#s-autostart').checked, start_minimized: $('#s-start_minimized').checked, close_to_tray: $('#s-close_to_tray').checked,
    hotkeys: Object.fromEntries($$('[data-hk]').map(i => [i.dataset.hk, i.value])),
  };
  const btn = $('#save-settings'); btn.disabled = true;
  state.settings = await api.save_settings(data);
  btn.disabled = false;
  renderSettings();
  toast('Settings saved.');
}

// ------------------------------------------------------------------ new AI voice
function openNew() {
  state.reference = null;
  $('#nv-name').value = '';
  setRefStatus('No recording yet', '');
  $('#m-new').classList.remove('hidden');
  setTimeout(() => $('#nv-name').focus(), 50);
}

function setRefStatus(text, cls) { const el = $('#nv-status'); el.textContent = text; el.className = 'ref-s ' + cls; }

function updateRecording(r) {
  const btn = $('#nv-rec'), ring = $('#nv-ring');
  if (r.left > 0) {
    btn.classList.add('rec'); ring.style.setProperty('--p', (11 - r.left) * 10);
    $('#nv-rec-label').textContent = `Recording… ${r.left}s`;
    setRefStatus('Speak naturally, in the voice you want to clone.', '');
  } else {
    btn.classList.remove('rec'); ring.style.setProperty('--p', 0); $('#nv-rec-label').textContent = 'Record 10 s';
    if (r.path && r.path !== state.reference) { state.reference = r.path; setRefStatus('Recorded 10 seconds', 'ok'); }
    if (r.error) setRefStatus(`Recording failed: ${r.error}`, 'err');
  }
}

async function createVoice() {
  const name = $('#nv-name').value.trim();
  if (!name) return setRefStatus('Give the voice a name.', 'err');
  if (!state.reference) return setRefStatus('Choose a file or record your voice first.', 'err');
  const btn = $('#nv-create'); btn.disabled = true; btn.textContent = 'Creating…';
  const r = await api.create_voice(name, state.reference);
  btn.disabled = false; btn.textContent = 'Create voice';
  if (!r.ok) return setRefStatus(r.error, 'err');
  $('#m-new').classList.add('hidden');
  Object.assign(state, { voices: r.voices, current: r.key, detail: r.detail, filter: 'All' });
  renderTabs(); renderVoices(); renderPanel();
  toast(`Created ${name}. Loading it on the GPU…`);
}

function confirmDialog(title, text) {
  return new Promise(res => {
    $('#c-title').textContent = title; $('#c-text').textContent = text;
    const m = $('#m-confirm'); m.classList.remove('hidden');
    const done = v => { m.classList.add('hidden'); $('#c-ok').onclick = null; m.onclick = null; res(v); };
    $('#c-ok').onclick = () => done(true);
    m.onclick = e => { if (e.target === m || e.target.closest('[data-close]')) done(false); };
  });
}

function toast(text, kind = 'info', ms = 4500) {
  const el = document.createElement('div');
  el.className = `toast ${kind}`; el.textContent = text;
  $('#toasts').appendChild(el);
  setTimeout(() => { el.classList.add('out'); setTimeout(() => el.remove(), 260); }, kind === 'error' ? ms * 2 : ms);
}

// ------------------------------------------------------------------ events
function showView(name) {
  state.view = name;
  $$('.nav-i').forEach(n => n.classList.toggle('on', n.dataset.view === name));
  $$('.view').forEach(v => v.classList.toggle('hidden', v.id !== `view-${name}`));
  $('#search-box').classList.toggle('hidden', name !== 'voices');
  if (name === 'settings') api.settings().then(s => { state.settings = s; renderSettings(); });
}

function wire() {
  $('#power').onclick = () => api.set_toggle('voice_enabled', !state.snap.voice_enabled);
  $('#t-hear').onchange = e => api.set_toggle('hear_myself', e.target.checked);
  $('#t-mute').onchange = e => api.set_toggle('mic_muted', e.target.checked);
  $$('.nav-i').forEach(n => n.onclick = () => showView(n.dataset.view));

  $('#search').oninput = e => { state.query = e.target.value; renderVoices(); };
  $('#chips').onclick = e => {
    const c = e.target.closest('.tab'); if (!c) return;
    state.filter = c.dataset.cat; $$('.tab').forEach(x => x.classList.toggle('on', x === c)); renderVoices();
  };
  $('#voice-grid').onclick = e => { const c = e.target.closest('.v'); if (c) selectVoice(c.dataset.key); };

  $('#seg-perf').onclick = e => {
    const b = e.target.closest('[data-perf]'); if (!b || b.dataset.perf === state.settings.ai_profile) return;
    state.settings.ai_profile = b.dataset.perf; api.set_profile(b.dataset.perf); renderPanel();
  };
  $('#seg-latency').onclick = e => {
    const b = e.target.closest('[data-lat]'); if (!b || b.dataset.lat === state.settings.ai_latency) return;
    state.settings.ai_latency = b.dataset.lat; api.set_latency(b.dataset.lat); renderPanel();
  };
  $('#steps').oninput = e => { paintRange(e.target); stepsLabel(); };
  $('#steps').onchange = e => { state.settings.diffusion_steps = +e.target.value; api.set_steps(+e.target.value); };
  for (const id of ['#pitch', '#formant']) {
    $(id).oninput = e => {
      paintRange(e.target); toneLabels();
      clearTimeout(state.toneTimer); state.toneTimer = setTimeout(() => sendTone(false), 40);
    };
    $(id).onchange = () => sendTone(true);
  }
  $('#tone-reset').onclick = () => { setRange('#pitch', 0); setRange('#formant', 0); toneLabels(); sendTone(true); };
  $('#delete-voice').onclick = async () => {
    const v = state.voices.find(x => x.key === state.current); if (!v) return;
    if (!await confirmDialog(`Delete ${v.name}?`, 'This removes the voice and its reference recording.')) return;
    state.voices = await api.delete_voice(v.key);
    renderTabs(); renderVoices();
  };

  $('#new-voice').onclick = openNew;
  $('#nv-file').onclick = async () => {
    const p = await api.pick_reference();
    if (p) { state.reference = p; setRefStatus(`Using ${p.split(/[\\/]/).pop()}`, 'ok'); }
  };
  $('#nv-rec').onclick = () => api.record();
  $('#nv-create').onclick = createVoice;
  $('#nv-name').onkeydown = e => { if (e.key === 'Enter') createVoice(); };
  $('#m-new').onclick = e => { if (e.target.id === 'm-new' || e.target.closest('[data-close]')) $('#m-new').classList.add('hidden'); };

  $('#banner-btn').onclick = async e => {
    const action = e.target.dataset.action;
    if (action === 'open_settings') return showView('settings');
    const r = await api.banner_action(action);
    if (r === 'store') toast('Install VB-CABLE from the page that just opened, then restart Quévox.', 'info', 9000);
  };
  $('#dl-cancel').onclick = () => api.cancel_download();

  $('#sb-folder').onclick = async () => {
    const sounds = await api.pick_sound_dir();
    state.settings = await api.settings();
    renderSounds(sounds);
  };
  $('#sb-stop').onclick = () => api.stop_sounds();
  $('#pads').onclick = e => {
    const p = e.target.closest('.pad'); if (!p) return;
    api.play(p.dataset.path);
    p.classList.remove('hit'); void p.offsetWidth; p.classList.add('hit');
  };

  $('#save-settings').onclick = saveSettings;
  for (const k of ['input_gain_db', 'output_gain_db', 'monitor_gain_db']) {
    $(`#s-${k}`).oninput = e => { paintRange(e.target); gainLabel(k); api.set_gain(k, +e.target.value); };
  }
  $('#install-cable').onclick = async () => {
    const r = await api.install_cable();
    toast(r === 'store' ? 'Install VB-CABLE from the page that just opened, then restart Quévox.' : 'Installing VB-CABLE: accept the Windows prompt.', 'info', 8000);
  };
  $('#test-cable').onclick = async () => { toast('Testing the virtual microphone…'); toast(await api.test_cable()); };
  $('#copy-diag').onclick = async () => { const p = await api.copy_diagnostics(); toast(p ? `Copied. ${p}` : 'Diagnostics copied to the clipboard.'); };
  $('#open-logs').onclick = () => api.open_logs();
  $$('[data-url]').forEach(el => el.onclick = e => { e.preventDefault(); api.open_url(el.dataset.url); });

  document.addEventListener('keydown', e => {
    if (e.key === 'Escape') $$('.modal').forEach(m => m.classList.add('hidden'));
    if (e.ctrlKey && e.key.toLowerCase() === 'f' && state.view === 'voices') { e.preventDefault(); $('#search').focus(); }
  });
}
