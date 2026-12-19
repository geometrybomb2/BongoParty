"use strict";
(() => {
  const panel = byId("constructor"), stage = byId("pet-stage"), list = byId("pet-layers");
  const status = byId("pet-status"), name = byId("pet-name");
  const presets = {
    body: ["Тело", "always", "show"],
    eyes: ["Глаза", "blink", "replace"],
    mouth: ["Рот", "mic", "replace"],
    mouse: ["Рука с мышью", "cursor", "move"],
    keyboard: ["Рука с клавиатурой", "key", "replace"],
    extra: ["Дополнительный слой", "key", "show"]
  };
  let records = [], cursor = [0, 0], blinkEnd = 0, blinkNext = 0, voiceEnd = 0, revision = 0, loadedModel = null;
  let timer = 0, afkFrames = [], afkPreview = false;
  const afkPanel = document.createElement("fieldset");
  afkPanel.className = "afk-settings";
  afkPanel.innerHTML = `<legend>Режим отсутствия</legend><p>Питомец засыпает после бездействия</p><label class="afk-enable">Включить АФК <input type="checkbox" checked></label><label class="afk-delay">Через, мин. <input class="afk-delay-input" type="number" min="1" max="60" step="1" value="15"></label><p>Кадры сна · заменяют всю модель</p><div class="afk-frames"></div><label class="afk-picker" title="Добавить кадры сна">＋<input class="visually-hidden" type="file" accept="image/png,image/jpeg,image/webp" multiple></label><p class="afk-count">Кадры не выбраны</p><label>Длительность кадра, сек. <input class="afk-interval-input" type="number" min="0.05" max="60" step="0.05" value="0.5"></label><div class="buttons"><button type="button" class="afk-preview">Проверить АФК</button><button type="button" class="afk-clear">Убрать кадры</button></div>`;
  byId("afk-column").append(afkPanel);
  const afkEnabled = afkPanel.querySelector('input[type=checkbox]');
  const afkDelay = afkPanel.querySelector('.afk-delay-input');
  const afkFiles = afkPanel.querySelector('input[type=file]'), afkInterval = afkPanel.querySelector('.afk-interval-input');
  const afkCount = afkPanel.querySelector('.afk-count'), afkButton = afkPanel.querySelector('.afk-preview');
  const afkFrameList = afkPanel.querySelector('.afk-frames');
  const afkImage = document.createElement('img');
  Object.assign(afkImage.style, {position:'absolute', inset:'0', width:'100%', height:'100%', objectFit:'contain', pointerEvents:'none'});
  function updateAfkCount() {
    afkCount.textContent = afkFrames.length ? `Кадров сна: ${afkFrames.length}` : 'Кадры не выбраны';
    afkFrameList.replaceChildren(...afkFrames.map((frame, index) => {
      const tile = document.createElement('div'); tile.className = 'afk-frame';
      const img = document.createElement('img'); img.src = frame; img.alt = `Кадр ${index+1}`;
      const remove = document.createElement('button'); remove.type = 'button'; remove.textContent = '×';
      remove.setAttribute('aria-label', `Удалить кадр ${index+1}`);
      remove.onclick = () => { afkFrames.splice(index, 1); if (!afkFrames.length) afkPreview = false; updateAfkCount(); render(); };
      tile.append(img, remove); return tile;
    }));
  }
  afkFiles.onchange = async () => {
    try {
      if (afkFiles.files.length + afkFrames.length > 24) throw Error('Не более 24 кадров сна.');
      afkFrames.push(...await Promise.all([...afkFiles.files].map(picture))); afkFiles.value = "";
      afkPreview = false; afkButton.textContent = 'Показать сон'; updateAfkCount(); render();
    } catch (error) { fail(error); }
  };
  afkButton.onclick = () => { if (!afkFrames.length) { status.textContent = 'Сначала добавьте кадры сна.'; return; } afkPreview = !afkPreview; afkButton.textContent = afkPreview ? 'Вернуться к модели' : 'Показать сон'; render(); };
  afkPanel.querySelector('.afk-clear').onclick = () => { afkFrames = []; afkFiles.value = ''; afkPreview = false; afkButton.textContent = 'Показать сон'; updateAfkCount(); render(); };
  const fail = error => { status.textContent = error.message; };
  const button = (label, action) => {
    const element = document.createElement("button");
    element.type = "button";
    element.textContent = label;
    element.onclick = action;
    return element;
  };
  function render(now = performance.now()) {
    if (panel.hidden || editor.hidden) return;
    if (now >= blinkNext) {
      if (blinkNext) blinkEnd = now + 150;
      blinkNext = now + 2500 + Math.random() * 3500;
    }
    records.forEach((layer, index) => {
      const img = stage.children[index];
      const active = layer.mode === "toggle" ? !!layer.toggled
        : layer.trigger === "blink" ? now < blinkEnd
        : layer.trigger === "mic" ? now < voiceEnd
        : now < (layer.until || 0);
      const source = active && layer.mode === "replace" ? layer.alternate || layer.image : layer.image;
      img.hidden = !source || (["show", "toggle"].includes(layer.mode) && !["always", "cursor"].includes(layer.trigger) && !active);
      if (source && img.getAttribute("src") !== source) img.src = source;
      let x = layer.x, y = layer.y;
      if (layer.trigger === "cursor") {
        const axis = value => Math.max(-1, Math.min(1, value * layer.sensitivity));
        x += layer.dx * axis(cursor[0]);
        y += layer.dy * axis(cursor[1]) + (layer.bend || 0) * axis(cursor[0]) ** 2;
      } else if (active && layer.mode === "move") {
        const progress = Math.max(0, 1 - Math.abs(2 * (now - layer.started) / (layer.duration * 1000) - 1));
        x += layer.dx * progress;
        y += layer.dy * progress + (layer.bend || 0) * 4 * progress * (1 - progress);
      }
      img.style.left = `${100 * x}%`;
      img.style.top = `${100 * y}%`;
      img.style.width = `${100 * layer.scale}%`;
      if (afkPreview) img.hidden = true;
    });
    if (!afkImage.isConnected) stage.append(afkImage);
    afkImage.hidden = !afkPreview || !afkFrames.length;
    if (!afkImage.hidden) afkImage.src = afkFrames[Math.floor(now / (Math.max(.05, Number(afkInterval.value) || .5) * 1000)) % afkFrames.length];
  }
  function redraw(openIndex = 0) {
    list.replaceChildren();
    stage.replaceChildren();
    byId("pet-add").disabled = records.length >= 32;
    records.forEach((layer, index) => {
      const img = document.createElement("img");
      img.className = "layer-img";
      img.alt = "";
      stage.append(img);
      const card = document.createElement("details"), summary = document.createElement("summary");
      summary.textContent = layer.name;
      card.open = index === openIndex;
      card.append(summary);
      const fields = document.createElement("div");
      fields.className = "fields";
      function field(label, key, cfg) {
        const wrap = document.createElement("label");
        wrap.textContent = label;
        const input = document.createElement(cfg.options ? "select" : "input");
        if (cfg.options) for (const [value, text] of cfg.options) input.add(new Option(text, value));
        else Object.assign(input, cfg);
        if (cfg.type !== "file") input.value = layer[key] ?? "";
        input.oninput = () => {
          if (cfg.type === "file") {
            if (input.files[0]) picture(input.files[0]).then(value => {
              layer[key] = value;
              wrap.title = input.files[0]?.name || "";
              render();
            }).catch(fail);
            return;
          }
          layer[key] = cfg.type === "number" ? Number(input.value) : input.value;
          if (key === "name") summary.textContent = input.value;
          if (key === "trigger") {
            layer.code = "any";
            if (layer.mode === "toggle" && !["key", "mouse"].includes(layer.trigger)) layer.mode = "show";
            redraw(index);
          }
          if (key === "mode" && layer.mode === "toggle" && !["key", "mouse"].includes(layer.trigger)) {
            layer.trigger = "key"; layer.code = "any"; redraw(index);
          }
          render();
        };
        wrap.append(input); fields.append(wrap);
      }
      field("Слой", "name", {maxLength:80});
      field(layer.image ? "Заменить основной кадр" : "Основной кадр", "image", {type:"file",accept:"image/png,image/jpeg,image/webp"});
      field(layer.alternate ? "Заменить второй кадр" : "Второй кадр", "alternate", {type:"file",accept:"image/png,image/jpeg,image/webp"});
      field("Событие", "trigger", {options:[["always","Всегда"],["blink","Случайное моргание"],["cursor","Курсор"],["key","Клавиатура"],["mouse","Кнопка мыши"],["mic","Микрофон (голос)"]]});
      field("Действие", "mode", {options:[["show","Показать"],["toggle","Показать (переключатель)"],["replace","Заменить кадр"],["move","Подвинуть"]]});
      if (layer.trigger === "key") {
        const keys = [["any","Любая клавиша"]];
        for (let code=1; code<255; code++) {
          const label = (code>=48&&code<=57)||(code>=65&&code<=90)
            ? String.fromCharCode(code) : ({13:"Enter",27:"Escape",32:"Пробел",37:"←",38:"↑",39:"→",40:"↓"})[code]
              || (code>=112&&code<=135 ? `F${code-111}` : `VK ${code}`);
          if (code > 6 && code !== 120) keys.push([`vk:${code}`,label]);
        }
        field("Клавиша", "code", {options:keys});
      }
      if (layer.trigger === "mouse") field("Кнопка", "code", {options:[["any","Любая"],["0","Левая"],["1","Средняя"],["2","Правая"],["3","Боковая 1"],["4","Боковая 2"]]});
      for (const [label,key,min,max,step] of [
        ["Положение X","x",0,1,.01],["Положение Y","y",0,1,.01],["Размер","scale",.05,2,.01],
        ["Ход по X","dx",-1,1,.01],["Ход по Y","dy",-1,1,.01],["Изгиб траектории","bend",-1,1,.01],["Чувствительность","sensitivity",0,3,.1],
        ["Длительность, с","duration",.03,5,.01]
      ]) field(label,key,{type:"number",min,max,step});
      const actions = document.createElement("div"); actions.className = "buttons";
      function move(delta) {
        const next = index + delta;
        if (next < 0 || next >= records.length) return;
        [records[index], records[next]] = [records[next], records[index]];
        redraw(next);
      }
      actions.append(button("Ниже",()=>move(-1)),button("Выше",()=>move(1)),button("Удалить",()=>{records.splice(index,1);redraw(index);}));
      card.append(fields,actions); list.append(card);
    });
    render();
  }
  async function picture(file) {
    if (file.size > 12 * 1024 * 1024) throw Error("Изображение больше 12 МиБ.");
    const image = await createImageBitmap(file);
    try {
      const canvas = document.createElement("canvas");
      const factor = Math.min(1, 512 / Math.max(image.width, image.height));
      canvas.width = Math.max(1, Math.round(image.width * factor));
      canvas.height = Math.max(1, Math.round(image.height * factor));
      canvas.getContext("2d").drawImage(image, 0, 0, canvas.width, canvas.height);
      return canvas.toDataURL("image/png");
    } finally { image.close(); }
  }
  function trigger(kind, code) {
    const now = performance.now();
    for (const layer of records) if (layer.trigger === kind && (layer.code === "any" || layer.code === code)) {
      if (layer.mode === "toggle") layer.toggled = !layer.toggled;
      layer.started = now; layer.until = now + layer.duration * 1000;
    }
    render(now);
  }
  stage.onpointermove = event => {
    const box = stage.getBoundingClientRect();
    cursor = [2 * (event.clientX - box.left) / box.width - 1, 2 * (event.clientY - box.top) / box.height - 1];
    render();
  };
  stage.onpointerleave = () => { cursor = [0,0]; render(); };
  stage.onpointerdown = event => { stage.focus(); trigger("mouse", String(event.button)); };
  stage.oncontextmenu = event => event.preventDefault();
  stage.onkeydown = event => {
    if (event.key === "Tab") return;
    event.preventDefault();
    if (!event.repeat) trigger("key", `vk:${event.keyCode}`);
  };
  byId("pet-blink").onclick = () => { blinkEnd = performance.now() + 150; render(); };
  byId("pet-voice-test")?.addEventListener("click", () => { voiceEnd = performance.now() + 1600; render(); });
  window.setEditorMode = function setEditorMode(mode) {
    const petPanel = panel;
    const bubblePanel = byId("bubble-constructor");
    const legacyEls = document.querySelectorAll(".legacy-editor");
    petPanel.hidden = mode !== "pet";
    if (bubblePanel) bubblePanel.hidden = mode !== "bubble";
    legacyEls.forEach(element => { element.hidden = mode !== "legacy"; });
    byId("constructor-open").setAttribute("aria-pressed", String(mode === "pet"));
    byId("bubble-constructor-open")?.setAttribute("aria-pressed", String(mode === "bubble"));
    byId("legacy-editor-open")?.setAttribute("aria-pressed", String(mode === "legacy"));
    clearInterval(timer);
    if (mode === "pet") { render(); timer = setInterval(render, 33); }
    window.onBubbleConstructorModeChange?.(mode);
  };
  byId("constructor-open").onclick = () => window.setEditorMode("pet");
  byId("bubble-constructor-open")?.addEventListener("click", () => window.setEditorMode("bubble"));
  byId("legacy-editor-open")?.addEventListener("click", () => window.setEditorMode("legacy"));
  byId("pet-new").onclick = () => { revision++; loadedModel = null; records=[]; afkFrames=[]; afkPreview=false; afkFiles.value=""; updateAfkCount(); name.value=""; status.textContent=""; redraw(); };
  byId("pet-add").onclick = () => {
    if (records.length >= 32) return;
    const [label,trigger,mode] = presets[byId("pet-kind").value];
    records.push({name:label,trigger,mode,image:null,alternate:null,code:"any",x:.5,y:.5,scale:.35,dx:trigger==="cursor"?.06:0,dy:trigger==="cursor"?.04:0,bend:0,sensitivity:1,duration:.2});
    redraw(records.length-1);
  };
  async function load(model) {
    const request = ++revision;
    try {
      const data = await api("pet-load",{model});
      if (request !== revision) return;
      if (!data.layers) throw Error("Откройте конструктор вне комнаты.");
      loadedModel = model;
      records = data.layers; afkEnabled.checked=data.afk?.enabled !== false; afkDelay.value=data.afk?.delay ?? 15; afkFrames=data.afk?.frames || []; afkInterval.value=data.afk?.interval || .5; afkPreview=false; updateAfkCount(); name.value=data.name; status.textContent="Слои загружены."; redraw();
    } catch (error) { if (request === revision) fail(error); }
  }
  byId("pet-load").onclick = () => load(byId("editor-model").value);
  byId("pet-jane").onclick = () => load(state?.models.find(value=>value.startsWith("JaneDoe — конструктор ·")));
  byId("pet-folder")?.addEventListener("click", async () => {
    const targetModel = (loadedModel && state?.models?.includes(loadedModel))
      ? loadedModel
      : (byId("editor-model").value || byId("model").value);
    if (!targetModel) { status.textContent = "Выберите или сохраните модель питомца."; return; }
    try {
      const data = await api("model-folder", {model: targetModel});
      status.textContent = data.path ? `Папка модели: ${data.path}` : "Папка модели открыта.";
    } catch (error) { fail(error); }
  });
  byId("pet-save").onclick = async () => {
    const save = byId("pet-save");
    save.disabled = true;
    try {
      const data = await api("pet-save",{name:name.value,layers:records,afk:afkFrames.length ? {frames:afkFrames, interval:Number(afkInterval.value), delay:Math.max(1, Math.min(60, Number(afkDelay.value) || 15)), enabled:afkEnabled.checked} : null});
      if (!data.models) throw Error("Сохранение недоступно.");
      loadedModel = data.model || null;
      applyState(data,true);
      status.textContent = "Питомец сохранён и выбран для комнаты.";
    } catch (error) { fail(error); }
    finally { save.disabled = false; }
  };
})();
