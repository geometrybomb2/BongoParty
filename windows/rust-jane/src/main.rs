#![cfg(windows)]
use image::{
    imageops::{overlay, resize, FilterType},
    RgbaImage,
};
use serde_json::Value;
use std::{
    collections::HashMap,
    ffi::c_void,
    io::{self, BufRead},
    path::{Path, PathBuf},
    ptr::null_mut,
    sync::{mpsc, Arc},
    thread,
    time::{Duration, Instant},
};
type Handle = *mut c_void;
#[repr(C)]
struct Point {
    x: i32,
    y: i32,
}
#[repr(C)]
struct Size {
    cx: i32,
    cy: i32,
}
#[repr(C)]
struct Blend {
    op: u8,
    flags: u8,
    alpha: u8,
    format: u8,
}
#[repr(C)]
struct Header {
    size: u32,
    width: i32,
    height: i32,
    planes: u16,
    bitcount: u16,
    compression: u32,
    size_image: u32,
    xppm: i32,
    yppm: i32,
    clr_used: u32,
    clr_important: u32,
}
#[repr(C)]
struct Info {
    header: Header,
    colors: [u32; 3],
}
#[repr(C)]
struct Msg {
    hwnd: Handle,
    msg: u32,
    wparam: usize,
    lparam: isize,
    time: u32,
    pt: Point,
    private: u32,
}
#[link(name = "user32")]
extern "system" {
    fn CreateWindowExW(
        ex: u32,
        class: *const u16,
        title: *const u16,
        style: u32,
        x: i32,
        y: i32,
        w: i32,
        h: i32,
        parent: Handle,
        menu: Handle,
        instance: Handle,
        param: Handle,
    ) -> Handle;
    fn SetProcessDPIAware() -> i32;
    fn GetForegroundWindow() -> Handle;
    fn GetWindow(hwnd: Handle, command: u32) -> Handle;
    fn GetWindowLongPtrW(hwnd: Handle, index: i32) -> isize;
    fn SetWindowPos(hwnd: Handle, after: Handle, x: i32, y: i32, w: i32, h: i32, flags: u32)
        -> i32;
    fn DestroyWindow(w: Handle) -> i32;
    fn ShowWindow(w: Handle, cmd: i32) -> i32;
    fn UpdateLayeredWindow(
        w: Handle,
        hdc: Handle,
        dst: *const Point,
        size: *const Size,
        src: Handle,
        origin: *const Point,
        key: u32,
        blend: *const Blend,
        flags: u32,
    ) -> i32;
    fn PeekMessageW(msg: *mut Msg, w: Handle, min: u32, max: u32, remove: u32) -> i32;
    fn TranslateMessage(msg: *const Msg) -> i32;
    fn DispatchMessageW(msg: *const Msg) -> isize;
}
#[link(name = "gdi32")]
extern "system" {
    fn CreateCompatibleDC(dc: Handle) -> Handle;
    fn DeleteDC(dc: Handle) -> i32;
    fn CreateDIBSection(
        dc: Handle,
        info: *const Info,
        usage: u32,
        bits: *mut *mut c_void,
        section: Handle,
        offset: u32,
    ) -> Handle;
    fn SelectObject(dc: Handle, obj: Handle) -> Handle;
    fn DeleteObject(obj: Handle) -> i32;
}
fn wide(s: &str) -> Vec<u16> {
    s.encode_utf16().chain(Some(0)).collect()
}
fn fail(s: &str) -> io::Error {
    io::Error::other(s)
}
fn load_png(path: &Path) -> io::Result<RgbaImage> {
    let meta = std::fs::metadata(path)?;
    if meta.len() == 0 || meta.len() > 5 * 1024 * 1024 {
        return Err(fail("invalid image file size"));
    }
    let (w, h) = image::ImageReader::open(path)?
        .with_guessed_format()?
        .into_dimensions()
        .map_err(io::Error::other)?;
    if w == 0 || h == 0 || w > 1024 || h > 1024 {
        return Err(fail("invalid image dimensions"));
    }
    image::open(path)
        .map(|i| i.into_rgba8())
        .map_err(io::Error::other)
}
struct Graphics {
    w: Handle,
    dc: Handle,
    bmp: Handle,
    old: Handle,
    bits: *mut u8,
    width: u32,
    height: u32,
    x: i32,
    y: i32,
    alpha: u8,
    visible: bool,
}
impl Graphics {
    fn new(x: i32, y: i32, width: u32, height: u32) -> io::Result<Self> {
        unsafe {
            let w = CreateWindowExW(
                0x80000 | 0x20 | 0x80 | 0x08000000 | 0x8,
                wide("STATIC").as_ptr(),
                wide("BongoParty Rust Sprite").as_ptr(),
                0x80000000,
                x,
                y,
                width as i32,
                height as i32,
                null_mut(),
                null_mut(),
                null_mut(),
                null_mut(),
            );
            if w.is_null() {
                return Err(fail("window creation failed"));
            }
            let dc = CreateCompatibleDC(null_mut());
            let info = Info {
                header: Header {
                    size: 40,
                    width: width as i32,
                    height: -(height as i32),
                    planes: 1,
                    bitcount: 32,
                    compression: 0,
                    size_image: 0,
                    xppm: 0,
                    yppm: 0,
                    clr_used: 0,
                    clr_important: 0,
                },
                colors: [0; 3],
            };
            let mut bits = null_mut();
            let bmp = CreateDIBSection(dc, &info, 0, &mut bits, null_mut(), 0);
            if dc.is_null() || bmp.is_null() || bits.is_null() {
                if !bmp.is_null() {
                    DeleteObject(bmp);
                }
                if !dc.is_null() {
                    DeleteDC(dc);
                }
                DestroyWindow(w);
                return Err(fail("bitmap creation failed"));
            }
            let old = SelectObject(dc, bmp);
            ShowWindow(w, 4);
            Ok(Self {
                w,
                dc,
                bmp,
                old,
                bits: bits.cast(),
                width,
                height,
                x,
                y,
                alpha: 255,
                visible: true,
            })
        }
    }
    fn ensure_topmost(&self) {
        // SAFETY: this only queries the foreground HWND and changes our own window.
        self.ensure_topmost_above(unsafe { GetForegroundWindow() });
    }

    fn ensure_topmost_above(&self, foreground: Handle) {
        unsafe {
            let topmost = GetWindowLongPtrW(self.w, -20) & 8 != 0;
            let mut covered = false;
            if !foreground.is_null()
                && foreground != self.w
                && GetWindowLongPtrW(foreground, -20) & 8 != 0
            {
                let mut next = foreground;
                for _ in 0..1024 {
                    next = GetWindow(next, 2); // GW_HWNDNEXT, from front to back.
                    if next.is_null() {
                        break;
                    }
                    if next == self.w {
                        covered = true;
                        break;
                    }
                }
            }
            if !topmost || covered {
                // Restore Z-order without moving, resizing or activating the window.
                SetWindowPos(self.w, (-1isize) as Handle, 0, 0, 0, 0, 0x0013);
            }
        }
    }

    fn present(&mut self, frame: &RgbaImage) -> io::Result<()> {
        unsafe {
            let dst =
                std::slice::from_raw_parts_mut(self.bits, (self.width * self.height * 4) as usize);
            for (p, d) in frame.pixels().zip(dst.chunks_exact_mut(4)) {
                let a = p[3] as u16;
                d[0] = ((p[2] as u16 * a + 127) / 255) as u8;
                d[1] = ((p[1] as u16 * a + 127) / 255) as u8;
                d[2] = ((p[0] as u16 * a + 127) / 255) as u8;
                d[3] = p[3];
            }
            let pos = Point {
                x: self.x,
                y: self.y,
            };
            let size = Size {
                cx: self.width as i32,
                cy: self.height as i32,
            };
            let zero = Point { x: 0, y: 0 };
            let blend = Blend {
                op: 0,
                flags: 0,
                alpha: self.alpha,
                format: 1,
            };
            if UpdateLayeredWindow(
                self.w,
                null_mut(),
                &pos,
                &size,
                self.dc,
                &zero,
                0,
                &blend,
                2,
            ) == 0
            {
                return Err(io::Error::last_os_error());
            }
            Ok(())
        }
    }
}
impl Drop for Graphics {
    fn drop(&mut self) {
        unsafe {
            DestroyWindow(self.w);
            SelectObject(self.dc, self.old);
            DeleteObject(self.bmp);
            DeleteDC(self.dc);
        }
    }
}
struct Decor {
    image: RgbaImage,
    x: i64,
    y: i64,
    front: bool,
    trigger: String,
}
struct Art {
    layers: HashMap<String, RgbaImage>,
    decor: Vec<Decor>,
    width: u32,
    height: u32,
}
impl Art {
    fn load(path: &Path, width: u32, height: u32) -> io::Result<Self> {
        let dir = path.parent().ok_or_else(|| fail("invalid model"))?;
        let man: Value =
            serde_json::from_slice(&std::fs::read(dir.join("bongoparty-sprite.json"))?)
                .map_err(io::Error::other)?;
        let map = man
            .get("frames")
            .and_then(Value::as_object)
            .ok_or_else(|| fail("missing frames"))?;
        let needed = [
            "upper",
            "desk",
            "keyboard",
            "mouse_rest",
            "mouse_left",
            "mouse_right",
            "hand_mouse_rest",
            "hand_mouse_press",
            "hand_mouse_left",
            "hand_mouse_right",
            "hand_key_rest",
            "hand_key_press",
            "half_R",
            "half_L",
            "closed_R",
            "closed_L",
        ];
        let mut layers = HashMap::new();
        for name in needed {
            let f = map
                .get(name)
                .and_then(Value::as_str)
                .ok_or_else(|| fail("missing frame"))?;
            if !f.starts_with("bongoparty-layers/") || f.contains("..") || !f.ends_with(".png") {
                return Err(fail("invalid image path"));
            }
            let img = load_png(&dir.join(f))?;
            if img.width() == 0 || img.height() == 0 || img.width() > 1024 || img.height() > 1024 {
                return Err(fail("invalid image size"));
            }
            let ratio =
                (width as f64 / img.width() as f64).min(height as f64 / img.height() as f64);
            let w = ((img.width() as f64 * ratio).round() as u32).max(1);
            let h = ((img.height() as f64 * ratio).round() as u32).max(1);
            let small = resize(&img, w, h, FilterType::Lanczos3);
            let mut full = RgbaImage::new(width, height);
            overlay(
                &mut full,
                &small,
                ((width - w) / 2) as i64,
                (height - h) as i64,
            );
            layers.insert(name.to_string(), full);
        }
        let mut decor = Vec::new();
        let manifest = dir.join("bongoparty.layers.json");
        if manifest.is_file() {
            let value: Value =
                serde_json::from_slice(&std::fs::read(manifest)?).map_err(io::Error::other)?;
            let records = value
                .as_array()
                .or_else(|| value.get("layers").and_then(Value::as_array))
                .ok_or_else(|| fail("invalid decorations"))?;
            if records.len() > 16 {
                return Err(fail("too many decorations"));
            }
            for item in records {
                let file = item
                    .get("file")
                    .and_then(Value::as_str)
                    .ok_or_else(|| fail("invalid decoration"))?;
                if !file.starts_with("bongoparty-layers/")
                    || file.contains("..")
                    || !file.ends_with(".png")
                {
                    return Err(fail("invalid decoration path"));
                }
                let side = item.get("side").and_then(Value::as_str).unwrap_or("");
                let trigger = item.get("trigger").and_then(Value::as_str).unwrap_or("");
                let x = item.get("x").and_then(Value::as_f64).unwrap_or(-1.);
                let y = item.get("y").and_then(Value::as_f64).unwrap_or(-1.);
                let scale = item.get("scale").and_then(Value::as_f64).unwrap_or(-1.);
                if !["front", "back"].contains(&side)
                    || !["always", "move", "press"].contains(&trigger)
                    || !(0.0..=1.0).contains(&x)
                    || !(0.0..=1.0).contains(&y)
                    || !(0.05..=2.0).contains(&scale)
                {
                    return Err(fail("invalid decoration settings"));
                }
                let source = load_png(&dir.join(file))?;
                if source.width() == 0
                    || source.height() == 0
                    || source.width() > 1024
                    || source.height() > 1024
                {
                    return Err(fail("invalid decoration size"));
                }
                let w = ((width as f64 * scale).round() as u32).max(1);
                let h = ((w as f64 * source.height() as f64 / source.width() as f64).round()
                    as u32)
                    .max(1);
                let px = (width as f64 * x - w as f64 / 2.).round() as i64;
                let py = (height as f64 * y - h as f64 / 2.).round() as i64;
                if h > height.saturating_mul(4) {
                    let top = (-py).max(0).min(h as i64);
                    let bottom = ((height as i64 - py).max(0)).min(h as i64);
                    if bottom <= top {
                        continue;
                    }
                    let sy = ((top as f64 * source.height() as f64 / h as f64).floor() as u32)
                        .min(source.height() - 1);
                    let ey = ((bottom as f64 * source.height() as f64 / h as f64).ceil() as u32)
                        .min(source.height());
                    let cropped =
                        image::imageops::crop_imm(&source, 0, sy, source.width(), (ey - sy).max(1))
                            .to_image();
                    let image = resize(&cropped, w, (bottom - top) as u32, FilterType::Lanczos3);
                    decor.push(Decor {
                        image,
                        x: px,
                        y: py + top,
                        front: side == "front",
                        trigger: trigger.to_string(),
                    });
                } else {
                    let image = resize(&source, w, h, FilterType::Lanczos3);
                    decor.push(Decor {
                        image,
                        x: px,
                        y: py,
                        front: side == "front",
                        trigger: trigger.to_string(),
                    });
                }
            }
        }
        Ok(Self {
            layers,
            decor,
            width,
            height,
        })
    }
    fn compose(&self, eye: &str, keyboard: bool, mouse: bool, x: f64, moving: bool) -> RgbaImage {
        let mut img = RgbaImage::new(self.width, self.height);
        for d in &self.decor {
            if !d.front
                && (d.trigger == "always"
                    || d.trigger == "move" && moving
                    || d.trigger == "press" && (keyboard || mouse))
            {
                overlay(&mut img, &d.image, d.x, d.y)
            }
        }
        overlay(&mut img, &self.layers["upper"], 0, 0);
        if eye != "open" {
            for side in ["R", "L"] {
                overlay(&mut img, &self.layers[&format!("{eye}_{side}")], 0, 0)
            }
        }
        let direction = if mouse {
            "rest"
        } else if x < -0.35 {
            "left"
        } else if x > 0.35 {
            "right"
        } else {
            "rest"
        };
        let mh = if mouse { "press" } else { direction };
        let kh = if keyboard { "press" } else { "rest" };
        for n in [
            "desk".to_string(),
            "keyboard".to_string(),
            format!("mouse_{direction}"),
            format!("hand_mouse_{mh}"),
            format!("hand_key_{kh}"),
        ] {
            overlay(&mut img, &self.layers[&n], 0, 0)
        }
        for d in &self.decor {
            if d.front
                && (d.trigger == "always"
                    || d.trigger == "move" && moving
                    || d.trigger == "press" && (keyboard || mouse))
            {
                overlay(&mut img, &d.image, d.x, d.y)
            }
        }
        img
    }
}
struct Pet {
    g: Graphics,
    art: Arc<Art>,
    x: f64,
    y: f64,
    keyboard: Instant,
    mouse: Instant,
    moving: Instant,
    next_topmost: Instant,
    last: Option<(u8, bool, bool, bool, i8, u8, i32, i32)>,
}
impl Pet {
    fn command(&mut self, v: &Value, now: Instant) {
        if let Some(s) = v.as_str() {
            if s == "left" {
                self.keyboard = now + Duration::from_millis(160)
            } else if s == "right" || s == "mouse2" {
                self.mouse = now + Duration::from_millis(160)
            }
        } else if let Some(a) = v.as_array() {
            if a.len() == 2 && a[0].is_number() {
                let x = a[0].as_f64().unwrap_or(0.0).clamp(-1.0, 1.0);
                let y = a[1].as_f64().unwrap_or(0.0).clamp(-1.0, 1.0);
                if (x, y) != (self.x, self.y) {
                    self.moving = now + Duration::from_millis(300)
                }
                self.x = x;
                self.y = y
            } else if let Some(op) = a.first().and_then(Value::as_str) {
                match op {
                    "position" if a.len() == 3 => {
                        self.g.x = a[1].as_i64().unwrap_or(0) as i32;
                        self.g.y = a[2].as_i64().unwrap_or(0) as i32;
                    }
                    "opacity" => {
                        self.g.alpha = (a
                            .get(1)
                            .and_then(Value::as_f64)
                            .unwrap_or(100.0)
                            .clamp(0.0, 100.0)
                            * 2.55)
                            .round() as u8
                    }
                    "visible" => {
                        self.g.visible = a.get(1).and_then(Value::as_bool).unwrap_or(true);
                        unsafe {
                            ShowWindow(self.g.w, if self.g.visible { 4 } else { 0 });
                        }
                    }
                    _ => {}
                }
            }
        }
    }
    fn tick(&mut self, now: Instant, start: Instant) -> io::Result<()> {
        if !self.g.visible {
            return Ok(());
        }
        if now >= self.next_topmost {
            self.g.ensure_topmost();
            self.next_topmost = now + Duration::from_millis(250);
        }
        let phase = now.duration_since(start).as_millis() % 4500;
        let eye = if phase < 60 || (180..240).contains(&phase) {
            1
        } else if phase < 180 {
            2
        } else {
            0
        };
        let k = now < self.keyboard;
        let m = now < self.mouse;
        let direction = if m {
            0
        } else if self.x < -0.35 {
            -1
        } else if self.x > 0.35 {
            1
        } else {
            0
        };
        let moving = now < self.moving;
        let state = (
            eye,
            k,
            m,
            moving,
            direction,
            self.g.alpha,
            self.g.x,
            self.g.y,
        );
        if self.last != Some(state) {
            let image = self.art.compose(
                match eye {
                    1 => "half",
                    2 => "closed",
                    _ => "open",
                },
                k,
                m,
                self.x,
                moving,
            );
            self.g.present(&image)?;
            self.last = Some(state)
        }
        Ok(())
    }
}
fn main() {
    let args: Vec<_> = std::env::args_os().collect();
    if args.len() == 4 && args[1] == "--probe" {
        let result = (|| -> io::Result<()> {
            let art = Art::load(Path::new(&args[2]), 600, 480)?;
            let mut target = PathBuf::from(&args[3]);
            std::fs::create_dir_all(&target)?;
            for (name, eye, key, mouse, x, moving) in [
                ("rest.png", "open", false, false, 0.0, false),
                ("blink.png", "closed", false, false, 0.0, false),
                ("press.png", "half", true, true, 0.0, false),
                ("move.png", "open", false, false, 1.0, true),
            ] {
                target.push(name);
                art.compose(eye, key, mouse, x, moving)
                    .save(&target)
                    .map_err(io::Error::other)?;
                target.pop();
            }
            Ok(())
        })();
        if let Err(e) = result {
            eprintln!("{e}");
            std::process::exit(1)
        }
        return;
    }
    if let Err(e) = run() {
        eprintln!("{e}");
        std::process::exit(1)
    }
}
fn run() -> io::Result<()> {
    // Match the system-DPI-aware Python controller: IPC positions are physical pixels.
    unsafe {
        SetProcessDPIAware();
    }
    let (tx, rx) = mpsc::sync_channel::<Option<Value>>(128);
    thread::spawn(move || {
        for line in io::stdin().lock().lines() {
            let Ok(line) = line else { break };
            if let Ok(v) = serde_json::from_str(&line) {
                if tx.send(Some(v)).is_err() {
                    return;
                }
            }
        }
        let _ = tx.send(None);
    });
    let start = Instant::now();
    let mut pets: HashMap<String, Pet> = HashMap::new();
    let mut cache: HashMap<(PathBuf, u32), Arc<Art>> = HashMap::new();
    loop {
        unsafe {
            let mut msg: Msg = std::mem::zeroed();
            while PeekMessageW(&mut msg, null_mut(), 0, 0, 1) != 0 {
                TranslateMessage(&msg);
                DispatchMessageW(&msg);
            }
        }
        let now = Instant::now();
        for event in rx.try_iter().take(128) {
            let Some(event) = event else { return Ok(()) };
            let Some(a) = event.as_array() else { continue };
            if a.len() != 3 {
                continue;
            }
            let Some(id) = a[1].as_str() else { continue };
            match a[0].as_str() {
                Some("open") => {
                    let Some(v) = a[2].as_array() else { continue };
                    if v.len() < 3 || pets.len() >= 6 {
                        continue;
                    }
                    let (Some(path), Some(x), Some(y)) =
                        (v[0].as_str(), v[1].as_i64(), v[2].as_i64())
                    else {
                        continue;
                    };
                    let scale = v
                        .get(3)
                        .and_then(Value::as_u64)
                        .unwrap_or(100)
                        .clamp(25, 200) as u32;
                    let width = scale * 2;
                    let height = scale * 8 / 5;
                    let key = (PathBuf::from(path), scale);
                    let art = if let Some(art) = cache.get(&key) {
                        art.clone()
                    } else {
                        match Art::load(Path::new(path), width, height) {
                            Ok(art) => {
                                let art = Arc::new(art);
                                cache.insert(key, art.clone());
                                art
                            }
                            Err(e) => return Err(io::Error::other(format!("sprite load: {e}"))),
                        }
                    };
                    match Graphics::new(x as i32, y as i32, art.width, art.height) {
                        Ok(g) => {
                            pets.insert(
                                id.to_string(),
                                Pet {
                                    g,
                                    art,
                                    x: 0.0,
                                    y: 0.0,
                                    keyboard: now,
                                    mouse: now,
                                    moving: now,
                                    next_topmost: now,
                                    last: None,
                                },
                            );
                        }
                        Err(e) => return Err(io::Error::other(format!("sprite window: {e}"))),
                    }
                }
                Some("remove") => {
                    pets.remove(id);
                    cache.retain(|_, art| Arc::strong_count(art) > 1);
                }
                Some("command") => {
                    if let Some(pet) = pets.get_mut(id) {
                        pet.command(&a[2], now)
                    }
                }
                _ => {}
            }
        }
        for pet in pets.values_mut() {
            pet.tick(now, start)?
        }
        thread::sleep(Duration::from_millis(33));
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    fn above(first: Handle, second: Handle) -> bool {
        let mut cursor = first;
        for _ in 0..1024 {
            cursor = unsafe { GetWindow(cursor, 2) };
            if cursor.is_null() {
                return false;
            }
            if cursor == second {
                return true;
            }
        }
        false
    }
    #[test]
    fn restores_order_above_a_topmost_competitor_without_focus() {
        let pet = Graphics::new(-3000, -3000, 10, 10).unwrap();
        let competitor = Graphics::new(-3000, -3000, 10, 10).unwrap();
        assert!(above(competitor.w, pet.w));
        pet.ensure_topmost_above(competitor.w);
        assert!(above(pet.w, competitor.w));
    }
}
