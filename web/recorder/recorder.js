'use strict';
const $ = id => document.getElementById(id);
let snapshot = null;
let selected = new Set();
let rows = [];
let connected = false;
let pending = false;
let socket = null;
let generation = 0;
let revision = 0;
let lastMessage = 0;
const active = () => snapshot && ['recording', 'paused', 'stopping'].includes(snapshot.state);
const editable = () => connected && !pending && snapshot && !active();

function message(id, text) {
  $(id).textContent = text || '';
  $(id).hidden = !text;
}

function controls() {
  const ready = connected && !pending && snapshot;
  $('record').disabled = !ready || !['idle', 'error'].includes(snapshot.state) || !selected.size;
  $('pause').disabled = !ready || !['recording', 'paused'].includes(snapshot.state);
  $('pause').textContent = snapshot?.state === 'paused' ? 'Resume' : 'Pause';
  $('stop').disabled = !ready || !['recording', 'paused', 'error'].includes(snapshot.state);
  $('setup').disabled = !editable();
  $('all').disabled = $('none').disabled = !editable();
  rows.forEach(row => { row.input.disabled = !editable(); });
  $('selected').textContent = `${selected.size} selected`;
  $('connection').textContent = !connected ? 'Disconnected · reconnecting…' : pending ? 'Applying command…' : 'Connected';
}

function buildChannels(count) {
  $('channels').replaceChildren();
  rows = Array.from({length: count}, (_, index) => {
    const channel = index + 1;
    const row = document.createElement('div');
    row.className = 'channel';
    const label = document.createElement('label');
    const input = document.createElement('input');
    input.type = 'checkbox';
    input.addEventListener('change', () => {
      if (input.checked) selected.add(channel); else selected.delete(channel);
      controls();
    });
    label.append(input, `USB ${channel}`);
    const meter = document.createElement('meter');
    meter.min = 0; meter.max = 1; meter.value = 0;
    meter.setAttribute('aria-label', `USB ${channel} level`);
    const clip = document.createElement('span');
    clip.className = 'clip'; clip.textContent = '—';
    row.append(label, meter, clip);
    $('channels').append(row);
    return {input, meter, clip};
  });
}

function render(data) {
  const first = !snapshot;
  const wasActive = active();
  snapshot = data;
  if (rows.length !== data.channel_count) {
    buildChannels(data.channel_count);
    selected = new Set(data.channels);
  }
  if (first || active() || wasActive) {
    selected = new Set(data.channels);
    $('bit-depth').value = String(data.bit_depth);
  }
  rows.forEach((row, index) => {
    row.input.checked = selected.has(index + 1);
  });
  for (const level of data.meters) {
    const row = rows[level.channel - 1];
    if (!row) continue;
    row.meter.value = level.peak;
    row.clip.textContent = level.clip ? 'CLIP' : '—';
    row.clip.classList.toggle('active', level.clip);
    row.clip.setAttribute('aria-label', `USB ${level.channel} ${level.clip ? 'clipping' : 'not clipping'}`);
  }
  $('state').textContent = {idle: 'Ready', recording: 'Recording', paused: 'Paused', stopping: 'Stopping…', error: 'Recorder error'}[data.state] || data.state;
  const seconds = Math.max(0, Math.floor(data.elapsed));
  $('elapsed').textContent = [Math.floor(seconds / 3600), Math.floor(seconds / 60) % 60, seconds % 60].map(n => String(n).padStart(2, '0')).join(':');
  $('take').textContent = data.take || '—';
  $('dropouts').textContent = data.dropouts;
  $('format').textContent = `${data.channel_count} USB channels · ${data.rate} Hz · ${data.bit_depth}-bit`;
  message('backend-error', data.error);
  controls();
}

async function command(action) {
  if (!connected || pending) return;
  if (action === 'stop' && !window.confirm('Stop this take and finish its WAV files?')) return;
  pending = true;
  const version = revision;
  const epoch = generation;
  const payload = action === 'record' ? {channels: [...selected].sort((a, b) => a - b), bit_depth: Number($('bit-depth').value), gig_name: $('gig-name').value} : {};
  message('request-error', '');
  controls();
  try {
    const response = await fetch(`/api/${action}`, {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(payload), signal: AbortSignal.timeout(15000)});
    const data = await response.json();
    if (!response.ok) throw new Error(data.error || `Recorder returned HTTP ${response.status}`);
    // A newer socket snapshot can arrive before this HTTP response.
    if (epoch === generation && version === revision) render(data);
  } catch (error) {
    message('request-error', `${error.message}. Check the shared recorder status before retrying.`);
    if (error.name !== 'Error') socket?.close();
  } finally {
    pending = false;
    controls();
  }
}

async function connect() {
  const epoch = ++generation;
  connected = false;
  controls();
  try {
    const response = await fetch('/api/status', {cache: 'no-store', signal: AbortSignal.timeout(5000)});
    if (!response.ok) throw new Error(`Status unavailable (HTTP ${response.status})`);
    const data = await response.json();
    if (epoch !== generation) return;
    render(data);
    socket = new WebSocket(`${location.protocol === 'https:' ? 'wss:' : 'ws:'}//${location.host}/ws`);
    socket.onmessage = event => {
      if (epoch !== generation) return;
      try {
        const state = JSON.parse(event.data);
        if (state.type !== 'status') return;
        revision++;
        lastMessage = Date.now();
        connected = true;
        render(state);
      } catch {
        message('request-error', 'Invalid recorder status. Reconnecting…');
        socket.close();
      }
    };
    socket.onerror = () => socket.close();
    socket.onclose = () => {
      if (epoch !== generation) return;
      connected = false;
      controls();
      setTimeout(connect, 1000);
    };
    lastMessage = Date.now();
  } catch (error) {
    message('request-error', error.message);
    setTimeout(connect, 1000);
  }
}

$('record').onclick = () => command('record');
$('pause').onclick = () => command(snapshot.state === 'paused' ? 'resume' : 'pause');
$('stop').onclick = () => command('stop');
for (const [id, include] of [['all', true], ['none', false]]) {
  $(id).onclick = () => {
    if (!editable()) return;
    selected = new Set(include ? rows.map((_, i) => i + 1) : []);
    rows.forEach(row => { row.input.checked = include; });
    controls();
  };
}
setInterval(() => {
  if (socket && Date.now() - lastMessage > 4000) {
    connected = false;
    controls();
    socket.close();
  }
}, 1000);
connect();
