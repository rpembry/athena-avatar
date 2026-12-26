// The gateway authenticates each request. The studio checks that the
// injected account key matches the scope on every asset and socket.
const studioScope = document.querySelector('meta[name="studio-scope"]').content;
const studioMode = document.querySelector('meta[name="studio-mode"]').content;
const demoMode = studioMode === 'demo';
const studioAdmin = !demoMode && document.querySelector('meta[name="studio-admin"]')?.content === 'yes';
if (!/^[A-Za-z0-9_-]+$/.test(studioScope) || !['owner', 'user', 'demo'].includes(studioMode)) throw Error('Invalid studio scope');
const studioPrefix = '/s/' + studioScope + '/';
function studioPath(path) {
  const relative = path.startsWith(studioPrefix) ? path.slice(studioPrefix.length) : path.replace(/^\//, '');
  const url = new URL(studioPrefix + relative, location.origin);
  if (!url.pathname.startsWith(studioPrefix)) throw Error('Outside the current studio.');
  return url.pathname + url.search;
}
// Store opaque selections only. Demo never reads or writes browser storage.
// Only the original account can inherit preferences from the single-user app.
const studioPrefs = {
  getItem(key) {
    if (demoMode) return null;
    const stored = localStorage.getItem(studioScope + '.' + key);
    if (stored !== null || studioMode !== 'owner') return stored;
    const old = localStorage.getItem(key);
    if (!/^(?:[a-f0-9]{32}|avatar|worker|host)$/.test(old || '')) return null;
    this.setItem(key, old);
    return old;
  },
  setItem(key, value) {
    if (!demoMode) localStorage.setItem(studioScope + '.' + key, value);
  },
  removeItem(key) {
    // An explicit clear must not bring back a previous single-user selection.
    if (!demoMode) localStorage.setItem(studioScope + '.' + key, '');
  }
};

(() => {
  'use strict';

  const providers = { openai: 'OpenAI API', codex: 'Codex', worker: 'Worker' };
  const routes = { speech: 'Personality & replies', style: 'Self-modification', vision: 'Photo analysis' };
  const defaults = { speech: 'realtime', style: 'realtime', vision: 'manual' };
  const labels = { realtime: 'OpenAI Realtime', manual: 'Off' };
  const byId = id => document.getElementById('ap-' + id);
  const toggles = ['changes', 'manage', 'memory', 'auto'];

  async function request(path, body) {
    const res = await fetch(studioPath(path), {
      cache: 'no-store',
      ...(body === undefined ? {} : {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(body)
      })
    });
    const data = await res.json().catch(() => null);
    if (!res.ok || !data || data.ok === false)
      throw new Error(data?.error || 'Could not reach Avatar. Please try again.');
    return data;
  }

  const routeFields = Object.entries(routes).map(([key, title]) => `
    <div class="ap-route">
      <label for="ap-${key}">${title}</label>
      <select id="ap-${key}" aria-label="${title} provider"></select>
      <select id="ap-${key}-model" aria-label="${title} model"></select>
    </div>`).join('');

  const voiceDefaults = {voice1:'cedar', voice2:'marin'};
  const voiceChoices = ['alloy','ash','ballad','coral','echo','sage','shimmer','verse','marin','cedar'];
  const voiceOptions = voiceChoices.map(v => '<option value="'+v+'">'+v[0].toUpperCase()+v.slice(1)+'</option>').join('');
  function showVoices(settings){
    for (const key in voiceDefaults) byId(key).value = settings[key] || voiceDefaults[key];
  }
  const settingsBody = `
    <label id="ap-character" class="ap-label" for="ap-personality">Personality</label>
    <textarea id="ap-personality" rows="2" maxlength="1200" placeholder="How should this character sound and behave?"></textarea>
    <p>These settings control the main avatar and portrait guests. Edit other personalities and memory sharing in My avatars. Model choices apply across this account.</p>
    <div class="ap-section">
      <div class="ap-model-heading">
        <h3>Models</h3>
        <button type="button" id="ap-reset-models" title="Restore Realtime, Cedar and Marin. Turn off photo analysis.">Reset Models</button>
      </div>
      <p id="ap-model-status" role="status"></p>
      ${routeFields}
      <p id="ap-availability" role="status"></p>
      <div class="ap-section">
        <h3>Full-body voices</h3>
        <div class="fullVoices">
          <label>Model 1 voice<select id="ap-voice1">${voiceOptions}</select></label>
          <label>Model 2 voice<select id="ap-voice2">${voiceOptions}</select></label>
        </div>
        <p>The regular studio keeps its own configured voice. A saved avatar uses its own voice in either slot. Preview replays your installed sample.</p>
      </div>
      <p>Live voices use OpenAI Realtime, which may receive microphone audio. English voice commands are checked locally before routing. Worker uses the configured inference endpoint. Codex and OpenAI use the cloud.</p>
      <p>Conversation models receive selected photo details, saved outfit and scene descriptions, and enabled memories. Photo analysis needs separate approval.</p>
      <label class="ap-toggle"><input type="checkbox" id="ap-auto" aria-describedby="ap-privacy"> Analyze new photos automatically</label>
      <p id="ap-privacy"></p>
    </div>
    <div class="ap-section">
      <h3>Allow the main avatar and portrait guests to</h3>
      <label class="ap-toggle"><input type="checkbox" id="ap-changes"> Change their look and surroundings</label>
      <label class="ap-toggle"><input type="checkbox" id="ap-manage"> Rename, file and describe the selected photo</label>
      <label class="ap-toggle"><input type="checkbox" id="ap-memory"> Use memories and save notes and artifacts</label>
    </div>
    <div class="ap-section">
      <h3>Estimated costs</h3>
      <div class="ap-cost"><span>Advisors &amp; photo analysis</span><span id="ap-cost"></span></div>
      <div class="ap-cost"><span>Outfits, scenes and appearances</span><span id="ap-design"></span></div>
      <p>Known charges in USD. Voice usage is tracked separately. Unpriced requests are excluded.</p>
    </div>`;

  const journalBody = `
    <label class="ap-label" for="ap-text">memories.md</label>
    <p id="ap-memory-note"></p>
    <textarea id="ap-text" rows="12" maxlength="200000" spellcheck="true"></textarea>
    <div class="ap-section"><h3>Saved artifacts for this account</h3><div id="ap-files"></div></div>`;

  // Each opening owns its requests so late results cannot overwrite a new draft.
  function dialog(id, title, body, load, save) {
    const el = document.createElement('dialog');
    el.className = 'ap-dialog';
    el.setAttribute('aria-labelledby', 'ap-' + id + '-title');
    el.innerHTML = `
      <form>
        <div class="ap-top">
          <h2 id="ap-${id}-title">${title}</h2>
          <button type="button" class="ap-close" aria-label="Close ${title}">×</button>
        </div>
        <div class="ap-scroll"><fieldset disabled>${body}</fieldset></div>
        <div class="ap-bottom">
          <p role="status" aria-live="polite"></p>
          <button type="submit" class="ap-save" disabled>Save ${title.toLowerCase()}</button>
        </div>
      </form>`;
    document.body.append(el);
    const form = el.querySelector('form');
    const fields = el.querySelector('fieldset');
    const status = el.querySelector('.ap-bottom p');
    const submit = el.querySelector('.ap-save');
    const close = el.querySelector('.ap-close');
    let version = 0, dirty = false, saving = false;

    function dismiss(event) {
      event.preventDefault();
      if (!saving && (!dirty || confirm('Discard unsaved edits?'))) el.close();
    }
    close.onclick = el.oncancel = dismiss;
    form.oninput = form.onchange = event => {
      dirty = true;
      if (event.target.closest('.ap-route')) byId('model-status').textContent = '';
    };
    function busy(value) {
      fields.disabled = close.disabled = saving = submit.disabled = value;
    }
    const reset = el.querySelector('#ap-reset-models');
    if (reset) reset.onclick = async () => {
      if (saving || fields.disabled) return;
      busy(true);
      status.textContent = '';
      const result = byId('model-status');
      result.textContent = 'Resetting models…';
      try {
        await resetModels();
        dirty = byId('personality').value !== api.settings.personality ||
          toggles.some(key => byId(key).checked !== api.settings[key]);
        result.textContent = 'Models reset. Replies and changes use Realtime, photo analysis is off, and full-body voices are Cedar and Marin.' +
          (dirty ? ' Other edits are still unsaved.' : '');
      } catch (error) {
        result.textContent = error.message;
      } finally {
        busy(false);
        reset.focus({ preventScroll: true });
      }
    };
    form.onsubmit = async event => {
      event.preventDefault();
      if (saving || fields.disabled) return;
      busy(true);
      status.textContent = 'Saving…';
      try {
        await save();
        dirty = false;
        el.close();
      } catch (error) {
        status.textContent = error.message;
      } finally {
        busy(false);
      }
    };

    const opener = document.getElementById(id);
    opener.setAttribute('aria-haspopup', 'dialog');
    opener.onclick = async () => {
      if (el.open) return;
      const current = ++version;
      const active = () => el.open && version === current;
      dirty = false;
      fields.hidden = fields.disabled = submit.disabled = true;
      status.textContent = 'Loading…';
      el.showModal();
      try {
        await load(active);
        if (!active()) return;
        fields.hidden = fields.disabled = submit.disabled = false;
        el.querySelector('.ap-scroll').scrollTop = 0;
        status.textContent = '';
      } catch (error) {
        if (active()) status.textContent = error.message;
      }
    };
  }

  function value(key) {
    const provider = byId(key).value;
    return provider === defaults[key] ? provider : provider + ':' + byId(key + '-model').value;
  }

  function privacy(reset) {
    const provider = byId('vision').value;
    const auto = byId('auto');
    auto.disabled = provider === 'manual';
    if (reset) {
      autoConsent = '';
      auto.checked = auto.disabled && autoDraft;
    }
    const msg = byId('privacy');
    if (auto.disabled) {
      msg.textContent = auto.checked
        ? 'Automatic analysis is paused. Choose a model and opt in again to resume.'
        : 'No photo analysis. Choose a provider to opt in for a single photo or all new uploads.';
    } else {
      const where = provider === 'worker' ? 'the configured worker' : providers[provider] + ' in the cloud';
      msg.textContent = auto.checked
        ? 'Saving allows Avatar to send a resized copy of every new photo to ' + where + ' and update its details. Charges may apply.'
        : 'Only photos you explicitly approve for analysis go to ' + where + ' as resized copies. Charges may apply.';
    }
    msg.classList.toggle('ap-warning', auto.checked && !auto.disabled);
  }

  function bindRoute(key, selected, models) {
    const provider = byId(key), model = byId(key + '-model');
    const [saved, ...parts] = selected.split(':');
    const savedId = parts.join(':');
    const base = defaults[key];
    provider.replaceChildren(new Option(labels[base], base));
    for (const [id, label] of Object.entries(providers)) {
      const option = new Option(label, id);
      option.disabled = !models[id]?.length && saved !== id;
      provider.add(option);
    }
    provider.value = saved;
    function refresh() {
      const id = provider.value;
      model.replaceChildren();
      model.disabled = id === base;
      if (model.disabled) {
        model.add(new Option(id === 'manual' ? 'No analysis' : 'gpt-realtime-2.1', ''));
        return;
      }
      const choices = models[id] || [];
      for (const name of choices) model.add(new Option(name, name));
      if (saved === id) {
        if (!choices.includes(savedId)) model.add(new Option(savedId + ' (unavailable)', savedId));
        model.value = savedId;
      }
    }
    refresh();
    provider.onchange = () => { refresh(); if (key === 'vision') privacy(true); };
    if (key === 'vision') model.onchange = () => privacy(true);
  }

  async function costs(path, id, active) {
    byId(id).textContent = '…';
    try {
      const data = await request(path);
      if (!active()) return;
      if (data.unavailable || !Number.isFinite(data.usd)) throw new Error();
      const lines = ['$' + data.usd.toFixed(4)];
      if (data.unknown) lines.push(data.unknown + ' unpriced');
      if (data.pending) lines.push(data.pending + ' pending');
      byId(id).textContent = lines.join(' · ');
    } catch {
      if (active()) byId(id).textContent = 'Unavailable';
    }
  }

  const activeProfile = () => {
    if (window.personas?.active()) return 'avatar';
    const current = window.studio?.context('sample');
    return current?.character || current?.profile || 'avatar';
  };
  let editingProfile, availableModels, autoConsent, autoDraft;
  async function loadSettings(active) {
    const profile = activeProfile();
    costs('/api/cost', 'cost', active);
    costs('/design/totals', 'design', active);
    const [settings, models] = await Promise.all([
      request('/api/settings?profile=' + encodeURIComponent(profile)), request('/api/models').catch(() => ({}))
    ]);
    if (!active()) return;
    editingProfile = profile;
    availableModels = models;
    autoConsent = '';
    autoDraft = settings.auto;
    byId('model-status').textContent = '';
    byId('character').textContent = profile === 'avatar' ? 'Avatar’s personality' : 'Personality for this portrait';
    api.settings = settings;
    byId('personality').value = settings.personality;
    for (const key of toggles) byId(key).checked = settings[key];
    showVoices(settings);
    for (const key in routes) bindRoute(key, settings[key], models);
    const missing = Object.keys(providers).filter(key => !models[key]?.length);
    byId('availability').textContent = missing.length
      ? 'Unavailable now · ' + missing.map(key => providers[key]).join(', ') : '';
    byId('auto').onchange = () => {
      autoDraft = byId('auto').checked;
      autoConsent = autoDraft ? value('vision') : '';
      privacy(false);
    };
    privacy(false);
  }

  function checkedProfile() {
    const profile = activeProfile();
    if (profile !== editingProfile) throw new Error('The character changed. Reopen Settings before saving.');
    return profile;
  }

  function publish(settings) {
    api.settings = settings;
    window.dispatchEvent(new CustomEvent('avatar-settings', { detail: settings }));
  }

  async function resetModels() {
    const settings = await request('/api/settings', { profile: checkedProfile(), reset_models: true });
    showVoices(settings);
    for (const key in routes) bindRoute(key, settings[key], availableModels);
    privacy(true);
    publish(settings);
  }

  async function saveSettings() {
    const patch = { profile: checkedProfile(), personality: byId('personality').value };
    for (const key of toggles) patch[key] = byId(key).checked;
    for (const key in routes) patch[key] = value(key);
    for (const key in voiceDefaults) patch[key] = byId(key).value;
    if (patch.auto && patch.vision !== 'manual' && patch.vision === autoConsent) patch.confirm_auto = autoConsent;
    publish(await request('/api/settings', patch));
  }

  let revision, journalPath, journalId, journalEpoch;
  async function loadJournal(active) {
    const id = window.personas?.active() || 'main';
    const path = '/api/vault?persona=' + encodeURIComponent(id);
    const data = await request(path);
    if (!active()) return;
    if (id !== (window.personas?.active() || 'main') || (data.persona && data.persona !== id))
      throw Error('The active avatar changed. Reopen Memories.');
    journalId = id;
    journalPath = path;
    journalEpoch = data.generation;
    revision = data.version;
    byId('text').value = data.text;
    const owner = window.personas?.current()?.name || 'Main avatar';
    byId('memory-note').textContent = (data.scope === 'shared'
      ? 'Shared with your avatars in this account. '
      : 'Individual memories · ' + owner + '. ') + ((data.memory ?? api.settings.memory)
      ? 'The last 1,500 characters can be used in conversation. Keep sensitive details out.'
      : 'Memory is paused for this avatar. You can still edit this file.');
    const files = byId('files');
    files.replaceChildren();
    for (const item of data.files) {
      if (!item.url.startsWith('/vault/files/')) continue;
      const link = document.createElement('a'), size = document.createElement('small');
      link.href = studioPath(item.url);
      link.target = '_blank';
      link.rel = 'noopener noreferrer';
      link.textContent = item.name;
      size.textContent = Math.max(1, Math.ceil(item.bytes / 1024)) + ' KB';
      link.append(size);
      files.append(link);
    }
    if (!files.childElementCount) files.textContent = 'Ask the avatar to save a written response. It will appear here.';
  }

  async function saveJournal() {
    if (journalId !== (window.personas?.active() || 'main')) throw Error('The active avatar changed. Reopen Memories.');
    await request(journalPath, { version: revision, generation: journalEpoch, text: byId('text').value });
  }

  const api = window.preferences = {
    settings: { vision: 'manual', auto: false },
    voices: voiceChoices,
    clearJournal() {
      journalId = journalPath = revision = journalEpoch = null;
      const text = byId('text');
      if (!text) return;
      text.closest('dialog').close();
      text.value = '';
      byId('files').replaceChildren();
      byId('memory-note').textContent = '';
    },
    async init() {
      dialog('preferences', 'Settings', settingsBody, loadSettings, saveSettings);
      dialog('journal', 'Memories', journalBody, loadJournal, saveJournal);
      api.settings = await request('/api/settings');
      return api.settings;
    }
  };
})();
