use super::*;
use bongocat_input::{CursorPosition, CursorViewport, MouseButton};
use serde_json::Value;
use std::{collections::HashMap, io::{self, BufRead}, sync::mpsc, thread, time::Instant};

struct Pet {
    runtime: RuntimeOwner,
    consumer: RenderConsumer,
    overlay: NativeOverlay,
    releases: BTreeMap<InputControl, Instant>,
    visible: bool,
    vertical_offset: i32,
}

impl Pet {
    fn open(path: &Path, x: i32, y: i32, scale: u16) -> Result<Self, OverlayError> {
        let root = path.parent().ok_or_else(|| OverlayError::new("missing model directory"))?;
        let parent = root.parent().ok_or_else(|| OverlayError::new("missing model parent"))?;
        let name = root.file_name().and_then(|v| v.to_str()).ok_or_else(|| OverlayError::new("invalid model folder"))?;
        let id = ModelId::parse(name).map_err(|e| OverlayError::new(e.to_string()))?;
        let model = PresetModelCatalog::open(parent, ModelPackageLimits::default())
            .and_then(|catalog| catalog.load(&id)).map_err(|e| OverlayError::new(e.to_string()))?;
        let (runtime, consumer) = RuntimeOwner::start_with_rendering(true, 64);
        let client = runtime.client();
        client.wait_for_revision(1, RUNTIME_TIMEOUT).ok_or_else(|| OverlayError::new("runtime startup timed out"))?;
        let (token, frame) = prepare_switch_frame(&client, &consumer, Arc::new(model), Arc::new(preview_input_bindings("standard")))?;
        let width = u32::from(scale) * 2;
        let height = u32::from(scale) * 8 / 5;
        let options = OverlaySessionOptions { click_through: true, keep_inside_screen: false,
            window_bounds: Some(OverlayWindowBounds::new(x, y, width, height)), ..Default::default() };
        let mut overlay = NativeOverlay::create(&frame, options, options.window_bounds, None, None)?;
        let mut actual = overlay.window.bounds()?;
        let vertical_offset = i32::try_from(height).unwrap_or(i32::MAX)
            - i32::try_from(actual.height).unwrap_or(i32::MAX);
        actual.x = x;
        actual.y = y.saturating_add(vertical_offset);
        overlay.window.set_origin(actual)?;
        overlay.draw(true)?;
        overlay.set_visible(true)?;
        report_model_commit(&client, &consumer, token, ModelCommitOutcome::Prepared)?;
        Ok(Self { runtime, consumer, overlay, releases: BTreeMap::new(), visible: true, vertical_offset })
    }

    fn edge(&self, control: InputControl, edge: InputEdge, now: Instant, started: Instant) {
        let _ = self.runtime.input_producer().publish(InputEvent::Edge {
            control, edge, source: InputSource::Capture,
            at: MonotonicMillis::new(now.duration_since(started).as_millis() as u64),
        });
    }

    fn command(&mut self, value: &Value, now: Instant, started: Instant) -> Result<(), OverlayError> {
        if let Some(name) = value.as_str() {
            let control = match name {
                "left" => InputControl::Key(PhysicalKey::KEY_A),
                "right" => InputControl::Mouse(MouseButton::Left),
                "mouse2" => InputControl::Mouse(MouseButton::Right),
                _ => return Ok(()),
            };
            self.edge(control, InputEdge::Down, now, started);
            self.releases.insert(control, now + Duration::from_millis(160));
        } else if let Some(args) = value.as_array() {
            if args.len() == 2 && args[0].is_number() && args[1].is_number() {
                let x = args[0].as_f64().unwrap_or(0.0).clamp(-1.0, 1.0);
                let y = args[1].as_f64().unwrap_or(0.0).clamp(-1.0, 1.0);
                let position = CursorPosition { x: (x + 1.0) * 500.0, y: (y + 1.0) * 500.0 };
                let viewport = CursorViewport { origin: CursorPosition { x: 0.0, y: 0.0 }, width: 1000.0, height: 1000.0 };
                if let Ok(sample) = CursorSample::new(position, viewport, MonotonicMillis::new(now.duration_since(started).as_millis() as u64)) {
                    let _ = self.runtime.cursor_producer().publish(sample);
                }
            } else if args.first().and_then(Value::as_str) == Some("position") && args.len() == 3 {
                let mut bounds = self.overlay.window.bounds()?;
                bounds.x = args[1].as_i64().unwrap_or(0) as i32;
                bounds.y = (args[2].as_i64().unwrap_or(0) as i32).saturating_add(self.vertical_offset);
                self.overlay.window.set_origin(bounds)?;
            } else if args.first().and_then(Value::as_str) == Some("visible") {
                self.visible = args.get(1).and_then(Value::as_bool).unwrap_or(true);
                self.overlay.set_visible(self.visible)?;
            } else if args.first().and_then(Value::as_str) == Some("opacity") {
                let alpha = args.get(1).and_then(Value::as_f64).unwrap_or(100.0).clamp(0.0,100.0) as f32 / 100.0;
                self.overlay.apply_presentation(alpha, true)?;
            }
        }
        Ok(())
    }

    fn tick(&mut self, now: Instant, started: Instant) -> Result<(), OverlayError> {
        let expired: Vec<_> = self.releases.iter().filter(|(_, deadline)| now >= **deadline).map(|(key,_)| *key).collect();
        for control in expired {
            self.edge(control, InputEdge::Up, now, started);
            self.releases.remove(&control);
        }
        if let Some(frame) = self.consumer.take_latest() {
            self.overlay.renderer.sync_frame(&frame)?;
        }
        if self.visible {
            self.overlay.window.ensure_topmost()?;
            self.overlay.draw(false)?;
        }
        Ok(())
    }

    fn close(self) {
        drop(self.overlay);
        let _ = self.runtime.shutdown(RUNTIME_TIMEOUT);
    }
}

pub fn run_party_worker() -> Result<(), OverlayError> {
    // Match the system-DPI-aware Python controller before creating any windows.
    let _ = unsafe { ::windows::Win32::UI::WindowsAndMessaging::SetProcessDPIAware() };
    let _com = ComApartment::initialize()?;
    let (sender, receiver) = mpsc::sync_channel::<Option<Value>>(128);
    thread::spawn(move || {
        for line in io::stdin().lock().lines() {
            let Ok(line) = line else { break };
            if let Ok(value) = serde_json::from_str::<Value>(&line) {
                if sender.send(Some(value)).is_err() { return; }
            }
        }
        let _ = sender.send(None);
    });
    let started = Instant::now();
    let mut pets = HashMap::<String, Pet>::new();
    loop {
        pump_window_messages();
        let now = Instant::now();
        for event in receiver.try_iter().take(128) {
            let Some(event) = event else {
                for (_, pet) in pets.drain() { pet.close(); }
                release_party_graphics();
                return Ok(());
            };
            let Some(items) = event.as_array() else { continue };
            if items.len() != 3 { continue; }
            let Some(id) = items[1].as_str() else { continue };
            match items[0].as_str() {
                Some("open") => {
                    let Some(v) = items[2].as_array() else { continue };
                    if v.len() < 3 || pets.len() >= 6 { continue; }
                    let (Some(path), Some(x), Some(y)) = (v[0].as_str(),v[1].as_i64(),v[2].as_i64()) else { continue };
                    let scale = v.get(3).and_then(Value::as_u64).unwrap_or(100).clamp(25,200) as u16;
                    match Pet::open(Path::new(path),x as i32,y as i32,scale) {
                        Ok(pet) => { if let Some(old) = pets.insert(id.to_owned(), pet) { old.close(); } }
                        Err(error) => eprintln!("Failed to load pet: {error}"),
                    }
                }
                Some("remove") => { if let Some(pet) = pets.remove(id) { pet.close(); } }
                Some("command") => { if let Some(pet) = pets.get_mut(id) { pet.command(&items[2], now, started)?; } }
                _ => {}
            }
        }
        for pet in pets.values_mut() { pet.tick(now, started)?; }
        thread::sleep(Duration::from_millis(33));
    }
}
