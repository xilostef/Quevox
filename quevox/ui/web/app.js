// Quévox front-end. Talks to Python through window.pywebview.api (see quevox/ui/app.py).
const $ = s => document.querySelector(s);
const $$ = s => [...document.querySelectorAll(s)];
const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
let api = null;

const state = {
  voices: [], settings: {}, current: null, detail: null, filter: 'All', query: '',
  snap: {}, peaks: { in: -120, out: -120 }, toneTimer: null, reference: null, view: 'voices',
};
// Hue per category, so every card has its own colour.
const HUE = { 'My voices': 300, AI: 250, Pitch: 160, Gender: 330, Monster: 0, Robot: 195, Space: 225, Device: 35, Fun: 50, Music: 280, FX: 270, Utility: 210 };
const hue = v => HUE[v?.category] ?? 200;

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
  renderChips(); renderVoices(); renderInspector(); renderSounds(d.sounds); renderSettings(); renderAiPack(d.ai_pack);
  if (['soundboard', 'settings'].includes(location.hash.slice(1))) showView(location.hash.slice(1));
  if (d.first_run_cable) toast('Welcome to Quévox! Set up the virtual microphone so apps can hear your new voice.', 'info', 9000);
  loop();
}

// ------------------------------------------------------------------ polling
async function loop() {
  try { applySnap(await api.poll()); } catch (e) { /* window closing */ }
  setTimeout(loop, 80);
}

function db2pct(db) { return Math.max(0, Math.min(100, (db + 60) / 60 * 100)); }

function applySnap(s) {
  const prev = state.snap; state.snap = s;
  // power + toggles
  const p = $('#power'); p.classList.toggle('on', s.voice_enabled); p.setAttribute('aria-pressed', s.voice_enabled);
  $('#power-state').textContent = s.voice_enabled ? 'On' : 'Off';
  $('#t-hear').checked = s.hear_myself; $('#t-mute').checked = s.mic_muted;
  // meters with peak hold
  for (const [k, db] of [['in', s.input_db], ['out', s.output_db]]) {
    state.peaks[k] = Math.max(db, state.peaks[k] - 1.2);
    const f = $(`#m-${k}`); f.style.width = db2pct(db) + '%'; f.classList.toggle('hot', db > -3);
    $(`#p-${k}`).style.left = `calc(${db2pct(state.peaks[k])}% - 2px)`;
  }
  // latency / engine
  $('#lat-ms').textContent = s.latency_ms == null ? '—' : s.latency_ms;
  $('#lat-engine').textContent = s.engine || (s.running ? '' : 'Audio stopped');
  $('#lat-note').textContent = s.tuned_note || '';
  const pill = $('#lat-pill');
  pill.classList.toggle('warn', !s.running);
  $('#lat-pill-text').textContent = !s.running ? 'Audio stopped' : s.latency_ms == null ? 'Live' : `Live · ${s.latency_ms} ms`;
  $('#route-mic').textContent = s.output?.app_mic || s.output?.device || 'No virtual microphone';
  $('#status').textContent = s.status || '';
  $('#status-dot').classList.toggle('off', !s.running);
  // current voice changed from Python (hotkey, fallback to Clean)
  if (s.current !== state.current) { state.current = s.current; markActive(); refreshDetail(); }
  // loading
  $('#loading').classList.toggle('hidden', !s.loading);
  $('#loading-name').textContent = s.loading ? `Loading ${s.loading}` : '';
  // banner
  const b = s.banner; $('#banner').classList.toggle('hidden', !b);
  if (b && JSON.stringify(b) !== JSON.stringify(prev.banner)) {
    $('#banner-text').textContent = b.text; $('#banner-btn').textContent = b.label; $('#banner-btn').dataset.action = b.action;
  }
  // download
  const dl = s.download; $('#dlbar').classList.toggle('hidden', !dl);
  if (dl) {
    const pct = dl.total ? dl.done / dl.total * 100 : 0;
    $('#dl-fill').style.width = pct + '%';
    $('#dl-text').textContent = `${(dl.done / 1e6).toFixed(0)} / ${(dl.total / 1e6).toFixed(0)} MB`;
  }
  if (prev.download && !dl) refreshVoices();
  // recording
  if (s.recording) updateRecording(s.recording);
  for (const t of s.toasts || []) toast(t.text, t.kind);
}

// ------------------------------------------------------------------ voices
function filtered() {
  const q = state.query.trim().toLowerCase();
  return state.voices.filter(v => (state.filter === 'All' || v.category === state.filter) &&
    (!q || `${v.name} ${v.description} ${v.category}`.toLowerCase().includes(q)));
}

function renderChips() {
  const counts = {};
  state.voices.forEach(v => counts[v.category] = (counts[v.category] || 0) + 1);
  const cats = ['All', ...Object.keys(counts)];
  if (!cats.includes(state.filter)) state.filter = 'All';
  $('#chips').innerHTML = cats.map(c => `<button class="chip${c === state.filter ? ' active' : ''}" data-cat="${esc(c)}">${esc(c)}<span class="n">${c === 'All' ? state.voices.length : counts[c]}</span></button>`).join('');
  $('#voices-sub').textContent = `${state.voices.length} voices, switched live while you talk`;
}

function renderVoices() {
  const list = filtered();
  $('#voice-grid').innerHTML = list.length ? list.map((v, i) => `
    <button class="card-v${v.key === state.current ? ' active' : ''}" data-key="${esc(v.key)}" style="--h:${hue(v)};animation-delay:${Math.min(i, 24) * 18}ms" title="${esc(v.description)}">
      <span class="badges">${v.needs_download ? '<span class="badge dl">GET</span>' : ''}${v.ai ? '<span class="badge ai">AI</span>' : ''}</span>
      <span class="vi">${svg(v.icon, 22)}</span>
      <span><span class="vn">${esc(v.name)}</span><br><span class="vc">${esc(v.category)}</span></span>
      <span class="live"><i></i><i></i><i></i><i></i></span>
    </button>`).join('')
    : `<div class="empty">No voice matches “${esc(state.query)}”.</div>`;
}

function markActive() {
  $$('.card-v').forEach(c => c.classList.toggle('active', c.dataset.key === state.current));
}

async function selectVoice(key) {
  state.current = key; markActive();
  state.detail = await api.select_voice(key);
  renderInspector();
}

async function refreshDetail() {
  state.detail = state.current ? await api.detail(state.current) : null;
  renderInspector();
}

async function refreshVoices() {
  state.voices = await api.voices();
  renderChips(); renderVoices();
}

function renderInspector() {
  const v = state.voices.find(x => x.key === state.current);
  const ic = $('#ins-icon'); ic.style.setProperty('--h', hue(v)); ic.innerHTML = svg(v?.icon || 'wave', 28);
  $('#ins-cat').textContent = v ? v.category + (v.ai ? ' · AI voice' : '') : 'No voice';
  $('#ins-name').textContent = v?.name || 'Pick a voice';
  $('#ins-desc').textContent = v?.description || 'Choose a voice from the grid to start.';
  $('#ai-box').classList.toggle('hidden', !v?.ai);
  $('#delete-voice').classList.toggle('hidden', !v?.user);
  if (!v?.ai) return;
  const s = state.settings, d = state.detail || { pitch: 0, formant: 0 };
  $('#seg-latency').innerHTML = s.latency_modes.map(m => `<button data-lat="${m.key}" class="${m.key === s.ai_latency ? 'active' : ''}" title="${m.block_ms} ms blocks">${m.label}</button>`).join('');
  const mode = s.latency_modes.find(m => m.key === s.ai_latency);
  $('#lat-hint').textContent = mode ? `${mode.block_ms} ms blocks` : '';
  setRange('#steps', s.diffusion_steps); $('#steps-val').textContent = `${s.diffusion_steps} steps`;
  setRange('#pitch', d.pitch); setRange('#formant', d.formant);
  toneLabels();
}

function setRange(sel, value) {
  const el = $(sel); el.value = value; paintRange(el);
}

function paintRange(el) {
  const min = +el.min, max = +el.max, v = +el.value, pct = (v - min) / (max - min) * 100;
  if (el.classList.contains('center')) {
    el.style.setProperty('--lo', Math.min(pct, 50) + '%'); el.style.setProperty('--hi', Math.max(pct, 50) + '%');
  } else el.style.setProperty('--p', pct + '%');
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
  const pads = $('#pads');
  const dir = state.settings.soundboard_dir;
  $('#sb-sub').textContent = dir ? `${list.length} sounds from ${dir}` : 'Pick a folder of sounds (wav, flac, ogg, mp3). They mix straight into your mic.';
  pads.innerHTML = list.length ? list.map((s, i) => `
    <button class="pad" data-path="${esc(s.path)}" style="--h:${(i * 47) % 360};animation-delay:${Math.min(i, 30) * 15}ms">
      <span class="pi">${svg('play', 14)}</span><b>${esc(s.name)}</b></button>`).join('')
    : `<div class="empty">${dir ? 'No sounds in this folder.' : 'No folder chosen yet.'}</div>`;
}

// ------------------------------------------------------------------ settings
async function renderSettings() {
  const s = state.settings, d = await api.devices();
  const opts = (list, cur, extra) => [...extra, ...list].map(([v, l]) => `<option value="${esc(v)}"${v === cur ? ' selected' : ''}>${esc(l)}</option>`).join('');
  const pair = l => l.map(n => [n, n]);
  $('#s-input').innerHTML = opts(pair(d.inputs), s.input_device, [['', 'System default']]);
  $('#s-output').innerHTML = opts(pair(d.outputs), s.output_device, [['virtual', 'virtual (recommended)']]);
  $('#s-monitor').innerHTML = opts(pair(d.outputs), s.monitor_device, [['', 'System default']]);
  for (const k of ['input_gain_db', 'output_gain_db', 'monitor_gain_db']) { setRange(`#s-${k}`, s[k]); gainLabel(k); }
  $('#s-gpu_priority').value = s.gpu_priority;
  for (const k of ['autostart', 'start_minimized', 'close_to_tray']) $(`#s-${k}`).checked = !!s[k];
  $('#s-autostart').disabled = s.packaged;
  $('#cables').innerHTML = d.cables.length
    ? d.cables.map(c => `<div class="cable-row"><span class="dot"></span><div><b>${esc(c.label)}</b><br><small>Apps pick the mic “${esc(c.capture)}”</small></div></div>`).join('')
    : '<div class="cable-row" style="color:var(--warn)">No virtual microphone installed.</div>';
  const names = { toggle_voice: 'Voice changer on/off', toggle_hear_myself: 'Hear myself', toggle_mute: 'Mute mic', stop_sounds: 'Stop sounds' };
  $('#hotkeys').innerHTML = Object.entries(s.hotkeys).map(([k, v]) => `
    <div class="hk"><span>${names[k] || k}</span><input data-hk="${k}" value="${esc(v)}" spellcheck="false" placeholder="none">
    ${s.hotkey_errors[k] ? `<div class="err">${esc(s.hotkey_errors[k])}</div>` : ''}</div>`).join('');
}

function gainLabel(k) {
  const v = +$(`#s-${k}`).value; $(`#v-${k}`).textContent = (v > 0 ? '+' : '') + v.toFixed(1) + ' dB';
}

function renderAiPack(installed) {
  $('#ai-pack').innerHTML = installed
    ? '<div class="cable-row"><span class="dot"></span><div><b>AI voice pack installed</b><br><small>Whisper-small + BigVGAN, ONNX/DirectML</small></div></div>'
    : '<div class="cable-row" style="color:var(--warn)">AI voice pack not installed (about 1 GB).</div><button class="btn small" id="get-pack"><span data-icon="download"></span>Download AI voices</button>';
  icon($('#ai-pack'));
  $('#get-pack')?.addEventListener('click', () => api.download_ai_pack());
  const facts = [['Engine', 'Express'], ['GPU', 'DirectML']];
  $('#engine-facts').innerHTML = facts.map(([k, v]) => `<div class="fact"><small>${k}</small><b>${v}</b></div>`).join('');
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

function setRefStatus(text, cls) { const el = $('#nv-status'); el.textContent = text; el.className = 'ref-status ' + cls; }

function updateRecording(r) {
  const btn = $('#nv-rec'), ring = $('#nv-ring');
  if (r.left > 0) {
    btn.classList.add('rec'); ring.style.setProperty('--p', (10 - r.left + 1) * 10);
    $('#nv-rec-label').textContent = `Recording… ${r.left}s`;
    setRefStatus('Speak naturally, in the voice you want to clone.', '');
  } else {
    btn.classList.remove('rec'); ring.style.setProperty('--p', 0); $('#nv-rec-label').textContent = 'Record 10 s';
    if (r.path && r.path !== state.reference) { state.reference = r.path; setRefStatus('Recorded 10 seconds ✓', 'ok'); }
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
  renderChips(); renderVoices(); renderInspector();
  toast(`Created “${name}”. Loading it on the GPU…`);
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

// ------------------------------------------------------------------ toasts
function toast(text, kind = 'info', ms = 4500) {
  const el = document.createElement('div');
  el.className = `toast ${kind}`; el.textContent = text;
  $('#toasts').appendChild(el);
  setTimeout(() => { el.classList.add('out'); setTimeout(() => el.remove(), 320); }, kind === 'error' ? ms * 2 : ms);
}

// ------------------------------------------------------------------ events
function showView(name) {
  state.view = name;
  $$('.nav-item').forEach(n => n.classList.toggle('active', n.dataset.view === name));
  $$('.view').forEach(v => v.classList.toggle('hidden', v.id !== `view-${name}`));
  if (name === 'settings') api.settings().then(s => { state.settings = s; renderSettings(); });
}

function wire() {
  $('#power').onclick = () => api.set_toggle('voice_enabled', !state.snap.voice_enabled);
  $('#t-hear').onchange = e => api.set_toggle('hear_myself', e.target.checked);
  $('#t-mute').onchange = e => api.set_toggle('mic_muted', e.target.checked);
  $$('.nav-item').forEach(n => n.onclick = () => showView(n.dataset.view));

  $('#search').oninput = e => { state.query = e.target.value; renderVoices(); };
  $('#chips').onclick = e => {
    const c = e.target.closest('.chip'); if (!c) return;
    state.filter = c.dataset.cat; $$('.chip').forEach(x => x.classList.toggle('active', x === c)); renderVoices();
  };
  $('#voice-grid').onclick = e => { const c = e.target.closest('.card-v'); if (c) selectVoice(c.dataset.key); };

  $('#seg-latency').onclick = e => {
    const b = e.target.closest('[data-lat]'); if (!b) return;
    state.settings.ai_latency = b.dataset.lat; api.set_latency(b.dataset.lat); renderInspector();
  };
  $('#steps').oninput = e => { paintRange(e.target); $('#steps-val').textContent = `${e.target.value} steps`; };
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
    if (!await confirmDialog(`Delete “${v.name}”?`, 'This removes the voice and its reference recording.')) return;
    state.voices = await api.delete_voice(v.key);
    renderChips(); renderVoices();
  };

  $('#new-voice').onclick = openNew;
  $('#nv-file').onclick = async () => {
    const p = await api.pick_reference();
    if (p) { state.reference = p; setRefStatus(`Using ${p.split(/[\\/]/).pop()} ✓`, 'ok'); }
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
    if (e.ctrlKey && e.key === 'f' && state.view === 'voices') { e.preventDefault(); $('#search').focus(); }
  });
}
