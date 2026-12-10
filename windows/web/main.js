"use strict";
const byId = id => document.getElementById(id);
const room = byId("room");
const editor = byId("editor");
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
  byId("update-link").hidden = !data.updateAvailable;
  document.querySelectorAll("[data-bubble]").forEach(button => button.setAttribute("aria-pressed", String(button.dataset.bubble === data.bubbleStyle)));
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
  if (data.connected && data.mode === data.modes[1]) byId("address").disabled = false;
  byId("invite").hidden = !data.connected;
  byId("leave").hidden = !data.busy;
  byId("resume").hidden = !data.savedRoom || data.busy;
  byId("connection").classList.toggle("active", data.connected);
  byId("connection").lastElementChild.textContent = data.connected ? `В комнате · ${data.count} из ${data.maxPlayers}` : "Вне комнаты";
  if (byId("status").textContent !== data.status) byId("status").textContent = data.status;
  if (data.linux) {
    byId("pick").hidden = data.layeredOnly;
    byId("close").hidden = true;
    byId("linux-desktop").hidden = false;
    if (first) {
      byId("linux-visible").checked = data.visible;
      byId("linux-game").checked = data.gameMode;
      byId("linux-locked").checked = data.locked;
      byId("linux-opacity").value = data.opacity;
      byId("linux-scale").value = data.scale;
    }
  }
  modeFields();
  if (!editor.hidden && data.busy) showSection(false);
  if (!room.hidden && !data.busy) preview(byId("model").value);
}

function modeFields() {
  const local = byId("mode").selectedIndex === 1;
  byId("address-row").hidden = !local;
  byId("invite-row").classList.toggle("wide", !local);
  byId("invite-label").textContent = local ? "Код комнаты" : "Приглашение";
  byId("code").placeholder = local ? "Введите код" : "Вставьте приглашение друга";
}

function showSection(insideEditor) {
  if (insideEditor && state?.busy) return;
  if (!insideEditor) {
    byId("model").value = byId("editor-model").value || byId("model").value;
    preview(byId("model").value);
  }
  room.hidden = insideEditor;
  editor.hidden = !insideEditor;
  byId("room-tab").setAttribute("aria-selected", String(!insideEditor));
  byId("editor-tab").setAttribute("aria-selected", String(insideEditor));
  if (insideEditor) {
    byId("editor-model").value = byId("model").value;
    if (editorKey !== byId("editor-model").value) openEditor();
  }
}

function showPicture(url) {
  for (const area of [canvas, roomPet]) {
    const pet = area.querySelector(".pet");
    if (url) pet.src = url;
    else pet.removeAttribute("src");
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
    (editor.hidden ? byId("status") : saveStatus).textContent = error.message;
  } finally {
    pending = false;
  }
}

for (const action of ["host", "join"]) {
  byId(action).onclick = () => perform(action, Object.fromEntries(editable.map(key => [key, byId(key).value])));
}
for (const id of editable) {
  byId(id).addEventListener(id === "nick" || id === "address" || id === "code" ? "input" : "change", () => {
    if (state?.busy) return;
    clearTimeout(preferencesTimer);
    preferencesTimer = setTimeout(() => {
      api("preferences", Object.fromEntries(editable.map(key => [key, byId(key).value])))
        .catch(error => { byId("status").textContent = error.message; });
    }, 350);
  });
}
byId("mode").onchange = modeFields;
byId("model").onchange = () => preview(byId("model").value);
byId("editor-model").onchange = openEditor;
byId("editor-tab").onclick = () => showSection(true);
byId("room-tab").onclick = () => showSection(false);
byId("pick").onclick = () => perform("pick", {model: byId("model").value});
byId("models-folder").onclick = () => perform("models-folder", {}, false);
byId("import-folder").onclick = () => perform("import-folder", {}, false);
byId("logs-folder").onclick = () => perform("logs-folder", {}, false);
byId("check-update").onclick = () => perform("check-update", {}, false);
byId("update-link").onclick = () => perform("open-update", {}, false);
byId("bubble-image").onchange = async event => {
  const file = event.target.files[0];
  if (!file) return;
  if (file.size > 2 * 1024 * 1024) { byId("status").textContent = "Изображение не должно превышать 2 МБ"; return; }
  const reader = new FileReader();
  reader.onload = () => perform("bubble-image", {image: reader.result}, false);
  reader.readAsDataURL(file);
};
document.querySelectorAll("[data-bubble]").forEach(button => button.onclick = () => perform("bubble-style", {style: button.dataset.bubble}, false));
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
  setTimeout(poll, 650);
}
poll();


byId("linux-quit").onclick = () => perform("quit", {}, false);
for (const id of ["visible", "game", "locked", "opacity", "scale"]) {
  byId("linux-" + id).onchange = () => perform("desktop-options", {
    visible: byId("linux-visible").checked,
    gameMode: byId("linux-game").checked,
    locked: byId("linux-locked").checked,
    opacity: Number(byId("linux-opacity").value),
    scale: Number(byId("linux-scale").value)
  }, false);
}
