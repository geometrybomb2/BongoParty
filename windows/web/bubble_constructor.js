"use strict";
(() => {
  const panel = byId("bubble-constructor");
  if (!panel) return;

  const STICKERS = {
    glare: { name: "Блик", svg: c => `<svg viewBox="0 0 36 36" fill="none"><path d="M24 7 C13 7 8 13 8 24" stroke="${c}" stroke-width="3.2" stroke-linecap="round"/><circle cx="28" cy="8" r="2" fill="${c}"/></svg>` },
    dot: { name: "Капля", svg: c => `<svg viewBox="0 0 36 36" fill="none"><ellipse cx="18" cy="18" rx="3.2" ry="5.5" fill="${c}"/></svg>` },
    star: { name: "Звезда", svg: c => `<svg viewBox="0 0 36 36" fill="none"><path d="M18 3 L21.8 13.4 L33 14.2 L24.3 21.1 L27.2 32 L18 25.8 L8.8 32 L11.7 21.1 L3 14.2 L14.2 13.4 Z" fill="${c}" stroke="#1a1a28" stroke-width="1.5" stroke-linejoin="round"/></svg>` },
    heart: { name: "Сердце", svg: c => `<svg viewBox="0 0 36 36" fill="none"><path d="M18 31 C18 31 5 22.5 5 13 C5 8.5 8.5 5.5 12.5 5.5 C15.2 5.5 17 7.1 18 9 C19 7.1 20.8 5.5 23.5 5.5 C27.5 5.5 31 8.5 31 13 C31 22.5 18 31 18 31 Z" fill="${c}" stroke="#1a1a28" stroke-width="1.5"/></svg>` },
    sparkle: { name: "Искра", svg: c => `<svg viewBox="0 0 36 36" fill="none"><path d="M18 3 Q19 17 33 18 Q19 19 18 33 Q17 19 3 18 Q17 17 18 3 Z" fill="${c}"/></svg>` },
    crown: { name: "Корона", svg: c => `<svg viewBox="0 0 36 36" fill="none"><path d="M5 27 L7 12 L13.5 18 L18 8 L22.5 18 L29 12 L31 27 Z" fill="${c}" stroke="#1a1a28" stroke-width="1.6" stroke-linejoin="round"/><rect x="6" y="27" width="24" height="3.5" rx="1.5" fill="${c}" stroke="#1a1a28" stroke-width="1.4"/></svg>` },
    paw: { name: "Лапка", svg: c => `<svg viewBox="0 0 36 36" fill="none"><ellipse cx="18" cy="23" rx="7.5" ry="6" fill="${c}"/><circle cx="9.5" cy="14" r="3" fill="${c}"/><circle cx="15" cy="10" r="3" fill="${c}"/><circle cx="21" cy="10" r="3" fill="${c}"/><circle cx="26.5" cy="14" r="3" fill="${c}"/></svg>` },
    corner: { name: "Уголок", svg: c => `<svg viewBox="0 0 36 36" fill="none"><path d="M6 26 L6 10 Q6 6 10 6 L26 6" stroke="${c}" stroke-width="4" stroke-linecap="round"/><circle cx="29" cy="6" r="2.2" fill="${c}"/></svg>` },
    bolt: { name: "Молния", svg: c => `<svg viewBox="0 0 36 36" fill="none"><path d="M20 3 L8 20 H17 L15 33 L28 15 H19 Z" fill="${c}" stroke="#1a1a28" stroke-width="1.4" stroke-linejoin="round"/></svg>` },
    burst: { name: "Бум", svg: c => `<svg viewBox="0 0 36 36" fill="none"><path d="M18 2 L22 10 L31 6 L27 15 L34 20 L25 23 L28 32 L19 27 L13 34 L12 24 L3 25 L9 17 L4 9 L14 11 Z" fill="${c}" stroke="#18181b" stroke-width="1.8" stroke-linejoin="round"/></svg>` }
  };

  const ANCHORS = [
    { id: "tl", label: "В-Л", title: "Верх-лево" },
    { id: "tc", label: "В-Ц", title: "Верх-центр" },
    { id: "tr", label: "В-П", title: "Верх-право" },
    { id: "ml", label: "С-Л", title: "Середина-лево" },
    { id: "c", label: "Ц", title: "Центр" },
    { id: "mr", label: "С-П", title: "Середина-право" },
    { id: "bl", label: "Н-Л", title: "Низ-лево" },
    { id: "bc", label: "Н-Ц", title: "Низ-центр" },
    { id: "br", label: "Н-П", title: "Низ-право" }
  ];

  const SAMPLES = {
    short: "Привет! Как дела?",
    medium: "Сегодня тестируем новый конструктор пузырьков с уголками и слоями!",
    long: "Теперь длинные сообщения не ломают углы и украшения пузырька.\nКаждый уголок крепится к своему якорю, а рамка аккуратно растёт по высоте.\nМожно переносить строки через Shift+Enter!",
    unbroken: "ФЫВФЫВФВШПЩГАРШГФЗПРГШГРШАФПГШРЗФЫАГШРЫАФШТАШФЩТЩТШЫАФЩШТЫАФШЩТЗФЫАШЩТАЫФШТЩАФЫШТЩ"
  };

  function buildDemo9Slice() {
    const c = document.createElement("canvas");
    c.width = 96; c.height = 96;
    const ctx = c.getContext("2d");
    const r = 18;
    const path = (x, y, w, h, rad) => {
      ctx.beginPath();
      ctx.moveTo(x + rad, y);
      ctx.arcTo(x + w, y, x + w, y + h, rad);
      ctx.arcTo(x + w, y + h, x, y + h, rad);
      ctx.arcTo(x, y + h, x, y, rad);
      ctx.arcTo(x, y, x + w, y, rad);
      ctx.closePath();
    };
    ctx.fillStyle = "rgba(38, 43, 78, 0.94)";
    path(6, 6, 84, 84, r); ctx.fill();
    ctx.strokeStyle = "#9ca8f0"; ctx.lineWidth = 3;
    path(6, 6, 84, 84, r); ctx.stroke();
    ctx.fillStyle = "#f4c2f7";
    for (const [x, y] of [[15, 15], [81, 15], [15, 81], [81, 81]]) {
      ctx.beginPath(); ctx.arc(x, y, 2.5, 0, Math.PI * 2); ctx.fill();
    }
    return c.toDataURL("image/png");
  }
  const DEMO_9SLICE = buildDemo9Slice();

  const PRESETS = {
    night: {
      label: "Ночь", frame: "vector", bg: "#282d4d", alpha: 96, borderColor: "#8b95d6", borderWidth: 2,
      radius: 18, shadow: true, sliceInset: 24, tailStyle: "triangle", tailPos: "left",
      textColor: "#f3efff", fontSize: 14, padX: 16, padY: 11, maxWidth: 260,
      layers: [
        { id: "l1", name: "Блик-дуга", kind: "glare", color: "#9da8ec", anchor: "tl", offsetX: 8, offsetY: 6, size: 28, rotation: 0, opacity: 85, zIndex: "front", visible: true },
        { id: "l2", name: "Точка", kind: "dot", color: "#9da8ec", anchor: "tr", offsetX: -12, offsetY: 14, size: 16, rotation: 0, opacity: 80, zIndex: "front", visible: true }
      ]
    },
    classic: {
      label: "Классика", frame: "vector", bg: "#fff8ef", alpha: 98, borderColor: "#8c5e3c", borderWidth: 2,
      radius: 16, shadow: true, sliceInset: 24, tailStyle: "rounded", tailPos: "center",
      textColor: "#5c3924", fontSize: 14, padX: 16, padY: 11, maxWidth: 256,
      layers: [
        { id: "c1", name: "Искра", kind: "sparkle", color: "#eab308", anchor: "tr", offsetX: 8, offsetY: -8, size: 24, rotation: 10, opacity: 100, zIndex: "front", visible: true },
        { id: "c2", name: "Лапка", kind: "paw", color: "#d6a483", anchor: "bl", offsetX: 10, offsetY: -4, size: 20, rotation: -15, opacity: 45, zIndex: "back", visible: true }
      ]
    },
    neon: {
      label: "Неон", frame: "vector", bg: "#161224", alpha: 95, borderColor: "#f472b6", borderWidth: 2,
      radius: 14, shadow: true, sliceInset: 24, tailStyle: "triangle", tailPos: "left",
      textColor: "#fdf2f8", fontSize: 14, padX: 16, padY: 11, maxWidth: 264,
      layers: [
        { id: "n1", name: "Звезда", kind: "star", color: "#f472b6", anchor: "tl", offsetX: -10, offsetY: -10, size: 26, rotation: -15, opacity: 100, zIndex: "front", visible: true },
        { id: "n2", name: "Молния", kind: "bolt", color: "#38bdf8", anchor: "br", offsetX: 10, offsetY: 8, size: 24, rotation: 15, opacity: 95, zIndex: "front", visible: true }
      ]
    },
    comic: {
      label: "Комикс", frame: "vector", bg: "#ffffff", alpha: 100, borderColor: "#18181b", borderWidth: 3,
      radius: 8, shadow: true, sliceInset: 24, tailStyle: "triangle", tailPos: "left",
      textColor: "#18181b", fontSize: 14, padX: 16, padY: 10, maxWidth: 260,
      layers: [
        { id: "cm1", name: "Бум", kind: "burst", color: "#facc15", anchor: "tr", offsetX: 12, offsetY: -12, size: 30, rotation: 15, opacity: 100, zIndex: "front", visible: true }
      ]
    },
    glass: {
      label: "Стекло", frame: "vector", bg: "#312445", alpha: 76, borderColor: "#e9d5ff", borderWidth: 1,
      radius: 20, shadow: true, sliceInset: 24, tailStyle: "thought", tailPos: "center",
      textColor: "#faf5ff", fontSize: 14, padX: 18, padY: 12, maxWidth: 260,
      layers: [
        { id: "g1", name: "Сердце", kind: "heart", color: "#f9a8d4", anchor: "tr", offsetX: 8, offsetY: -8, size: 22, rotation: 15, opacity: 95, zIndex: "front", visible: true },
        { id: "g2", name: "Уголок", kind: "corner", color: "#e9d5ff", anchor: "tl", offsetX: 4, offsetY: 4, size: 22, rotation: 0, opacity: 65, zIndex: "front", visible: true }
      ]
    }
  };

  let spec = structuredClone(PRESETS.night);
  let activePreset = "night";
  let stageMode = "preview";
  let sampleKey = "medium";
  let previewText = SAMPLES.medium;
  let showGuides = false;
  let selectedId = spec.layers[0]?.id || null;
  let editingId = null;
  let dirty = false;
  let dragLayerIndex = null;

  const anchorLabel = id => (ANCHORS.find(a => a.id === id) || ANCHORS[0]).label;
  const rgba = (hex, pct) => {
    const clean = (hex || "#282d4d").replace("#", "");
    const r = parseInt(clean.slice(0, 2), 16) || 0;
    const g = parseInt(clean.slice(2, 4), 16) || 0;
    const b = parseInt(clean.slice(4, 6), 16) || 0;
    return `rgba(${r}, ${g}, ${b}, ${(pct / 100).toFixed(2)})`;
  };
  const layerImageSrc = data => !data ? DEMO_9SLICE : (data.startsWith("data:") ? data : `data:image/png;base64,${data}`);

  async function downscaleToDataUrl(file, maxSide) {
    if (file.size > 4 * 1024 * 1024) throw new Error("Файл слишком большой (макс. 4 МБ)");
    const bitmap = await createImageBitmap(file);
    try {
      const c = document.createElement("canvas");
      const ratio = Math.min(1, maxSide / Math.max(bitmap.width, bitmap.height));
      c.width = Math.max(1, Math.round(bitmap.width * ratio));
      c.height = Math.max(1, Math.round(bitmap.height * ratio));
      c.getContext("2d").drawImage(bitmap, 0, 0, c.width, c.height);
      return c.toDataURL("image/png");
    } finally {
      bitmap.close();
    }
  }

  function buildSaveSpec() {
    const out = {
      v: 1,
      frame: spec.frame,
      bg: spec.bg,
      alpha: spec.alpha,
      borderColor: spec.borderColor,
      borderWidth: spec.borderWidth,
      radius: spec.radius,
      shadow: !!spec.shadow,
      sliceInset: spec.sliceInset,
      tailStyle: spec.tailStyle,
      tailPos: spec.tailPos,
      textColor: spec.textColor,
      fontSize: spec.fontSize,
      padX: spec.padX,
      padY: spec.padY,
      maxWidth: spec.maxWidth,
      layers: spec.layers.map(l => {
        const item = {
          id: l.id, name: l.name, kind: l.kind, color: l.color,
          anchor: l.anchor, offsetX: l.offsetX, offsetY: l.offsetY,
          size: l.size, rotation: l.rotation, opacity: l.opacity,
          zIndex: l.zIndex, visible: !!l.visible
        };
        if (l.kind === "custom" && l.data) item.data = l.data;
        return item;
      })
    };
    if (spec.frame === "9slice" && spec.frameImage) out.frameImage = spec.frameImage;
    return out;
  }

  function updatePayloadBadge() {
    const size = JSON.stringify(buildSaveSpec()).length;
    const badge = byId("bc-payload-badge");
    badge.textContent = `~${size} Б / 24 КБ`;
    badge.style.color = size > 24000 ? "#ffb3bb" : "";
  }

  function renderPresets() {
    const bar = byId("bc-presets");
    bar.replaceChildren(...Object.entries(PRESETS).map(([key, preset]) => {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.textContent = preset.label;
      if (activePreset === key) btn.className = "primary";
      btn.onclick = () => {
        activePreset = key;
        spec = structuredClone(preset);
        selectedId = spec.layers[0]?.id || null;
        dirty = true;
        syncControls();
        renderAll();
      };
      return btn;
    }));
  }

  function anchorStyle(layer) {
    let pos = "";
    switch (layer.anchor) {
      case "tl": pos = `left:0;top:0;transform:translate(calc(-50% + ${layer.offsetX}px),calc(-50% + ${layer.offsetY}px)) rotate(${layer.rotation}deg)`; break;
      case "tc": pos = `left:50%;top:0;transform:translate(calc(-50% + ${layer.offsetX}px),calc(-50% + ${layer.offsetY}px)) rotate(${layer.rotation}deg)`; break;
      case "tr": pos = `right:0;top:0;transform:translate(calc(50% + ${layer.offsetX}px),calc(-50% + ${layer.offsetY}px)) rotate(${layer.rotation}deg)`; break;
      case "ml": pos = `left:0;top:50%;transform:translate(calc(-50% + ${layer.offsetX}px),calc(-50% + ${layer.offsetY}px)) rotate(${layer.rotation}deg)`; break;
      case "c": pos = `left:50%;top:50%;transform:translate(calc(-50% + ${layer.offsetX}px),calc(-50% + ${layer.offsetY}px)) rotate(${layer.rotation}deg)`; break;
      case "mr": pos = `right:0;top:50%;transform:translate(calc(50% + ${layer.offsetX}px),calc(-50% + ${layer.offsetY}px)) rotate(${layer.rotation}deg)`; break;
      case "bl": pos = `left:0;bottom:0;transform:translate(calc(-50% + ${layer.offsetX}px),calc(50% + ${layer.offsetY}px)) rotate(${layer.rotation}deg)`; break;
      case "bc": pos = `left:50%;bottom:0;transform:translate(calc(-50% + ${layer.offsetX}px),calc(50% + ${layer.offsetY}px)) rotate(${layer.rotation}deg)`; break;
      case "br": pos = `right:0;bottom:0;transform:translate(calc(50% + ${layer.offsetX}px),calc(50% + ${layer.offsetY}px)) rotate(${layer.rotation}deg)`; break;
    }
    return `${pos};width:${layer.size}px;height:${layer.size}px;opacity:${(layer.opacity / 100).toFixed(2)}`;
  }

  function startStickerDrag(event, layer) {
    event.preventDefault();
    event.stopPropagation();
    selectedId = layer.id;
    renderLayersList();
    renderInspector();

    const startX = event.clientX;
    const startY = event.clientY;
    const origX = layer.offsetX;
    const origY = layer.offsetY;
    const node = event.currentTarget;
    node.setPointerCapture?.(event.pointerId);

    const onMove = ev => {
      layer.offsetX = Math.max(-40, Math.min(40, Math.round(origX + ev.clientX - startX)));
      layer.offsetY = Math.max(-40, Math.min(40, Math.round(origY + ev.clientY - startY)));
      dirty = true;
      node.setAttribute("style", anchorStyle(layer));
      byId("bc-ox").value = layer.offsetX;
      byId("bc-ox-val").textContent = `${layer.offsetX}px`;
      byId("bc-oy").value = layer.offsetY;
      byId("bc-oy-val").textContent = `${layer.offsetY}px`;
      updatePayloadBadge();
    };
    const onUp = () => {
      window.removeEventListener("pointermove", onMove);
      window.removeEventListener("pointerup", onUp);
      renderBubble();
    };
    window.addEventListener("pointermove", onMove);
    window.addEventListener("pointerup", onUp);
  }

  function renderTail() {
    const tail = byId("bc-tail-preview");
    tail.innerHTML = "";
    if (spec.tailStyle === "none") { tail.hidden = true; return; }
    tail.hidden = false;
    tail.style.justifyContent = spec.tailPos === "center" ? "center" : (spec.tailPos === "right" ? "flex-end" : "flex-start");
    tail.style.paddingLeft = spec.tailPos === "left" ? "24px" : "0";
    tail.style.paddingRight = spec.tailPos === "right" ? "24px" : "0";

    const fill = spec.frame === "9slice" ? "#262b4e" : rgba(spec.bg, spec.alpha);
    const stroke = spec.frame === "9slice" ? "#9ca8f0" : (spec.borderWidth > 0 ? spec.borderColor : "none");
    const sw = spec.frame === "9slice" ? 2 : spec.borderWidth;

    if (spec.tailStyle === "triangle") {
      tail.innerHTML = `<svg width="24" height="14" viewBox="0 0 24 14" style="margin-top:-${Math.max(1, sw)}px"><path d="M2 0 L12 12 L22 0 Z" fill="${fill}"/>${sw > 0 ? `<path d="M2 0 L12 12 L22 0" fill="none" stroke="${stroke}" stroke-width="${sw}" stroke-linejoin="round"/>` : ""}</svg>`;
    } else if (spec.tailStyle === "rounded") {
      tail.innerHTML = `<svg width="26" height="14" viewBox="0 0 26 14" style="margin-top:-${Math.max(1, sw)}px"><path d="M2 0 C7 2 10 12 13 12 C16 12 19 2 24 0 Z" fill="${fill}"/>${sw > 0 ? `<path d="M2 0 C7 2 10 12 13 12 C16 12 19 2 24 0" fill="none" stroke="${stroke}" stroke-width="${sw}" stroke-linecap="round"/>` : ""}</svg>`;
    } else if (spec.tailStyle === "thought") {
      tail.innerHTML = `<svg width="28" height="18" viewBox="0 0 28 18" style="margin-top:2px"><circle cx="14" cy="5" r="4" fill="${fill}" stroke="${stroke}" stroke-width="${Math.min(2, sw || 1.5)}"/><circle cx="10" cy="14" r="2.3" fill="${fill}" stroke="${stroke}" stroke-width="${Math.min(2, sw || 1.5)}"/></svg>`;
    }
  }

  function renderBubble() {
    const shell = byId("bc-bubble-shell");
    const bg = byId("bc-bubble-bg");
    const textEl = byId("bc-text-preview");
    const inputEl = byId("bc-text-input");
    const backBox = byId("bc-layers-back");
    const frontBox = byId("bc-layers-front");
    const guides = byId("bc-guides-overlay");

    shell.style.maxWidth = `${spec.maxWidth}px`;
    shell.style.width = stageMode === "input" ? `${Math.min(spec.maxWidth, 250)}px` : "auto";

    if (spec.frame === "9slice") {
      const inset = spec.sliceInset;
      bg.style.backgroundColor = "transparent";
      bg.style.borderRadius = "0px";
      bg.style.borderStyle = "solid";
      bg.style.borderWidth = `${inset}px`;
      bg.style.borderColor = "transparent";
      bg.style.borderImageSource = `url("${layerImageSrc(spec.frameImage)}")`;
      bg.style.borderImageSlice = `${inset} fill`;
      bg.style.borderImageRepeat = "stretch";
      bg.style.boxShadow = spec.shadow ? "0 10px 26px rgba(0,0,0,0.36)" : "none";
      const px = Math.max(2, spec.padX - Math.round(inset * 0.55));
      const py = Math.max(2, spec.padY - Math.round(inset * 0.55));
      bg.style.padding = `${py}px ${px}px`;
    } else {
      bg.style.borderImageSource = "none";
      bg.style.borderImageSlice = "";
      bg.style.borderImageRepeat = "";
      bg.style.backgroundColor = rgba(spec.bg, spec.alpha);
      bg.style.borderStyle = "solid";
      bg.style.borderWidth = `${spec.borderWidth}px`;
      bg.style.borderColor = spec.borderColor;
      bg.style.borderRadius = `${spec.radius}px`;
      bg.style.padding = `${spec.padY}px ${spec.padX}px`;
      bg.style.boxShadow = spec.shadow ? (spec.borderColor === "#18181b" && spec.borderWidth >= 3 ? "4px 4px 0 #18181b" : "0 10px 26px rgba(0,0,0,0.36)") : "none";
    }

    textEl.style.color = spec.textColor;
    textEl.style.fontSize = `${spec.fontSize}px`;
    inputEl.style.color = spec.textColor;
    inputEl.style.fontSize = `${spec.fontSize}px`;

    textEl.hidden = stageMode !== "preview";
    inputEl.hidden = stageMode !== "input";
    if (stageMode === "preview") textEl.textContent = previewText;
    else { inputEl.style.height = "auto"; inputEl.style.height = `${Math.min(160, Math.max(24, inputEl.scrollHeight))}px`; }

    renderTail();

    backBox.replaceChildren();
    frontBox.replaceChildren();
    for (const layer of spec.layers) {
      if (!layer.visible) continue;
      const node = document.createElement("div");
      node.className = "bc-sticker-node";
      node.dataset.selected = String(layer.id === selectedId);
      node.setAttribute("style", anchorStyle(layer));
      if (layer.kind === "custom" && layer.data) {
        const img = document.createElement("img");
        img.src = layerImageSrc(layer.data);
        img.alt = layer.name;
        node.append(img);
      } else {
        node.innerHTML = (STICKERS[layer.kind] || STICKERS.star).svg(layer.color);
      }
      node.addEventListener("pointerdown", ev => startStickerDrag(ev, layer));
      (layer.zIndex === "back" ? backBox : frontBox).append(node);
    }

    guides.hidden = !showGuides;
    if (showGuides) {
      const inset = spec.frame === "9slice" ? spec.sliceInset : Math.min(20, Math.max(10, spec.radius || 12));
      const pts = [
        ["tl", "0%", "0%"], ["tc", "50%", "0%"], ["tr", "100%", "0%"],
        ["ml", "0%", "50%"], ["c", "50%", "50%"], ["mr", "100%", "50%"],
        ["bl", "0%", "100%"], ["bc", "50%", "100%"], ["br", "100%", "100%"]
      ];
      const sel = spec.layers.find(l => l.id === selectedId);
      guides.innerHTML = `
        <div style="position:absolute;inset:0;border:1px dashed #67e8f9aa;border-radius:${spec.frame === "9slice" ? 0 : spec.radius}px"></div>
        <div style="position:absolute;left:${inset}px;top:0;bottom:0;border-left:1px dashed #f472b699"></div>
        <div style="position:absolute;right:${inset}px;top:0;bottom:0;border-right:1px dashed #f472b699"></div>
        <div style="position:absolute;top:${inset}px;left:0;right:0;border-top:1px dashed #f472b699"></div>
        <div style="position:absolute;bottom:${inset}px;left:0;right:0;border-bottom:1px dashed #f472b699"></div>
        ${pts.map(([id, x, y]) => `<div style="position:absolute;left:${x};top:${y};transform:translate(-50%,-50%);width:${sel?.anchor === id ? 9 : 6}px;height:${sel?.anchor === id ? 9 : 6}px;border-radius:99px;background:${sel?.anchor === id ? "#f472b6" : "#38bdf8"};border:1px solid #fff"></div>`).join("")}
      `;
    }
    updatePayloadBadge();
  }

  function moveLayer(fromIndex, toIndex) {
    if (fromIndex === toIndex || toIndex < 0 || toIndex >= spec.layers.length) return;
    const [item] = spec.layers.splice(fromIndex, 1);
    spec.layers.splice(toIndex, 0, item);
    dirty = true;
    renderLayersList();
    renderBubble();
  }

  function renderLayersList() {
    const list = byId("bc-layers-list");
    byId("bc-layers-count").textContent = `${spec.layers.length}/12`;
    list.replaceChildren();
    if (!spec.layers.length) {
      const p = document.createElement("p");
      p.textContent = "Нет слоёв. Добавьте уголок или стикер ниже.";
      list.append(p);
      return;
    }

    spec.layers.forEach((layer, index) => {
      const row = document.createElement("div");
      row.className = "bc-layer-row";
      row.draggable = true;
      row.setAttribute("aria-selected", String(layer.id === selectedId));
      row.onclick = () => { selectedId = layer.id; renderLayersList(); renderInspector(); renderBubble(); };

      row.ondragstart = ev => { dragLayerIndex = index; ev.dataTransfer.effectAllowed = "move"; };
      row.ondragover = ev => { ev.preventDefault(); row.dataset.dragOver = "true"; };
      row.ondragleave = () => { delete row.dataset.dragOver; };
      row.ondrop = ev => {
        ev.preventDefault();
        delete row.dataset.dragOver;
        if (dragLayerIndex !== null) moveLayer(dragLayerIndex, index);
        dragLayerIndex = null;
      };
      row.ondragend = () => { dragLayerIndex = null; };

      const handle = document.createElement("span");
      handle.className = "bc-drag-handle";
      handle.textContent = "⋮⋮";
      handle.title = "Перетащите для изменения порядка слоёв";

      const eye = document.createElement("button");
      eye.type = "button";
      eye.textContent = layer.visible ? "👁" : "—";
      eye.title = layer.visible ? "Скрыть" : "Показать";
      eye.onclick = ev => { ev.stopPropagation(); layer.visible = !layer.visible; dirty = true; renderLayersList(); renderBubble(); };

      const name = document.createElement("strong");
      name.textContent = layer.name;
      if (!layer.visible) name.style.opacity = ".45";

      const moveBox = document.createElement("div");
      moveBox.style.display = "flex"; moveBox.style.gap = "2px";
      const up = document.createElement("button");
      up.type = "button"; up.textContent = "↑"; up.title = "Выше в списке"; up.disabled = index === 0;
      up.onclick = ev => { ev.stopPropagation(); moveLayer(index, index - 1); };
      const down = document.createElement("button");
      down.type = "button"; down.textContent = "↓"; down.title = "Ниже в списке"; down.disabled = index === spec.layers.length - 1;
      down.onclick = ev => { ev.stopPropagation(); moveLayer(index, index + 1); };
      moveBox.append(up, down);

      const badge = document.createElement("span");
      badge.className = "bc-anchor-badge";
      badge.textContent = anchorLabel(layer.anchor);

      const del = document.createElement("button");
      del.type = "button"; del.textContent = "×"; del.title = "Удалить";
      del.onclick = ev => {
        ev.stopPropagation();
        spec.layers = spec.layers.filter(l => l.id !== layer.id);
        if (selectedId === layer.id) selectedId = spec.layers[0]?.id || null;
        dirty = true;
        renderLayersList(); renderInspector(); renderBubble();
      };

      row.append(handle, eye, name, moveBox, badge, del);
      list.append(row);
    });
  }

  function renderPalette() {
    const pal = byId("bc-sticker-palette");
    pal.replaceChildren();
    for (const key of ["glare", "star", "heart", "sparkle", "crown", "paw", "corner", "bolt"]) {
      const def = STICKERS[key];
      const btn = document.createElement("button");
      btn.type = "button";
      btn.innerHTML = `${def.svg(spec.borderColor || "#e6acf6")}<span>${def.name}</span>`;
      btn.onclick = () => {
        if (spec.layers.length >= 12) { byId("bc-status").textContent = "Не более 12 слоёв."; return; }
        const id = "st_" + Math.random().toString(36).slice(2, 7);
        spec.layers.push({
          id, name: def.name, kind: key,
          color: spec.borderColor === "#18181b" ? "#facc15" : spec.borderColor,
          anchor: "tr", offsetX: 6, offsetY: -6, size: 24,
          rotation: 0, opacity: 95, zIndex: "front", visible: true
        });
        selectedId = id;
        dirty = true;
        renderLayersList(); renderInspector(); renderBubble();
      };
      pal.append(btn);
    }
  }

  function renderInspector() {
    const layer = spec.layers.find(l => l.id === selectedId);
    byId("bc-inspector-empty").hidden = !!layer;
    byId("bc-inspector-fields").hidden = !layer;
    byId("bc-selected-name").textContent = layer ? layer.name : "";
    if (!layer) return;

    byId("bc-anchor-grid").replaceChildren(...ANCHORS.map(a => {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.title = a.title;
      btn.textContent = a.label;
      btn.setAttribute("aria-pressed", String(layer.anchor === a.id));
      btn.onclick = () => {
        layer.anchor = a.id;
        dirty = true;
        renderLayersList(); renderInspector(); renderBubble();
      };
      return btn;
    }));

    byId("bc-layer-color").value = layer.color || "#ffffff";
    byId("bc-layer-color").disabled = layer.kind === "custom";
    byId("bc-layer-z").value = layer.zIndex;
    byId("bc-ox").value = layer.offsetX; byId("bc-ox-val").textContent = `${layer.offsetX}px`;
    byId("bc-oy").value = layer.offsetY; byId("bc-oy-val").textContent = `${layer.offsetY}px`;
    byId("bc-lsize").value = layer.size; byId("bc-lsize-val").textContent = `${layer.size}px`;
    byId("bc-lrot").value = layer.rotation; byId("bc-lrot-val").textContent = `${layer.rotation}°`;
    byId("bc-lop").value = layer.opacity; byId("bc-lop-val").textContent = `${layer.opacity}%`;
  }

  function syncControls() {
    const isVec = spec.frame !== "9slice";
    byId("bc-vector-fields").hidden = !isVec;
    byId("bc-9slice-fields").hidden = isVec;
    byId("bc-frame-vector").setAttribute("aria-pressed", String(isVec));
    byId("bc-frame-9slice").setAttribute("aria-pressed", String(!isVec));

    byId("bc-bg").value = spec.bg;
    byId("bc-border-color").value = spec.borderColor;
    byId("bc-alpha").value = spec.alpha; byId("bc-alpha-val").textContent = `${spec.alpha}%`;
    byId("bc-bw").value = spec.borderWidth; byId("bc-bw-val").textContent = `${spec.borderWidth}px`;
    byId("bc-radius").value = spec.radius; byId("bc-radius-val").textContent = `${spec.radius}px`;
    byId("bc-shadow").checked = !!spec.shadow;
    byId("bc-slice").value = spec.sliceInset; byId("bc-slice-val").textContent = `${spec.sliceInset}px`;
    byId("bc-tail-style").value = spec.tailStyle;
    byId("bc-tail-pos").value = spec.tailPos;
    byId("bc-text-color").value = spec.textColor;
    byId("bc-font").value = spec.fontSize; byId("bc-font-val").textContent = `${spec.fontSize}px`;
    byId("bc-padx").value = spec.padX; byId("bc-padx-val").textContent = `${spec.padX}px`;
    byId("bc-pady").value = spec.padY; byId("bc-pady-val").textContent = `${spec.padY}px`;
    byId("bc-width").value = spec.maxWidth; byId("bc-width-val").textContent = `${spec.maxWidth}px`;
  }

  function renderAll() {
    renderPresets();
    renderLayersList();
    renderPalette();
    renderInspector();
    renderBubble();
  }

  // Bind controls
  byId("bc-frame-vector").onclick = () => { spec.frame = "vector"; dirty = true; syncControls(); renderBubble(); };
  byId("bc-frame-9slice").onclick = () => { spec.frame = "9slice"; dirty = true; syncControls(); renderBubble(); };
  byId("bc-demo-9slice").onclick = () => { delete spec.frameImage; dirty = true; renderBubble(); };

  byId("bc-upload-9slice").onchange = async ev => {
    const file = ev.target.files?.[0]; ev.target.value = "";
    if (!file) return;
    try {
      spec.frameImage = await downscaleToDataUrl(file, 160);
      dirty = true;
      renderBubble();
    } catch (err) { byId("bc-status").textContent = err.message; }
  };

  byId("bc-sticker-upload").onchange = async ev => {
    const file = ev.target.files?.[0]; ev.target.value = "";
    if (!file) return;
    if (spec.layers.length >= 12) { byId("bc-status").textContent = "Не более 12 слоёв."; return; }
    try {
      const data = await downscaleToDataUrl(file, 96);
      const id = "img_" + Math.random().toString(36).slice(2, 7);
      spec.layers.push({
        id, name: file.name.replace(/\.[^.]+$/, "").slice(0, 14) || "Стикер",
        kind: "custom", color: "#ffffff", data,
        anchor: "tr", offsetX: 6, offsetY: -6, size: 28,
        rotation: 0, opacity: 100, zIndex: "front", visible: true
      });
      selectedId = id;
      dirty = true;
      renderLayersList(); renderInspector(); renderBubble();
    } catch (err) { byId("bc-status").textContent = err.message; }
  };

  for (const [id, key, outId, unit] of [
    ["bc-alpha", "alpha", "bc-alpha-val", "%"],
    ["bc-bw", "borderWidth", "bc-bw-val", "px"],
    ["bc-radius", "radius", "bc-radius-val", "px"],
    ["bc-slice", "sliceInset", "bc-slice-val", "px"],
    ["bc-font", "fontSize", "bc-font-val", "px"],
    ["bc-padx", "padX", "bc-padx-val", "px"],
    ["bc-pady", "padY", "bc-pady-val", "px"],
    ["bc-width", "maxWidth", "bc-width-val", "px"]
  ]) {
    byId(id).oninput = e => {
      spec[key] = Number(e.target.value);
      byId(outId).textContent = `${spec[key]}${unit}`;
      dirty = true;
      renderBubble();
    };
  }
  byId("bc-bg").oninput = e => { spec.bg = e.target.value; dirty = true; renderBubble(); };
  byId("bc-border-color").oninput = e => { spec.borderColor = e.target.value; dirty = true; renderPalette(); renderBubble(); };
  byId("bc-text-color").oninput = e => { spec.textColor = e.target.value; dirty = true; renderBubble(); };
  byId("bc-shadow").onchange = e => { spec.shadow = e.target.checked; dirty = true; renderBubble(); };
  byId("bc-tail-style").onchange = e => { spec.tailStyle = e.target.value; dirty = true; renderBubble(); };
  byId("bc-tail-pos").onchange = e => { spec.tailPos = e.target.value; dirty = true; renderBubble(); };

  // Layer inspector inputs
  byId("bc-layer-color").oninput = e => {
    const l = spec.layers.find(x => x.id === selectedId); if (!l) return;
    l.color = e.target.value; dirty = true; renderBubble();
  };
  byId("bc-layer-z").onchange = e => {
    const l = spec.layers.find(x => x.id === selectedId); if (!l) return;
    l.zIndex = e.target.value; dirty = true; renderBubble();
  };
  for (const [id, key, outId, unit] of [
    ["bc-ox", "offsetX", "bc-ox-val", "px"],
    ["bc-oy", "offsetY", "bc-oy-val", "px"],
    ["bc-lsize", "size", "bc-lsize-val", "px"],
    ["bc-lrot", "rotation", "bc-lrot-val", "°"],
    ["bc-lop", "opacity", "bc-lop-val", "%"]
  ]) {
    byId(id).oninput = e => {
      const l = spec.layers.find(x => x.id === selectedId); if (!l) return;
      l[key] = Number(e.target.value);
      byId(outId).textContent = `${l[key]}${unit}`;
      dirty = true;
      renderBubble();
    };
  }

  // Stage preview/input toggle & samples
  const setStageMode = next => {
    stageMode = next;
    byId("bc-mode-preview").setAttribute("aria-pressed", String(next === "preview"));
    byId("bc-mode-input").setAttribute("aria-pressed", String(next === "input"));
    byId("bc-samples").hidden = next === "input";
    if (next === "input") {
      const ta = byId("bc-text-input");
      if (!ta.value) ta.value = "Привет! Теперь можно писать\nв несколько строк внутри пузырька ✨";
      setTimeout(() => ta.focus(), 20);
    }
    renderBubble();
  };
  byId("bc-mode-preview").onclick = () => setStageMode("preview");
  byId("bc-mode-input").onclick = () => setStageMode("input");
  byId("bc-guides").onchange = e => { showGuides = e.target.checked; renderBubble(); };
  document.querySelectorAll("[data-bc-sample]").forEach(btn => {
    btn.onclick = () => {
      sampleKey = btn.dataset.bcSample;
      previewText = SAMPLES[sampleKey];
      document.querySelectorAll("[data-bc-sample]").forEach(b => b.setAttribute("aria-pressed", String(b === btn)));
      renderBubble();
    };
  });
  byId("bc-text-input").oninput = () => renderBubble();

  async function saveBubbleDesign(asNew = false) {
    const btn = asNew ? byId("bc-save-new") : byId("bc-save");
    const otherBtn = asNew ? byId("bc-save") : byId("bc-save-new");
    btn.disabled = true;
    otherBtn.disabled = true;
    byId("bc-status").textContent = "Сохраняем…";
    try {
      const targetId = asNew ? null : editingId;
      const customName = byId("bc-name").value.trim();
      const res = await perform("bubble-design-save", {
        design: buildSaveSpec(),
        id: targetId,
        name: customName,
        saveToLibrary: true
      }, false);
      if (res?.bubbleDesign) {
        spec = structuredClone(res.bubbleDesign);
        editingId = res.activeBubbleId || null;
        const activeItem = (res.savedBubbles || []).find(item => item.id === editingId);
        if (activeItem) byId("bc-name").value = activeItem.name;
        dirty = false;
        syncControls();
        renderAll();
        byId("bc-status").textContent = asNew ? "Сохранён как новый пузырёк." : "Пузырёк сохранён и выбран для комнаты.";
      }
    } catch (err) {
      byId("bc-status").textContent = err.message || "Не удалось сохранить пузырёк.";
    } finally {
      btn.disabled = false;
      otherBtn.disabled = false;
    }
  }
  byId("bc-save").onclick = () => saveBubbleDesign(false);
  byId("bc-save-new").onclick = () => saveBubbleDesign(true);

  function matchesPreset(design, preset) {
    if (!design || !preset) return false;
    if ((design.frame || "vector") !== preset.frame || design.bg !== preset.bg ||
        design.borderColor !== preset.borderColor || design.borderWidth !== preset.borderWidth ||
        design.radius !== preset.radius || design.tailStyle !== preset.tailStyle ||
        design.textColor !== preset.textColor) return false;
    const dl = design.layers || [];
    const pl = preset.layers || [];
    if (dl.length !== pl.length) return false;
    return dl.every((l, i) => l.kind === pl[i].kind && l.anchor === pl[i].anchor && l.color === pl[i].color);
  }

  function buildMiniBubblePreview(itemSpec) {
    const stage = document.createElement("span");
    stage.className = "mini-bubble-stage";
    const shell = document.createElement("span");
    shell.className = "mini-bubble-shell";

    const back = document.createElement("span");
    back.className = "mini-bubble-layers back";
    const box = document.createElement("span");
    box.className = "mini-bubble-box";
    box.textContent = "Привет!";

    if (itemSpec.frame === "9slice") {
      const inset = Math.max(4, Math.round((itemSpec.sliceInset || 24) * 0.45));
      box.style.borderStyle = "solid";
      box.style.borderWidth = `${inset}px`;
      box.style.borderColor = "transparent";
      box.style.borderImageSource = `url("${layerImageSrc(itemSpec.frameImage)}")`;
      box.style.borderImageSlice = `${itemSpec.sliceInset || 24} fill`;
      box.style.borderImageRepeat = "stretch";
      box.style.padding = "2px 8px";
    } else {
      box.style.backgroundColor = rgba(itemSpec.bg, itemSpec.alpha ?? 96);
      box.style.borderStyle = "solid";
      box.style.borderWidth = `${Math.min(3, itemSpec.borderWidth ?? 2)}px`;
      box.style.borderColor = itemSpec.borderColor || "#8b95d6";
      box.style.borderRadius = `${Math.round((itemSpec.radius ?? 18) * 0.72)}px`;
      if (itemSpec.shadow) {
        box.style.boxShadow = itemSpec.borderColor === "#18181b" && itemSpec.borderWidth >= 3
          ? "2px 2px 0 #18181b"
          : "0 4px 12px rgba(0,0,0,0.38)";
      }
    }
    box.style.color = itemSpec.textColor || "#f3efff";

    const front = document.createElement("span");
    front.className = "mini-bubble-layers front";
    for (const layer of (itemSpec.layers || [])) {
      if (layer.visible === false) continue;
      const st = document.createElement("span");
      st.className = "mini-bubble-sticker";
      const scaled = {
        ...layer,
        size: Math.max(9, Math.round((layer.size || 24) * 0.56)),
        offsetX: Math.round((layer.offsetX || 0) * 0.55),
        offsetY: Math.round((layer.offsetY || 0) * 0.55)
      };
      st.setAttribute("style", anchorStyle(scaled));
      if (layer.kind === "custom" && layer.data) {
        const img = document.createElement("img");
        img.src = layerImageSrc(layer.data);
        img.alt = "";
        st.append(img);
      } else {
        st.innerHTML = (STICKERS[layer.kind] || STICKERS.star).svg(layer.color || "#9da8ec");
      }
      (layer.zIndex === "back" ? back : front).append(st);
    }

    shell.append(back, box, front);

    if (itemSpec.tailStyle && itemSpec.tailStyle !== "none") {
      const tail = document.createElement("span");
      tail.className = "mini-bubble-tail";
      const pos = itemSpec.tailPos || "left";
      tail.style.justifyContent = pos === "center" ? "center" : (pos === "right" ? "flex-end" : "flex-start");
      tail.style.paddingLeft = pos === "left" ? "14px" : "0";
      tail.style.paddingRight = pos === "right" ? "14px" : "0";
      const fill = itemSpec.frame === "9slice" ? "#262b4e" : rgba(itemSpec.bg, itemSpec.alpha ?? 96);
      const stroke = itemSpec.frame === "9slice" ? "#9ca8f0" : (itemSpec.borderWidth > 0 ? itemSpec.borderColor : "none");
      const sw = itemSpec.frame === "9slice" ? 2 : Math.min(2.5, itemSpec.borderWidth ?? 2);
      if (itemSpec.tailStyle === "thought") {
        tail.innerHTML = `<svg width="16" height="10" viewBox="0 0 28 18"><circle cx="14" cy="5" r="4" fill="${fill}" stroke="${stroke}" stroke-width="${sw}"/><circle cx="10" cy="14" r="2.3" fill="${fill}" stroke="${stroke}" stroke-width="${sw}"/></svg>`;
      } else {
        tail.innerHTML = `<svg width="14" height="8" viewBox="0 0 24 14" style="margin-top:-${Math.max(1, sw)}px"><path d="M2 0 L12 12 L22 0 Z" fill="${fill}"/>${sw > 0 ? `<path d="M2 0 L12 12 L22 0" fill="none" stroke="${stroke}" stroke-width="${sw}" stroke-linejoin="round"/>` : ""}</svg>`;
      }
      shell.append(tail);
    }

    stage.append(shell);
    return stage;
  }

  window.renderSettingsBubblePresets = currentState => {
    const container = byId("settings-bubble-presets");
    if (!container || !currentState) return;
    const isConstructed = currentState.bubbleStyle === "constructed";
    const activeId = currentState.activeBubbleId || null;
    const savedList = Array.isArray(currentState.savedBubbles) ? currentState.savedBubbles : [];
    const matchedPreset = isConstructed && !activeId
      ? Object.keys(PRESETS).find(k => matchesPreset(currentState.bubbleDesign, PRESETS[k])) || null
      : null;
    const sig = JSON.stringify([currentState.bubbleStyle, activeId, matchedPreset, savedList]);
    if (container.dataset.signature === sig) return;
    container.dataset.signature = sig;

    const cards = Object.entries(PRESETS).map(([key, preset]) => {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.setAttribute("aria-pressed", String(matchedPreset === key));
      const label = document.createElement("small");
      label.textContent = preset.label;
      btn.append(buildMiniBubblePreview(preset), label);
      btn.onclick = async () => {
        activePreset = key;
        editingId = null;
        byId("bc-name").value = "";
        spec = structuredClone(preset);
        selectedId = spec.layers[0]?.id || null;
        dirty = false;
        syncControls();
        renderAll();
        await perform("bubble-design-save", { design: buildSaveSpec(), saveToLibrary: false }, false);
      };
      return btn;
    });

    for (const item of savedList) {
      const tile = document.createElement("div");
      tile.className = "bubble-tile";

      const selectBtn = document.createElement("button");
      selectBtn.type = "button";
      selectBtn.className = "bubble-select";
      selectBtn.setAttribute("aria-pressed", String(isConstructed && activeId === item.id));
      const label = document.createElement("small");
      label.textContent = item.name;
      selectBtn.append(buildMiniBubblePreview(item.spec), label);
      selectBtn.onclick = async () => {
        editingId = item.id;
        byId("bc-name").value = item.name;
        spec = structuredClone(item.spec);
        activePreset = "";
        selectedId = spec.layers[0]?.id || null;
        dirty = false;
        syncControls();
        renderAll();
        await perform("bubble-design-select", { id: item.id }, false);
      };

      const delBtn = document.createElement("button");
      delBtn.type = "button";
      delBtn.className = "bubble-remove";
      delBtn.textContent = "×";
      delBtn.title = `Удалить «${item.name}»`;
      delBtn.setAttribute("aria-label", `Удалить «${item.name}»`);
      delBtn.onclick = async ev => {
        ev.stopPropagation();
        if (editingId === item.id) {
          editingId = null;
          byId("bc-name").value = "";
        }
        await perform("bubble-design-delete", { id: item.id }, false);
      };

      tile.append(selectBtn, delBtn);
      cards.push(tile);
    }

    const addBtn = document.createElement("button");
    addBtn.type = "button";
    addBtn.className = "bubble-add";
    addBtn.textContent = "+";
    addBtn.title = "Создать новый пузырёк";
    addBtn.setAttribute("aria-label", "Создать новый пузырёк");
    addBtn.onclick = () => {
      editingId = null;
      byId("bc-name").value = "";
      dirty = true;
      byId("editor-tab").click();
      window.setEditorMode?.("bubble");
    };
    cards.push(addBtn);

    container.replaceChildren(...cards);
  };

  window.onBubbleConstructorModeChange = mode => {
    if (mode !== "bubble") return;
    const badge = byId("bc-pet-badge");
    if (badge) badge.textContent = (byId("nick")?.value || state?.nick || "").trim() || "Твой питомец";
    const modelName = byId("editor-model")?.value || byId("model")?.value || state?.model;
    if (modelName) {
      if (savedPreviews.has(modelName)) showPicture(savedPreviews.get(modelName));
      else preview(modelName);
    }
    if (!dirty && state) {
      const savedItem = (state.savedBubbles || []).find(item => item.id === state.activeBubbleId);
      if (savedItem) {
        editingId = savedItem.id;
        byId("bc-name").value = savedItem.name;
        spec = structuredClone(savedItem.spec);
        activePreset = "";
        selectedId = spec.layers[0]?.id || null;
        syncControls();
        renderAll();
      } else if (state.bubbleDesign) {
        editingId = null;
        spec = structuredClone(state.bubbleDesign);
        activePreset = "";
        selectedId = spec.layers[0]?.id || null;
        syncControls();
        renderAll();
      }
    }
  };

  syncControls();
  renderAll();
})();
