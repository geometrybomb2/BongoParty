"use strict";
const byId = id => document.getElementById(id);
const room = byId("room");
const editor = byId("editor");
const settings = byId("settings");
const canvas = byId("canvas");
const roomPet = byId("room-pet");
const saveStatus = byId("save-status");
const editable = ["nick", "mode", "model", "address", "code"];
let state = null;
let pending = false;
let layers = [];
let loadingLayers = false;
let editorKey = "";
let previewKey = "";
let previewTimer;
let pointerUntil = 0;
let pressUntil = 0;
let preferencesTimer;
const savedPreviews = new Map();

async function api(action, extra = {}) {
  const response = await fetch("api", {
    method: "POST",
    headers: {"Content-Type": "application/json"},
    body: JSON.stringify({action, ...extra})
  });
  const result = await response.json();
  if (result.error) throw new Error(result.error);
  return result;
}

function updateOptions(select, values) {
  if (JSON.stringify([...select.options].map(o => o.value)) === JSON.stringify(values)) return;
  const previous = select.value;
  select.replaceChildren(...values.map(value => new Option(value, value)));
  if (values.includes(previous)) select.value = previous;
}

function applyState(data, reset = false) {
  const first = state === null;
  const transition = !first && state.busy !== data.busy;
  state = data;
  byId("autostart").checked = !!data.autostart;
  byId("update-status").textContent = data.updateStatus || "";
  const showUpdate = !!(data.updateAvailable || data.updateDownloading);
  const updateActionLabel = data.updateDownloading ? "Обновление…" : (data.canAutoUpdate ? "Обновить" : "Скачать обновление");
  byId("update-link").hidden = !showUpdate;
  byId("update-link").disabled = !!data.updateDownloading;
  byId("update-link").textContent = updateActionLabel;
  byId("check-update").disabled = !!data.updateDownloading;
  byId("update-banner").hidden = !showUpdate;
  if (showUpdate) {
    byId("update-banner-title").textContent = data.updateVersion ? `Доступна новая версия ${data.updateVersion}` : "Доступно обновление";
    byId("update-notes").textContent = data.updateNotes || "Улучшения, исправления и новые возможности.";
    byId("update-banner-status").textContent = data.updateDownloading ? (data.updateStatus || "Загрузка…") : "";
    byId("update-banner-btn").disabled = !!data.updateDownloading;
    byId("update-banner-btn").textContent = updateActionLabel;
  }
  window.renderSettingsBubblePresets?.(data);
  byId("bubble-custom").hidden = !data.hasCustomBubble;
  for (const id of ["model", "editor-model"]) updateOptions(byId(id), data.models);
  updateOptions(byId("mode"), data.modes);
  if (first || reset || transition) {
    for (const key of editable) byId(key).value = data[key];
    byId("editor-model").value = data.model;
  } else if (data.connected) {
    byId("code").value = data.code;
    if (data.mode === data.modes[1]) byId("address").value = data.address;
  }
  for (const id of [...editable, "host", "join", "pick", "editor-tab"]) byId(id).disabled = data.busy || pending;
  for (const id of ["host", "join"]) byId(id).disabled ||= !data.models.length;
  for (const id of ["pet-folder", "editor-model-folder"]) {
    const btn = byId(id);
    if (btn) btn.disabled = !data.models.length;
  }
  if (data.connected && data.mode === data.modes[1]) byId("address").disabled = false;
  byId("invite").hidden = !data.connected;
  byId("leave").hidden = !data.busy;
  byId("resume").hidden = true;
  byId("connection").classList.toggle("active", data.connected);
  byId("connection").lastElementChild.textContent = data.connected ? `В комнате · ${data.count} из ${data.maxPlayers}` : "Вне комнаты";
  if (byId("status").textContent !== data.status) byId("status").textContent = data.status;
  for (const [id, value] of [['visible', data.visible !== false], ['game', !!data.gameMode], ['locked', !!data.locked]])
    byId('linux-' + id).checked = value;
  for (const [id, value] of [['opacity', data.opacity ?? 100], ['scale', data.scale ?? 100]])
    if (document.activeElement !== byId('linux-' + id)) byId('linux-' + id).value = value;
  byId("scale-value").textContent = `${byId("linux-scale").value}%`;
  byId("opacity-value").textContent = `${byId("linux-opacity").value}%`;
  renderModelTiles(data);
  if (data.linux) {
    byId("pick").hidden = data.layeredOnly;
    byId("close").hidden = true;
    byId("linux-quit").hidden = false;
  }
  const voiceSec = byId("voice-discord-section");
  if (voiceSec) {
    voiceSec.hidden = !!data.linux;
    if (!data.linux) updateVoiceDiscordUI(data);
  }
  updateBrokerUI(data);
  modeFields();
  updateBubblePetBadge(byId("nick").value || data.nick);
  if (!editor.hidden && data.busy) showSection(false);
  if (!room.hidden && !data.busy) preview(byId("model").value);
}

function updateBubblePetBadge(nickValue) {
  const badge = byId("bc-pet-badge");
  if (badge) badge.textContent = (nickValue || "").trim() || "Твой питомец";
}

function modeFields() {
  const local = byId("mode").selectedIndex === 1;
  document.querySelectorAll("[name=room-mode]").forEach(radio => { radio.checked = Number(radio.value) === byId("mode").selectedIndex; radio.disabled = !!state?.busy || pending; });
  byId("address-row").hidden = !local;

  byId("invite-label").textContent = local ? "Код комнаты" : "Приглашение";
  byId("code").placeholder = local ? "Введите код" : "Вставьте приглашение друга";
}

function showSection(insideEditor) {
  if (insideEditor && state?.busy) return;
  if (!insideEditor && !editor.hidden) {
    byId("model").value = byId("editor-model").value || byId("model").value;
    preview(byId("model").value);
  }
  room.hidden = insideEditor;
  editor.hidden = !insideEditor;
  settings.hidden = true;
  byId("settings-tab").setAttribute("aria-selected", "false");
  byId("room-tab").setAttribute("aria-selected", String(!insideEditor));
  byId("editor-tab").setAttribute("aria-selected", String(insideEditor));
  if (insideEditor) {
    byId("editor-model").value = byId("model").value;
    if (editorKey !== byId("editor-model").value) openEditor();
  }
}

function renderModelTiles(data) {
  const container = byId('model-tiles');
  const signature = JSON.stringify([data.models, byId('model').value, data.busy, pending]);
  if (container.dataset.signature === signature) return;
  container.dataset.signature = signature;
  const tiles = data.models.map(name => {
    const tile = document.createElement('div'); tile.className = 'model-tile';
    const button = document.createElement('button'); button.type = 'button'; button.className = 'model-select';
    button.disabled = data.busy || pending;
    button.setAttribute('aria-pressed', String(name === byId('model').value));
    const img = document.createElement('img'); img.alt = '';
    if (savedPreviews.has(name)) img.src = savedPreviews.get(name);
    const label = document.createElement('span'); label.textContent = name.split(' · ')[0];
    button.append(img, label);
    button.onclick = () => { byId('model').value = name; byId('model').dispatchEvent(new Event('change', {bubbles:true})); renderModelTiles(state); };
    const remove = document.createElement('button'); remove.type = 'button'; remove.className = 'model-remove';
    remove.textContent = '×'; remove.disabled = data.busy || pending;
    remove.setAttribute('aria-label', `Удалить ${label.textContent}`);
    remove.onclick = async () => {
      if (!window.confirm(`Удалить «${label.textContent}» из списка моделей? Файлы останутся на диске.`)) return;
      clearTimeout(preferencesTimer);
      const result = await perform('remove-model', {model:name});
      if (result?.models) { savedPreviews.delete(name); previewKey = ''; if (!result.models.length) showPicture(''); }
    };
    tile.append(button, remove); return tile;
  });
  const add = document.createElement('button'); add.type = 'button'; add.className = 'model-add';
  add.textContent = '+'; add.setAttribute('aria-label', 'Добавить модель'); add.disabled = data.busy || pending;
  add.onclick = () => byId('import-dialog').showModal();
  container.replaceChildren(...tiles, add);
}

let tilePreviewIndex = 0;
const tilePreviewAttempts = new Map();
let tileModelsSignature = '';
async function loadTilePreviews() {
  if (state && !state.busy && !room.hidden && !pending) {
    const signature = JSON.stringify(state.models);
    if (signature !== tileModelsSignature) { tileModelsSignature = signature; tilePreviewAttempts.clear(); }
    const remaining = state.models.filter(name => !savedPreviews.has(name) && (tilePreviewAttempts.get(name) || 0) < 6);
    if (remaining.length) {
      const name = remaining[tilePreviewIndex++ % remaining.length];
      tilePreviewAttempts.set(name, (tilePreviewAttempts.get(name) || 0) + 1);
      try {
        const result = await api('preview', {model:name});
        if (result.image) {
          savedPreviews.set(name, result.image);
          byId('model-tiles').dataset.signature = '';
          renderModelTiles(state);
        }
      } catch (_) { /* A preview failure must not block room controls. */ }
    }
  }
  setTimeout(loadTilePreviews, 900);
}
loadTilePreviews();

function showPicture(url) {
  for (const area of [canvas, roomPet]) {
    const pet = area.querySelector(".pet");
    if (url) pet.src = url;
    else pet.removeAttribute("src");
  }
  const bcImg = byId("bc-pet-img");
  if (bcImg) {
    if (url) bcImg.src = url;
    else bcImg.removeAttribute("src");
    bcImg.hidden = !url;
  }
}

function preview(key) {
  if (!key || previewKey === key) return;
  previewKey = key;
  clearTimeout(previewTimer);
  if (savedPreviews.has(key)) {
    showPicture(savedPreviews.get(key));
    return;
  }
  showPicture("");
  let attempts = 0;
  async function check() {
    try {
      const result = await api("preview", {model: key});
      if (previewKey !== key) return;
      if (result.image) {
        savedPreviews.set(key, result.image);
        showPicture(result.image);
        byId('model-tiles').dataset.signature = '';
        if (state) renderModelTiles(state);
      } else if (++attempts < 16) {
        previewTimer = setTimeout(check, 380);
      } else {
        previewKey = "";
      }
    } catch (error) {
      if (previewKey === key) previewKey = "";
    }
  }
  check();
}

async function openEditor() {
  const key = byId("editor-model").value;
  editorKey = key;
  preview(key);
  layers = [];
  loadingLayers = true;
  refreshLayers();
  saveStatus.textContent = "Загрузка…";
  try {
    const result = await api("layers", {model: key});
    if (editorKey !== key) return;
    layers = result.layers;
    refreshLayers();
    saveStatus.textContent = "";
  } catch (error) {
    if (editorKey === key) saveStatus.textContent = error.message;
  } finally {
    if (editorKey === key) {
      loadingLayers = false;
      refreshLayers();
    }
  }
}

function updateCanvas() {
  const mode = byId("preview-mode").value;
  const now = performance.now();
  [...canvas.querySelectorAll(".layer-img")].forEach((img, index) => {
    const layer = layers[index];
    img.style.left = `${layer.x * 100}%`;
    img.style.top = `${layer.y * 100}%`;
    img.style.width = `${layer.scale * 100}%`;
    img.style.zIndex = layer.side === "front" ? "2" : "0";
    const active = layer.trigger === "always" || mode === layer.trigger ||
      (mode === "live" && (layer.trigger === "move" ? now < pointerUntil : now < pressUntil));
    img.hidden = !active;
  });
}

function refreshLayers() {
  const rows = byId("layers");
  rows.replaceChildren();
  canvas.querySelectorAll(".layer-img").forEach(img => img.remove());
  byId("empty").hidden = layers.length > 0;
  byId("add").disabled = loadingLayers || layers.length >= 16;
  byId("save").disabled = loadingLayers;
  for (const [index, layer] of layers.entries()) {
    const entry = byId("layer-template").content.cloneNode(true);
    entry.querySelector("img").src = layer.image;
    entry.querySelector("strong").textContent = layer.name || `Картинка ${index + 1}`;
    entry.querySelector(".remove").onclick = () => {
      layers.splice(index, 1);
      refreshLayers();
    };
    for (const field of entry.querySelectorAll("[data-key]")) {
      const property = field.dataset.key;
      field.value = layer[property];
      field.oninput = () => {
        layer[property] = field.type === "range" ? Number(field.value) : field.value;
        updateCanvas();
      };
    }
    rows.append(entry);
    const img = document.createElement("img");
    img.className = "layer-img";
    img.src = layer.image;
    img.alt = "";
    canvas.append(img);
  }
  updateCanvas();
}

async function addImages(files) {
  saveStatus.textContent = "";
  for (const file of files) {
    if (layers.length >= 16) break;
    try {
      if (file.size > 12 * 1024 * 1024) throw new Error("Слишком большой файл изображения.");
      const image = await createImageBitmap(file);
      const target = document.createElement("canvas");
      const factor = Math.min(1, 512 / Math.max(image.width, image.height));
      target.width = Math.max(1, Math.round(image.width * factor));
      target.height = Math.max(1, Math.round(image.height * factor));
      target.getContext("2d").drawImage(image, 0, 0, target.width, target.height);
      image.close();
      layers.push({image: target.toDataURL(), name: file.name, trigger: "always", side: "front", x: .5, y: .5, scale: .35});
    } catch (error) {
      saveStatus.textContent = `${file.name} — ${error.message}`;
    }
  }
  refreshLayers();
}

async function perform(action, extra = {}, reset = true) {
  if (pending) return;
  pending = true;
  try {
    const result = await api(action, extra);
    if (result.models) {
      pending = false;
      applyState(result, reset);
    }
    return result;
  } catch (error) {
    const target = !settings.hidden ? byId('settings-status') : editor.hidden ? byId('status') : saveStatus;
    target.hidden = false;
    target.textContent = error.message;
  } finally {
    pending = false;
  }
}

for (const action of ["host", "join"]) {
  byId(action).onclick = () => perform(action, Object.fromEntries(editable.map(key => [key, byId(key).value])));
}
for (const id of editable) {
  byId(id).addEventListener(id === "nick" || id === "address" || id === "code" ? "input" : "change", () => {
    if (id === "nick") updateBubblePetBadge(byId("nick").value);
    if (state?.busy) return;
    clearTimeout(preferencesTimer);
    preferencesTimer = setTimeout(() => {
      api("preferences", Object.fromEntries(editable.map(key => [key, byId(key).value])))
        .catch(error => { byId("status").textContent = error.message; });
    }, 350);
  });
}
byId("mode").onchange = modeFields;
document.querySelectorAll("[name=room-mode]").forEach(radio => radio.addEventListener("change", () => {
  byId("mode").selectedIndex = Number(radio.value);
  byId("mode").dispatchEvent(new Event("change", {bubbles:true}));
}));
byId("model").onchange = () => preview(byId("model").value);
byId("editor-model").onchange = openEditor;
byId("editor-tab").onclick = () => { showSection(true); if (byId("constructor").hidden && byId("bubble-constructor").hidden) window.setEditorMode?.("pet"); };
byId("open-bubble-constructor")?.addEventListener("click", () => { showSection(true); window.setEditorMode?.("bubble"); });
byId("room-tab").onclick = () => showSection(false);
byId("settings-tab").onclick = () => {
  if (!editor.hidden) byId('model').value = byId('editor-model').value || byId('model').value;
  room.hidden = true; editor.hidden = true; settings.hidden = false;
  for (const id of ['room-tab', 'editor-tab', 'settings-tab']) byId(id).setAttribute('aria-selected', String(id === 'settings-tab'));
};
byId("pick").onclick = () => perform("pick", {model: byId("model").value});
byId("models-folder").onclick = () => perform("models-folder", {}, false);
byId("import-folder").onclick = () => perform("import-folder", {}, false);
byId("logs-folder").onclick = () => perform("logs-folder", {}, false);
byId("editor-model-folder")?.addEventListener("click", async () => {
  const targetModel = byId("editor-model").value || byId("model").value;
  if (!targetModel) { saveStatus.textContent = "Выберите модель питомца."; return; }
  try {
    const result = await api("model-folder", {model: targetModel});
    saveStatus.textContent = result.path ? `Папка модели: ${result.path}` : "Папка модели открыта.";
  } catch (error) {
    saveStatus.textContent = error.message;
  }
});
byId("reset-positions").onclick = () => perform("reset-positions", {}, false);
byId("check-update").onclick = () => perform("check-update", {}, false);
byId("update-link").onclick = () => perform(state?.canAutoUpdate ? "install-update" : "open-update", {}, false);
byId("update-banner-btn").onclick = () => perform(state?.canAutoUpdate ? "install-update" : "open-update", {}, false);
byId("bubble-image").onchange = async event => {
  const file = event.target.files[0];
  if (!file) return;
  if (file.size > 2 * 1024 * 1024) { byId("status").textContent = "Изображение не должно превышать 2 МБ"; return; }
  const reader = new FileReader();
  reader.onload = () => perform("bubble-image", {image: reader.result}, false);
  reader.readAsDataURL(file);
};
byId("bubble-custom").onclick = () => perform("bubble-style", {style: "custom"}, false);
byId("leave").onclick = () => perform("leave");
byId("resume").onclick = () => perform("resume");
byId("close").onclick = () => perform("hide", {}, false);
byId("autostart").onchange = () => perform("autostart", {enabled: byId("autostart").checked});
byId("invite").onclick = async () => {
  const result = await perform("invite", {}, false);
  if (result?.invite) {
    try {
      await navigator.clipboard.writeText(result.invite);
    } catch (error) {
      byId("status").textContent = "Выделите приглашение в поле и скопируйте вручную.";
      byId("code").select();
      return;
    }
    byId("invite").textContent = "Скопировано";
    setTimeout(() => byId("invite").textContent = "Копировать приглашение", 1600);
  }
};
byId("add").onchange = async event => {
  await addImages(event.target.files);
  event.target.value = "";
};
byId("save").onclick = async () => {
  byId("save").disabled = true;
  saveStatus.textContent = "Сохраняем…";
  const result = await perform("save", {model: editorKey, layers});
  if (result) {
    editorKey = result.model;
    preview(editorKey);
    saveStatus.textContent = "Оформление сохранено";
  }
  byId("save").disabled = false;
};
byId("preview-mode").onchange = updateCanvas;
let motionTimer, pressTimer;
canvas.onpointermove = () => {
  pointerUntil = performance.now() + 260;
  clearTimeout(motionTimer);
  motionTimer = setTimeout(updateCanvas, 270);
  updateCanvas();
};
canvas.onpointerdown = canvas.onkeydown = () => {
  pressUntil = performance.now() + 260;
  clearTimeout(pressTimer);
  pressTimer = setTimeout(updateCanvas, 270);
  updateCanvas();
};

async function poll() {
  if (!pending) {
    try { applyState(await api("state")); }
    catch (error) { byId("status").textContent = "Приложение отключено."; }
  }
  const fast = !settings.hidden && !!state?.micEnabled;
  setTimeout(poll, fast ? 120 : 650);
}
poll();

function formatHotkey(code) {
  if (!code) return "Не назначена";
  if (code.startsWith("mouse:")) {
    return ({0: "Mouse L", 1: "Mouse M", 2: "Mouse R", 3: "Mouse 4", 4: "Mouse 5"})[code.slice(6)] || code;
  }
  if (code.startsWith("vk:")) {
    const vk = Number(code.slice(3));
    if ((vk >= 48 && vk <= 57) || (vk >= 65 && vk <= 90)) return String.fromCharCode(vk);
    if (vk >= 112 && vk <= 135) return `F${vk - 111}`;
    return ({13: "Enter", 16: "Shift", 17: "Ctrl", 18: "Alt", 20: "CapsLock", 32: "Пробел", 192: "~"})[vk] || `VK ${vk}`;
  }
  return code;
}

let recordingHotkey = false;
function updateVoiceDiscordUI(data) {
  byId("mic-enabled").checked = !!data.micEnabled;
  byId("mic-bounce").checked = data.micBounce !== false;
  byId("discord-rpc-enabled").checked = !!data.discordRpcEnabled;
  const devSelect = byId("mic-device");
  const devices = Array.isArray(data.micDevices) ? data.micDevices : [{id: -1, name: "По умолчанию"}];
  const devSig = JSON.stringify(devices);
  if (devSelect.dataset.signature !== devSig) {
    devSelect.dataset.signature = devSig;
    devSelect.replaceChildren(...devices.map(d => new Option(d.name, String(d.id))));
  }
  if (document.activeElement !== devSelect) devSelect.value = String(data.micDevice ?? -1);
  if (document.activeElement !== byId("mic-mode")) byId("mic-mode").value = data.micMode || "vad";
  if (document.activeElement !== byId("mic-threshold")) byId("mic-threshold").value = data.micThreshold ?? 18;
  byId("mic-threshold-value").textContent = `${byId("mic-threshold").value}%`;
  byId("mic-meter-fill").style.width = `${Math.max(0, Math.min(100, data.micLevel ?? 0))}%`;
  byId("mic-meter-threshold").style.left = `${byId("mic-threshold").value}%`;
  const speakBadge = byId("mic-speaking-badge");
  const muted = !!data.micMuted;
  speakBadge.textContent = muted ? "Мьют" : (data.micSpeaking ? "Говорит" : "Тихо");
  speakBadge.dataset.speaking = String(!muted && !!data.micSpeaking);
  byId("mic-mute-btn").textContent = muted ? "Включить микрофон" : "Замьютить";
  if (!recordingHotkey) byId("mic-hotkey-btn").textContent = formatHotkey(data.micHotkey);
  const errEl = byId("mic-error");
  errEl.hidden = !data.micError;
  errEl.textContent = data.micError || "";
  if (document.activeElement !== byId("discord-client-id")) byId("discord-client-id").value = data.discordClientId || "";
  byId("discord-status").textContent = data.discordStatus || "Выключено";
}

function sendVoiceOption(extra) {
  return perform("voice-options", extra, false);
}
byId("mic-enabled").onchange = () => sendVoiceOption({micEnabled: byId("mic-enabled").checked});
byId("mic-device").onchange = () => sendVoiceOption({micDevice: Number(byId("mic-device").value)});
byId("mic-mode").onchange = () => sendVoiceOption({micMode: byId("mic-mode").value});
byId("mic-bounce").onchange = () => sendVoiceOption({micBounce: byId("mic-bounce").checked});
byId("mic-threshold").oninput = () => {
  byId("mic-threshold-value").textContent = `${byId("mic-threshold").value}%`;
  byId("mic-meter-threshold").style.left = `${byId("mic-threshold").value}%`;
};
byId("mic-threshold").onchange = () => sendVoiceOption({micThreshold: Number(byId("mic-threshold").value)});
byId("mic-mute-btn").onclick = () => sendVoiceOption({micMuted: !state?.micMuted});
byId("discord-rpc-enabled").onchange = () => sendVoiceOption({discordRpcEnabled: byId("discord-rpc-enabled").checked});
let discordIdTimer;
byId("discord-client-id").oninput = () => {
  clearTimeout(discordIdTimer);
  discordIdTimer = setTimeout(() => sendVoiceOption({discordClientId: byId("discord-client-id").value.trim()}), 450);
};
byId("discord-portal-copy").onclick = async () => {
  const url = "https://discord.com/developers/applications";
  const btn = byId("discord-portal-copy");
  try {
    await navigator.clipboard.writeText(url);
  } catch (error) {
    const tmp = document.createElement("textarea");
    tmp.value = url;
    document.body.append(tmp);
    tmp.select();
    document.execCommand("copy");
    tmp.remove();
  }
  btn.textContent = "Скопировано";
  setTimeout(() => { btn.textContent = "Скопировать ссылку"; }, 1600);
};
byId("mic-hotkey-clear").onclick = () => {
  recordingHotkey = false;
  sendVoiceOption({micHotkey: ""});
};
byId("mic-hotkey-btn").onclick = () => {
  recordingHotkey = true;
  byId("mic-hotkey-btn").textContent = "Нажмите клавишу… (Esc — отмена)";
  const finish = code => {
    window.removeEventListener("keydown", onKey, true);
    window.removeEventListener("mousedown", onMouse, true);
    recordingHotkey = false;
    if (code !== null) sendVoiceOption({micHotkey: code});
    else if (state) byId("mic-hotkey-btn").textContent = formatHotkey(state.micHotkey);
  };
  const onKey = ev => {
    ev.preventDefault(); ev.stopPropagation();
    if (ev.key === "Escape") return finish(null);
    if (ev.keyCode) finish(`vk:${ev.keyCode}`);
  };
  const onMouse = ev => {
    if (ev.target === byId("mic-hotkey-btn")) return;
    ev.preventDefault(); ev.stopPropagation();
    finish(`mouse:${ev.button}`);
  };
  window.addEventListener("keydown", onKey, true);
  window.addEventListener("mousedown", onMouse, true);
};


function readCustomBrokerForm() {
  return {
    host: (byId("custom-broker-host")?.value || "").trim(),
    port: Number(byId("custom-broker-port")?.value || (byId("custom-broker-tls")?.checked ? 8883 : 1883)),
    tls: !!byId("custom-broker-tls")?.checked,
    username: (byId("custom-broker-user")?.value || "").trim(),
    password: byId("custom-broker-pass")?.value || ""
  };
}

function updateBrokerUI(data) {
  const select = byId("internet-broker");
  if (!select) return;
  const options = Array.isArray(data.internetBrokers) ? data.internetBrokers : [];
  const sig = JSON.stringify(options);
  if (select.dataset.signature !== sig) {
    select.dataset.signature = sig;
    select.replaceChildren(...options.map(item => new Option(item.name, item.id)));
  }
  const activeBroker = data.internetBroker || "auto";
  if (document.activeElement !== select) select.value = activeBroker;
  const locked = !!(data.busy || pending);
  select.disabled = locked;
  const customWrap = byId("custom-broker-fields");
  if (customWrap) {
    customWrap.hidden = activeBroker !== "custom";
    const cfg = data.customBroker || {};
    const fields = [
      ["custom-broker-host", cfg.host || ""],
      ["custom-broker-port", String(cfg.port ?? (cfg.tls ? 8883 : 1883))],
      ["custom-broker-user", cfg.username || ""],
      ["custom-broker-pass", cfg.password || ""],
    ];
    for (const [id, value] of fields) {
      const el = byId(id);
      if (!el) continue;
      el.disabled = locked;
      if (document.activeElement !== el) el.value = value;
    }
    const tlsEl = byId("custom-broker-tls");
    if (tlsEl) {
      tlsEl.disabled = locked;
      tlsEl.checked = !!cfg.tls;
    }
  }
  const probeList = byId("broker-probe-list");
  if (probeList) {
    const probe = data.brokerProbe && typeof data.brokerProbe === "object" ? data.brokerProbe : {};
    const probeSig = JSON.stringify(probe);
    if (probeList.dataset.signature !== probeSig) {
      probeList.dataset.signature = probeSig;
      probeList.replaceChildren(...Object.values(probe).map(item => {
        const pill = document.createElement("span");
        pill.className = "broker-pill";
        pill.dataset.ok = String(!!item.ok);
        pill.textContent = item.ok ? `${item.name}: ${item.ms} мс` : `${item.name}: Недоступен`;
        return pill;
      }));
    }
  }
}

let customBrokerTimer;
function saveBrokerSelection() {
  perform("internet-broker", {broker: byId("internet-broker").value, customBroker: readCustomBrokerForm()}, false);
}
byId("internet-broker")?.addEventListener("change", saveBrokerSelection);
for (const id of ["custom-broker-host", "custom-broker-port", "custom-broker-user", "custom-broker-pass"]) {
  byId(id)?.addEventListener("input", () => {
    clearTimeout(customBrokerTimer);
    customBrokerTimer = setTimeout(saveBrokerSelection, 450);
  });
}
byId("custom-broker-tls")?.addEventListener("change", () => {
  const tls = !!byId("custom-broker-tls").checked;
  const portEl = byId("custom-broker-port");
  if (portEl && ((tls && portEl.value === "1883") || (!tls && portEl.value === "8883"))) {
    portEl.value = tls ? "8883" : "1883";
  }
  clearTimeout(customBrokerTimer);
  saveBrokerSelection();
});
byId("probe-brokers")?.addEventListener("click", async () => {
  const btn = byId("probe-brokers");
  btn.disabled = true;
  btn.textContent = "Проверка…";
  try {
    await perform("probe-brokers", {}, false);
  } finally {
    btn.disabled = false;
    btn.textContent = "Проверить серверы";
  }
});

byId("linux-quit").onclick = () => perform("quit", {}, false);
for (const id of ["visible", "game", "locked", "opacity", "scale"]) {
  byId("linux-" + id).onchange = () => {
    const field = id === 'game' ? 'gameMode' : id;
    const element = byId('linux-' + id);
    perform('desktop-options', {[field]: element.type === 'checkbox' ? element.checked : Number(element.value)}, false);
  };
}
for (const id of ['opacity', 'scale']) byId('linux-' + id).oninput = () => {
  byId(id + '-value').textContent = `${byId('linux-' + id).value}%`;
};

byId('import-cancel').onclick = () => byId('import-dialog').close();
for (const [id, zipped] of [['import-directory',false],['import-zip',true]]) {
  byId(id).onchange = async event => {
    const files = [...event.target.files]; event.target.value = '';
    if (!files.length) return;
    byId('import-dialog').close();
    if (files.reduce((sum, file) => sum + file.size, 0) > 64 * 1024 * 1024) {
      byId('status').textContent = 'Для импорта выбери файлы общим размером до 64 МиБ.'; return;
    }
    try {
      const entries = await Promise.all(files.map(file => new Promise((resolve,reject) => {
        const reader = new FileReader(); reader.onerror = () => reject(Error('Не удалось прочитать файл.'));
        reader.onload = () => resolve({name: file.webkitRelativePath || file.name, data: String(reader.result).split(',')[1]});
        reader.readAsDataURL(file);
      })));
      await perform('import-package', {zipped, entries});
    } catch (error) { byId('status').textContent = error.message; }
  };
}
