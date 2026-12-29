//! Spraak-helper voor de NVDA add-on: de engine draait in een eigen proces, zodat een crash
//! of hang nooit NVDA meeneemt. Laadt ptts_ffi.dll uit de eigen map; geen andere afhankelijkheden:
//! `rustc --edition 2024 -C opt-level=3 -C target-feature=+crt-static ptts_host.rs`
//! Aanroep: `ptts_host <modelmap> [taal]`.
//!
//! stdin:  [cmd u8][len u32][payload]
//!   'S' = id u32, speed f32, volume f32, stemlengte u16, stem, tekst
//!   'C' = id u32: breek alle opdrachten tot en met deze id af
//! stdout: [soort u8][id u32][len u32][payload]
//!   'R' gereed, 'A' 24 kHz mono PCM16, 'D' klaar (ms tot eerste audio, u32), 'E' foutmelding
//! Alle getallen zijn little-endian. Sluit stdin, dan stopt het proces.

use std::ffi::{CStr, CString, c_char, c_void};
use std::io::{Read, Write};
use std::sync::Arc;
use std::sync::atomic::{AtomicU32, Ordering};
use std::sync::mpsc;

type Callback = extern "C" fn(*const i16, usize, *mut c_void) -> bool;
type New = unsafe extern "C" fn(*const c_char, u32, *const c_char) -> *mut c_void;
type SetVoice = unsafe extern "C" fn(*mut c_void, *const c_char) -> bool;
type LastError = unsafe extern "C" fn(*const c_void) -> *const c_char;
type Speak = unsafe extern "C" fn(
    *mut c_void,
    *const c_char,
    f32,
    f32,
    Option<Callback>,
    *mut c_void,
    *mut c_void,
) -> bool;

#[cfg(windows)]
mod os {
    use std::ffi::{CStr, c_char, c_void};
    use std::os::windows::ffi::OsStrExt;

    #[link(name = "kernel32")]
    unsafe extern "system" {
        fn LoadLibraryW(name: *const u16) -> *mut c_void;
        fn GetProcAddress(module: *mut c_void, name: *const c_char) -> *mut c_void;
        fn GetCurrentProcess() -> *mut c_void;
        fn SetProcessInformation(p: *mut c_void, class: i32, info: *const u32, size: u32) -> i32;
    }

    /// Windows mag een proces zonder venster afknijpen (zuinige kernen); dat willen we niet.
    pub fn keep_responsive() {
        const POWER_THROTTLING: i32 = 4;
        let state: [u32; 3] = [1, 1, 0]; // versie, "snelheid regelen", uit
        unsafe {
            SetProcessInformation(GetCurrentProcess(), POWER_THROTTLING, state.as_ptr(), 12);
        }
    }

    pub const LIBRARY: &str = "ptts_ffi.dll";

    pub fn load(path: &std::path::Path) -> *mut c_void {
        let wide: Vec<u16> = path.as_os_str().encode_wide().chain(Some(0)).collect();
        unsafe { LoadLibraryW(wide.as_ptr()) }
    }

    pub fn symbol(module: *mut c_void, name: &CStr) -> *mut c_void {
        unsafe { GetProcAddress(module, name.as_ptr()) }
    }
}

// Alleen om de host buiten Windows te kunnen testen.
#[cfg(unix)]
mod os {
    use std::ffi::{CStr, CString, c_char, c_int, c_void};
    use std::os::unix::ffi::OsStrExt;

    unsafe extern "C" {
        fn dlopen(name: *const c_char, flags: c_int) -> *mut c_void;
        fn dlsym(module: *mut c_void, name: *const c_char) -> *mut c_void;
    }

    pub fn keep_responsive() {}

    pub const LIBRARY: &str = "libptts_ffi.so";

    pub fn load(path: &std::path::Path) -> *mut c_void {
        let path = CString::new(path.as_os_str().as_bytes()).expect("pad");
        unsafe { dlopen(path.as_ptr(), 2) }
    }

    pub fn symbol(module: *mut c_void, name: &CStr) -> *mut c_void {
        unsafe { dlsym(module, name.as_ptr()) }
    }
}

#[derive(Clone, Copy)]
struct Engine {
    new: New,
    set_voice: SetVoice,
    last_error: LastError,
    speak: Speak,
}

fn load_engine() -> Result<Engine, String> {
    let path = std::env::current_exe().map_err(|e| e.to_string())?.with_file_name(os::LIBRARY);
    let module = os::load(&path);
    if module.is_null() {
        let e = std::io::Error::last_os_error();
        return Err(format!("kan {} niet laden: {e}", path.display()));
    }
    macro_rules! function {
        ($name:literal, $ty:ty) => {{
            let p = os::symbol(module, $name);
            if p.is_null() {
                return Err(format!("functie {:?} ontbreekt in de DLL", $name));
            }
            unsafe { std::mem::transmute::<*mut c_void, $ty>(p) }
        }};
    }
    Ok(Engine {
        new: function!(c"ptts_new", New),
        set_voice: function!(c"ptts_set_voice", SetVoice),
        last_error: function!(c"ptts_last_error", LastError),
        speak: function!(c"ptts_speak_pcm16", Speak),
    })
}

struct Request {
    id: u32,
    speed: f32,
    volume: f32,
    voice: String,
    text: String,
}

struct Sink<'a> {
    id: u32,
    cancelled: &'a AtomicU32,
    start: std::time::Instant,
    first_ms: Option<u32>,
}

fn send(kind: u8, id: u32, payload: &[u8]) {
    let mut out = std::io::stdout().lock();
    let ok = out
        .write_all(&[kind])
        .and_then(|_| out.write_all(&id.to_le_bytes()))
        .and_then(|_| out.write_all(&(payload.len() as u32).to_le_bytes()))
        .and_then(|_| out.write_all(payload))
        .and_then(|_| out.flush());
    if ok.is_err() {
        std::process::exit(0); // NVDA is weg
    }
}

extern "C" fn on_pcm(pcm: *const i16, n: usize, user: *mut c_void) -> bool {
    let sink = unsafe { &mut *(user as *mut Sink) };
    if sink.id <= sink.cancelled.load(Ordering::Relaxed) {
        return false;
    }
    // Ieder blok meteen en ongewijzigd doorsturen, net als een driver die de DLL zelf aanroept.
    let samples = unsafe { std::slice::from_raw_parts(pcm, n) };
    if !samples.is_empty() {
        let bytes: Vec<u8> = samples.iter().flat_map(|s| s.to_le_bytes()).collect();
        sink.first_ms.get_or_insert_with(|| sink.start.elapsed().as_millis() as u32);
        send(b'A', sink.id, &bytes);
    }
    true
}

fn parse_speak(p: &[u8]) -> Option<Request> {
    let id = u32::from_le_bytes(p.get(0..4)?.try_into().ok()?);
    let speed = f32::from_le_bytes(p.get(4..8)?.try_into().ok()?);
    let volume = f32::from_le_bytes(p.get(8..12)?.try_into().ok()?);
    let len = u16::from_le_bytes(p.get(12..14)?.try_into().ok()?) as usize;
    let voice = String::from_utf8_lossy(p.get(14..14 + len)?).into_owned();
    let text = String::from_utf8_lossy(p.get(14 + len..)?).replace('\0', " ");
    Some(Request { id, speed, volume, voice, text })
}

fn read_commands(cancelled: &AtomicU32, tx: mpsc::Sender<Request>) -> Option<()> {
    let mut stdin = std::io::stdin().lock();
    loop {
        let mut head = [0u8; 5];
        stdin.read_exact(&mut head).ok()?;
        let len = u32::from_le_bytes(head[1..].try_into().ok()?) as usize;
        if len > 1 << 20 {
            return None;
        }
        let mut payload = vec![0; len];
        stdin.read_exact(&mut payload).ok()?;
        match head[0] {
            b'S' => tx.send(parse_speak(&payload)?).ok()?,
            b'C' => {
                let id = u32::from_le_bytes(payload.get(0..4)?.try_into().ok()?);
                cancelled.fetch_max(id, Ordering::Relaxed);
            }
            _ => return None,
        }
    }
}

fn last_error(engine: Engine, h: *const c_void) -> String {
    let p = unsafe { (engine.last_error)(h) };
    if p.is_null() {
        return "onbekende fout".into();
    }
    unsafe { CStr::from_ptr(p) }.to_string_lossy().into_owned()
}

fn main() {
    let mut args = std::env::args().skip(1);
    let dir = CString::new(args.next().expect("modelmap ontbreekt")).expect("modelmap");
    let lang = CString::new(args.next().unwrap_or_else(|| "nl".into())).expect("taal");

    os::keep_responsive();
    let cancelled = Arc::new(AtomicU32::new(0));
    let (tx, rx) = mpsc::channel();
    let reader_cancelled = Arc::clone(&cancelled);
    std::thread::spawn(move || {
        read_commands(&reader_cancelled, tx);
        std::process::exit(0); // stdin dicht: nooit als weesproces blijven draaien
    });

    let engine = match load_engine() {
        Ok(engine) => engine,
        Err(e) => {
            send(b'E', 0, e.as_bytes());
            std::process::exit(1);
        }
    };
    let h = unsafe { (engine.new)(dir.as_ptr(), 0, lang.as_ptr()) };
    if h.is_null() {
        send(b'E', 0, last_error(engine, std::ptr::null()).as_bytes());
        std::process::exit(1);
    }
    send(b'R', 0, &[]);

    for req in rx {
        let mut first_ms = 0;
        if req.id > cancelled.load(Ordering::Relaxed) {
            if let Ok(voice) = CString::new(req.voice) {
                if !unsafe { (engine.set_voice)(h, voice.as_ptr()) } {
                    send(b'E', req.id, last_error(engine, h).as_bytes());
                }
            }
            let mut sink = Sink {
                id: req.id,
                cancelled: &cancelled,
                start: std::time::Instant::now(),
                first_ms: None,
            };
            let text = CString::new(req.text).expect("NULs zijn vervangen");
            let ok = unsafe {
                (engine.speak)(
                    h,
                    text.as_ptr(),
                    req.speed,
                    req.volume,
                    Some(on_pcm),
                    &mut sink as *mut Sink as *mut c_void,
                    std::ptr::null_mut(),
                )
            };
            if !ok {
                send(b'E', req.id, last_error(engine, h).as_bytes());
            }
            first_ms = sink.first_ms.unwrap_or(0);
        }
        send(b'D', req.id, &first_ms.to_le_bytes());
    }
}
