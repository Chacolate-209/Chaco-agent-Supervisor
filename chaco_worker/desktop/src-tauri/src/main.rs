#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

use serde::{Deserialize, Serialize};
use std::fs;
use std::net::{TcpStream, ToSocketAddrs};
use std::path::{Path, PathBuf};
use std::process::{Child, Command, Stdio};
use std::sync::atomic::{AtomicBool, AtomicU64, Ordering};
use std::sync::Mutex;
use std::thread;
use std::time::{Duration, Instant, SystemTime, UNIX_EPOCH};
use tauri::{
    menu::{Menu, MenuItem},
    tray::{MouseButton, MouseButtonState, TrayIconBuilder, TrayIconEvent},
    AppHandle, Emitter, LogicalPosition, LogicalSize, Manager, PhysicalPosition, RunEvent, WebviewUrl, WebviewWindow,
    WebviewWindowBuilder, WindowEvent,
};
use tauri::utils::config::Color;

#[cfg(target_os = "windows")]
use base64::{engine::general_purpose::STANDARD as BASE64, Engine as _};
#[cfg(target_os = "windows")]
use std::ffi::OsStr;
#[cfg(target_os = "windows")]
use std::iter::once;
#[cfg(target_os = "windows")]
use std::os::windows::ffi::OsStrExt;
#[cfg(target_os = "windows")]
use std::ptr::null_mut;
#[cfg(target_os = "windows")]
use windows_sys::Win32::Graphics::Gdi::{BitBlt, CreateCompatibleDC, CreateDIBSection, DeleteDC, DeleteObject, GetDC, ReleaseDC, SelectObject, BITMAPINFO, BITMAPINFOHEADER, BI_RGB, DIB_RGB_COLORS, RGBQUAD, SRCCOPY};
#[cfg(target_os = "windows")]
use windows_sys::Win32::Foundation::CloseHandle;
#[cfg(target_os = "windows")]
use windows_sys::Win32::System::Threading::{OpenProcess, WaitForSingleObject};
#[cfg(target_os = "windows")]
use windows_sys::Win32::UI::Shell::{SHGetFileInfoW, SHFILEINFOW, SHGFI_ICON, SHGFI_SMALLICON, ShellExecuteW};
#[cfg(target_os = "windows")]
use windows_sys::Win32::UI::WindowsAndMessaging::{DestroyIcon, DrawIconEx, GetSystemMetrics, SetWindowLongPtrW, DI_NORMAL, GWLP_HWNDPARENT, SM_CXVIRTUALSCREEN, SM_CYVIRTUALSCREEN, SM_XVIRTUALSCREEN, SM_YVIRTUALSCREEN, SW_SHOWNORMAL};

const PANEL_WIDTH: u32 = 250;
const ORNAMENT_HEIGHT: u32 = 170;
const EXPANDED_PREFERRED_HEIGHT: u32 = 800;
const BOTTOM_MARGIN: i32 = 18;
const START_TOP_OFFSET: i32 = 100;
const EDGE_REVEAL_WIDTH: u32 = 12;
const EDGE_HIDE_OUTSIDE_PERCENT: i32 = 55;
const REGION_CAPTURE_LABEL: &str = "region-capture";
const DEFAULT_CATEGORIES: [&str; 3] = ["应用", "文件夹", "文件"];
const PANEL_SETTINGS_FILE: &str = "panel-settings.json";
const PANEL_SECRET_SERVICE: &str = "chaco-worker-desktop";
const WORKER_TOKEN_ACCOUNT: &str = "worker-panel-token";
const MASTER_TOKEN_ACCOUNT: &str = "master-panel-token";

#[derive(Debug, Clone, Serialize, Deserialize)]
#[serde(rename_all = "camelCase")]
struct PanelSettingsFile {
    worker_url: String,
    master_url: String,
    child_id: String,
    #[serde(default = "default_announcer_enabled")]
    announcer_enabled: bool,
    #[serde(default = "default_announcer_volume")]
    announcer_volume: f32,
    #[serde(default = "default_auto_start_worker")]
    auto_start_worker: bool,
}

fn default_announcer_enabled() -> bool { true }
fn default_announcer_volume() -> f32 { 0.7 }
fn default_auto_start_worker() -> bool { true }

impl Default for PanelSettingsFile {
    fn default() -> Self {
        Self {
            worker_url: String::new(),
            master_url: String::new(),
            child_id: String::new(),
            announcer_enabled: default_announcer_enabled(),
            announcer_volume: default_announcer_volume(),
            auto_start_worker: default_auto_start_worker(),
        }
    }
}

#[derive(Debug, Clone, Serialize, Deserialize)]
#[serde(rename_all = "camelCase")]
struct PanelSettings {
    worker_url: String,
    worker_token: String,
    master_url: String,
    child_id: String,
    master_token: String,
    announcer_enabled: bool,
    announcer_volume: f32,
    #[serde(default = "default_auto_start_worker")]
    auto_start_worker: bool,
}

impl Default for PanelSettings {
    fn default() -> Self {
        Self {
            worker_url: String::new(),
            worker_token: String::new(),
            master_url: String::new(),
            child_id: String::new(),
            master_token: String::new(),
            announcer_enabled: default_announcer_enabled(),
            announcer_volume: default_announcer_volume(),
            auto_start_worker: default_auto_start_worker(),
        }
    }
}

#[derive(Debug, Clone, Serialize, Deserialize)]
struct ShortcutItem {
    id: String,
    name: String,
    path: String,
    kind: String,
    category: String,
    created_at: u64,
    exists: bool,
    #[serde(default)]
    icon_data: Option<String>,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
struct ShortcutStore {
    categories: Vec<String>,
    shortcuts: Vec<ShortcutItem>,
}

#[derive(Debug, Clone, Serialize)]
struct PanelBootstrap {
    api_url: String,
    token: String,
    voice_url: String,
    voice_token: String,
    voice_open_url: String,
    docked: bool,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
#[serde(rename_all = "camelCase")]
struct HostDockControl {
    revision: u64,
    docked: bool,
    visible: bool,
    x: f64,
    y: f64,
    #[serde(default)]
    physical: bool,
    #[serde(default)]
    owner_hwnd: Option<u64>,
}

#[derive(Debug, Clone, Serialize)]
#[serde(rename_all = "camelCase")]
struct HostDockStatus {
    pid: u32,
    docked: bool,
    visible: bool,
    x: i32,
    y: i32,
    updated_at: u64,
}

#[derive(Default)]
struct HostDockState {
    enabled: AtomicBool,
    docked: AtomicBool,
    applying: AtomicBool,
    drag_armed: AtomicBool,
    move_generation: AtomicU64,
    desired_visible: AtomicBool,
    expected_position: Mutex<Option<PhysicalPosition<i32>>>,
    owner_hwnd: Mutex<Option<u64>>,
    state_path: Mutex<Option<PathBuf>>,
}

impl Default for ShortcutStore {
    fn default() -> Self {
        Self {
            categories: DEFAULT_CATEGORIES.iter().map(|value| value.to_string()).collect(),
            shortcuts: Vec::new(),
        }
    }
}

fn now_millis() -> u64 {
    SystemTime::now().duration_since(UNIX_EPOCH).unwrap_or_default().as_millis() as u64
}

#[cfg(target_os = "windows")]
fn monitor_integrated_host(app: AppHandle) {
    let Some(host_pid) = std::env::var("CHACO_WORKER_HOST_PID")
        .ok()
        .and_then(|value| value.trim().parse::<u32>().ok())
        .filter(|pid| *pid > 0)
    else {
        return;
    };
    thread::spawn(move || unsafe {
        // SYNCHRONIZE is sufficient for waiting and does not grant process
        // memory or termination access.  If the owner cannot be opened we
        // leave the panel alive instead of risking a false shutdown.
        let handle = OpenProcess(0x0010_0000, 0, host_pid);
        if handle.is_null() {
            return;
        }
        let wait_result = WaitForSingleObject(handle, u32::MAX);
        CloseHandle(handle);
        if wait_result == 0 {
            app.exit(0);
        }
    });
}

fn shortcut_store_path(app: &AppHandle) -> Result<PathBuf, String> {
    let dir = app.path().app_data_dir().map_err(|error| error.to_string())?;
    fs::create_dir_all(&dir).map_err(|error| error.to_string())?;
    Ok(dir.join("shortcuts.json"))
}

fn panel_settings_path(app: &AppHandle) -> Result<PathBuf, String> {
    let dir = app.path().app_data_dir().map_err(|error| error.to_string())?;
    fs::create_dir_all(&dir).map_err(|error| error.to_string())?;
    Ok(dir.join(PANEL_SETTINGS_FILE))
}

fn read_panel_settings_file(app: &AppHandle) -> Result<PanelSettingsFile, String> {
    let path = panel_settings_path(app)?;
    if !path.is_file() {
        return Ok(PanelSettingsFile::default());
    }
    let content = fs::read_to_string(path).map_err(|error| error.to_string())?;
    Ok(serde_json::from_str(&content).unwrap_or_default())
}

fn write_panel_settings_file(app: &AppHandle, settings: &PanelSettingsFile) -> Result<(), String> {
    let path = panel_settings_path(app)?;
    let temporary = path.with_extension("json.part");
    let content = serde_json::to_string_pretty(settings).map_err(|error| error.to_string())?;
    fs::write(&temporary, content).map_err(|error| error.to_string())?;
    fs::rename(&temporary, &path).map_err(|error| error.to_string())
}

fn panel_secret(account: &str) -> Result<keyring::Entry, String> {
    keyring::Entry::new(PANEL_SECRET_SERVICE, account).map_err(|error| error.to_string())
}

fn read_panel_secret(account: &str) -> String {
    panel_secret(account)
        .and_then(|entry| entry.get_password().map_err(|error| error.to_string()))
        // Missing credentials are normal on a new desktop.  Never replace
        // system credential storage with a plaintext fallback.
        .unwrap_or_default()
}

fn write_panel_secret(account: &str, value: &str) -> Result<(), String> {
    let entry = panel_secret(account)?;
    if value.trim().is_empty() {
        match entry.delete_credential() {
            Ok(()) => Ok(()),
            // Deleting an absent value is equivalent to clearing it.
            Err(error) if error.to_string().to_ascii_lowercase().contains("not found") => Ok(()),
            Err(error) => Err(error.to_string()),
        }
    } else {
        entry.set_password(value).map_err(|error| error.to_string())
    }
}

#[tauri::command]
fn load_panel_settings(app: AppHandle) -> Result<PanelSettings, String> {
    let file = read_panel_settings_file(&app)?;
    Ok(PanelSettings {
        worker_url: file.worker_url,
        master_url: file.master_url,
        child_id: file.child_id,
        worker_token: read_panel_secret(WORKER_TOKEN_ACCOUNT),
        master_token: read_panel_secret(MASTER_TOKEN_ACCOUNT),
        announcer_enabled: file.announcer_enabled,
        announcer_volume: file.announcer_volume.clamp(0.0, 1.0),
        auto_start_worker: file.auto_start_worker,
    })
}

#[tauri::command]
fn save_panel_settings(app: AppHandle, settings: PanelSettings) -> Result<(), String> {
    // Store endpoints and child identity in the ordinary app-data file, while
    // both bearer tokens stay in the operating system credential store.
    let file = PanelSettingsFile {
        worker_url: settings.worker_url.trim().to_string(),
        master_url: settings.master_url.trim().trim_end_matches('/').to_string(),
        child_id: settings.child_id.trim().to_string(),
        announcer_enabled: settings.announcer_enabled,
        announcer_volume: settings.announcer_volume.clamp(0.0, 1.0),
        auto_start_worker: settings.auto_start_worker,
    };
    write_panel_settings_file(&app, &file)?;
    write_panel_secret(WORKER_TOKEN_ACCOUNT, settings.worker_token.trim())?;
    write_panel_secret(MASTER_TOKEN_ACCOUNT, settings.master_token.trim())?;
    Ok(())
}

#[tauri::command]
fn save_panel_announcer_settings(app: AppHandle, enabled: bool, volume: f32) -> Result<(), String> {
    let mut settings = read_panel_settings_file(&app)?;
    settings.announcer_enabled = enabled;
    settings.announcer_volume = volume.clamp(0.0, 1.0);
    write_panel_settings_file(&app, &settings)
}

fn normalize_store(mut store: ShortcutStore) -> ShortcutStore {
    for category in DEFAULT_CATEGORIES {
        if !store.categories.iter().any(|item| item == category) {
            store.categories.push(category.to_string());
        }
    }
    for shortcut in &mut store.shortcuts {
        shortcut.exists = Path::new(&shortcut.path).exists();
        if shortcut.icon_data.is_none() && shortcut.exists {
            shortcut.icon_data = shortcut_icon_data(Path::new(&shortcut.path));
        }
        if shortcut.category.trim().is_empty() {
            shortcut.category = default_category(&shortcut.kind).to_string();
        }
        if !store.categories.iter().any(|item| item == &shortcut.category) {
            store.categories.push(shortcut.category.clone());
        }
    }
    store
}

#[cfg(target_os = "windows")]
fn shortcut_icon_data(path: &Path) -> Option<String> {
    const ICON_SIZE: i32 = 32;
    const PIXEL_COUNT: usize = (ICON_SIZE * ICON_SIZE) as usize;
    let wide_path: Vec<u16> = OsStr::new(path).encode_wide().chain(once(0)).collect();
    unsafe {
        let mut shell_info: SHFILEINFOW = std::mem::zeroed();
        let received = SHGetFileInfoW(
            wide_path.as_ptr(),
            0,
            &mut shell_info,
            std::mem::size_of::<SHFILEINFOW>() as u32,
            SHGFI_ICON | SHGFI_SMALLICON,
        );
        if received == 0 || shell_info.hIcon.is_null() {
            return None;
        }

        let bitmap_info = BITMAPINFO {
            bmiHeader: BITMAPINFOHEADER {
                biSize: std::mem::size_of::<BITMAPINFOHEADER>() as u32,
                biWidth: ICON_SIZE,
                biHeight: -ICON_SIZE,
                biPlanes: 1,
                biBitCount: 32,
                biCompression: BI_RGB,
                biSizeImage: (PIXEL_COUNT * 4) as u32,
                biXPelsPerMeter: 0,
                biYPelsPerMeter: 0,
                biClrUsed: 0,
                biClrImportant: 0,
            },
            bmiColors: [RGBQUAD { rgbBlue: 0, rgbGreen: 0, rgbRed: 0, rgbReserved: 0 }],
        };
        let dc = CreateCompatibleDC(null_mut());
        if dc.is_null() {
            DestroyIcon(shell_info.hIcon);
            return None;
        }
        let mut raw_bits = null_mut();
        let bitmap = CreateDIBSection(dc, &bitmap_info, DIB_RGB_COLORS, &mut raw_bits, null_mut(), 0);
        if bitmap.is_null() || raw_bits.is_null() {
            if !bitmap.is_null() { DeleteObject(bitmap); }
            DeleteDC(dc);
            DestroyIcon(shell_info.hIcon);
            return None;
        }
        let old_bitmap = SelectObject(dc, bitmap);
        let draw_result = DrawIconEx(dc, 0, 0, shell_info.hIcon, ICON_SIZE, ICON_SIZE, 0, null_mut(), DI_NORMAL);
        let bgra_pixels = std::slice::from_raw_parts(raw_bits as *const u8, PIXEL_COUNT * 4);
        let mut rgba_pixels = Vec::with_capacity(PIXEL_COUNT * 4);
        for pixel in bgra_pixels.chunks_exact(4) {
            let alpha = if pixel[3] == 0 && (pixel[0] != 0 || pixel[1] != 0 || pixel[2] != 0) { 255 } else { pixel[3] };
            rgba_pixels.extend_from_slice(&[pixel[2], pixel[1], pixel[0], alpha]);
        }
        SelectObject(dc, old_bitmap);
        DeleteObject(bitmap);
        DeleteDC(dc);
        DestroyIcon(shell_info.hIcon);
        if draw_result == 0 { return None; }

        let mut png_bytes = Vec::new();
        {
            let mut encoder = png::Encoder::new(&mut png_bytes, ICON_SIZE as u32, ICON_SIZE as u32);
            encoder.set_color(png::ColorType::Rgba);
            encoder.set_depth(png::BitDepth::Eight);
            let mut writer = encoder.write_header().ok()?;
            writer.write_image_data(&rgba_pixels).ok()?;
        }
        Some(format!("data:image/png;base64,{}", BASE64.encode(png_bytes)))
    }
}

#[cfg(not(target_os = "windows"))]
fn shortcut_icon_data(_: &Path) -> Option<String> { None }

fn read_store(app: &AppHandle) -> Result<ShortcutStore, String> {
    let path = shortcut_store_path(app)?;
    if !path.is_file() {
        return Ok(ShortcutStore::default());
    }
    let content = fs::read_to_string(path).map_err(|error| error.to_string())?;
    let store = serde_json::from_str(&content).unwrap_or_default();
    Ok(normalize_store(store))
}

fn write_store(app: &AppHandle, store: ShortcutStore) -> Result<ShortcutStore, String> {
    let normalized = normalize_store(store);
    let path = shortcut_store_path(app)?;
    let payload = serde_json::to_string_pretty(&normalized).map_err(|error| error.to_string())?;
    fs::write(path, payload).map_err(|error| error.to_string())?;
    Ok(normalized)
}

fn shortcut_kind(path: &Path) -> &'static str {
    if path.is_dir() {
        return "folder";
    }
    let application_extensions = ["exe", "lnk", "bat", "cmd", "msi"];
    let extension = path
        .extension()
        .and_then(|value| value.to_str())
        .unwrap_or_default()
        .to_ascii_lowercase();
    if application_extensions.contains(&extension.as_str()) {
        "application"
    } else {
        "file"
    }
}

fn default_category(kind: &str) -> &'static str {
    match kind {
        "application" => "应用",
        "folder" => "文件夹",
        _ => "文件",
    }
}

fn checked_category(value: String) -> Result<String, String> {
    let category = value.trim();
    if category.is_empty() || category.len() > 32 {
        return Err("分类名称需为 1–32 个字符".to_string());
    }
    Ok(category.to_string())
}

#[tauri::command]
fn list_shortcuts(app: AppHandle) -> Result<ShortcutStore, String> {
    let store = read_store(&app)?;
    write_store(&app, store)
}

#[tauri::command]
fn add_shortcut_paths(app: AppHandle, paths: Vec<String>, category: Option<String>) -> Result<ShortcutStore, String> {
    let mut store = read_store(&app)?;
    let target_category = category.map(checked_category).transpose()?;
    if let Some(category) = &target_category {
        if !store.categories.iter().any(|item| item == category) {
            store.categories.push(category.clone());
        }
    }
    for raw_path in paths {
        let path = PathBuf::from(raw_path);
        let key = path.to_string_lossy().to_string();
        if key.trim().is_empty() || store.shortcuts.iter().any(|item| item.path.eq_ignore_ascii_case(&key)) {
            continue;
        }
        let kind = shortcut_kind(&path).to_string();
        let name = path.file_name().and_then(|value| value.to_str()).unwrap_or(&key).to_string();
        store.shortcuts.push(ShortcutItem {
            id: format!("shortcut-{}-{}", now_millis(), store.shortcuts.len()),
            name,
            path: key,
            category: target_category.clone().unwrap_or_else(|| default_category(&kind).to_string()),
            kind,
            created_at: now_millis(),
            exists: path.exists(),
            icon_data: shortcut_icon_data(&path),
        });
    }
    write_store(&app, store)
}

#[tauri::command]
fn choose_shortcut_paths() -> Option<Vec<String>> {
    rfd::FileDialog::new()
        .set_title("选择要添加的应用或文件")
        .pick_files()
        .map(|paths| paths.into_iter().map(|path| path.to_string_lossy().to_string()).collect())
}

#[tauri::command]
fn create_shortcut_category(app: AppHandle, category: String) -> Result<ShortcutStore, String> {
    let mut store = read_store(&app)?;
    let category = checked_category(category)?;
    if !store.categories.iter().any(|item| item == &category) {
        store.categories.push(category);
    }
    write_store(&app, store)
}

#[tauri::command]
fn set_shortcut_category(app: AppHandle, shortcut_id: String, category: String) -> Result<ShortcutStore, String> {
    let mut store = read_store(&app)?;
    let category = checked_category(category)?;
    let item = store.shortcuts.iter_mut().find(|item| item.id == shortcut_id).ok_or("快捷方式不存在")?;
    item.category = category.clone();
    if !store.categories.iter().any(|item| item == &category) {
        store.categories.push(category);
    }
    write_store(&app, store)
}

#[tauri::command]
fn remove_shortcut(app: AppHandle, shortcut_id: String) -> Result<ShortcutStore, String> {
    let mut store = read_store(&app)?;
    store.shortcuts.retain(|item| item.id != shortcut_id);
    write_store(&app, store)
}

#[tauri::command]
fn open_shortcut_target(path: String) -> Result<(), String> {
    let target = PathBuf::from(path);
    if !target.exists() {
        return Err("目标已不存在或已移动".to_string());
    }
    #[cfg(target_os = "windows")]
    {
        let verb: Vec<u16> = OsStr::new("open").encode_wide().chain(once(0)).collect();
        let target_wide: Vec<u16> = target.as_os_str().encode_wide().chain(once(0)).collect();
        // ShellExecute follows normal Windows associations: folders open in
        // Explorer, applications launch, and documents use their default app.
        // It avoids interpolating a user-controlled path into a shell command.
        let result = unsafe {
            ShellExecuteW(
                null_mut(),
                verb.as_ptr(),
                target_wide.as_ptr(),
                null_mut(),
                null_mut(),
                SW_SHOWNORMAL,
            )
        } as isize;
        if result <= 32 {
            return Err(format!("无法打开目标（Windows Shell 错误 {result}）"));
        }
    }
    #[cfg(not(target_os = "windows"))]
    return Err("当前仅支持 Windows 打开快捷方式位置".to_string());
    Ok(())
}

#[tauri::command]
fn open_web_url(url: String) -> Result<(), String> {
    let value = url.trim();
    let lower = value.to_ascii_lowercase();
    if !(lower.starts_with("http://") || lower.starts_with("https://")) || value.contains(['\r', '\n']) {
        return Err("只能打开有效的 http(s) 地址".to_string());
    }
    #[cfg(target_os = "windows")]
    {
        let verb: Vec<u16> = OsStr::new("open").encode_wide().chain(once(0)).collect();
        let target: Vec<u16> = OsStr::new(value).encode_wide().chain(once(0)).collect();
        let result = unsafe {
            ShellExecuteW(null_mut(), verb.as_ptr(), target.as_ptr(), null_mut(), null_mut(), SW_SHOWNORMAL)
        } as isize;
        if result <= 32 {
            return Err(format!("无法打开浏览器（Windows Shell 错误 {result}）"));
        }
    }
    #[cfg(not(target_os = "windows"))]
    return Err("当前仅支持 Windows 打开网页".to_string());
    Ok(())
}

#[cfg(target_os = "windows")]
fn virtual_desktop_bounds() -> Result<(i32, i32, i32, i32), String> {
    let source_x = unsafe { GetSystemMetrics(SM_XVIRTUALSCREEN) };
    let source_y = unsafe { GetSystemMetrics(SM_YVIRTUALSCREEN) };
    let width = unsafe { GetSystemMetrics(SM_CXVIRTUALSCREEN) };
    let height = unsafe { GetSystemMetrics(SM_CYVIRTUALSCREEN) };
    if width <= 0 || height <= 0 {
        return Err("无法读取桌面尺寸".to_string());
    }
    Ok((source_x, source_y, width, height))
}

#[cfg(target_os = "windows")]
fn capture_desktop_region_png(source_x: i32, source_y: i32, width: i32, height: i32) -> Result<String, String> {
    unsafe {
        if width <= 0 || height <= 0 {
            return Err("请选择有效的截图区域".to_string());
        }
        // The host API also enforces a 12 MiB encoded-image limit. Keeping
        // the selected region bounded protects the local pixel buffer.
        if width > 8_000 || height > 8_000 || (width as i64 * height as i64) > 24_000_000 {
            return Err("截图区域过大，请缩小框选范围后重试".to_string());
        }
        let screen_dc = GetDC(null_mut());
        if screen_dc.is_null() {
            return Err("无法读取桌面画面".to_string());
        }
        let memory_dc = CreateCompatibleDC(screen_dc);
        if memory_dc.is_null() {
            ReleaseDC(null_mut(), screen_dc);
            return Err("无法创建截图缓冲区".to_string());
        }
        let pixel_count = width as usize * height as usize;
        let bitmap_info = BITMAPINFO {
            bmiHeader: BITMAPINFOHEADER {
                biSize: std::mem::size_of::<BITMAPINFOHEADER>() as u32,
                biWidth: width,
                biHeight: -height,
                biPlanes: 1,
                biBitCount: 32,
                biCompression: BI_RGB,
                biSizeImage: (pixel_count * 4) as u32,
                biXPelsPerMeter: 0,
                biYPelsPerMeter: 0,
                biClrUsed: 0,
                biClrImportant: 0,
            },
            bmiColors: [RGBQUAD { rgbBlue: 0, rgbGreen: 0, rgbRed: 0, rgbReserved: 0 }],
        };
        let mut raw_bits = null_mut();
        let bitmap = CreateDIBSection(memory_dc, &bitmap_info, DIB_RGB_COLORS, &mut raw_bits, null_mut(), 0);
        if bitmap.is_null() || raw_bits.is_null() {
            if !bitmap.is_null() { DeleteObject(bitmap); }
            DeleteDC(memory_dc);
            ReleaseDC(null_mut(), screen_dc);
            return Err("无法创建截图像素缓冲区".to_string());
        }
        let old_bitmap = SelectObject(memory_dc, bitmap);
        // CAPTUREBLT includes normal layered windows. Its numeric value is not
        // re-exported consistently by all windows-sys releases.
        let copied = BitBlt(memory_dc, 0, 0, width, height, screen_dc, source_x, source_y, SRCCOPY | 0x4000_0000);
        let result = if copied == 0 {
            Err("桌面截图失败".to_string())
        } else {
            let bgra = std::slice::from_raw_parts(raw_bits as *const u8, pixel_count * 4);
            let mut rgba = Vec::with_capacity(pixel_count * 4);
            for pixel in bgra.chunks_exact(4) {
                rgba.extend_from_slice(&[pixel[2], pixel[1], pixel[0], if pixel[3] == 0 { 255 } else { pixel[3] }]);
            }
            let mut png_bytes = Vec::new();
            let encoded = (|| -> Result<(), String> {
                let mut encoder = png::Encoder::new(&mut png_bytes, width as u32, height as u32);
                encoder.set_color(png::ColorType::Rgba);
                encoder.set_depth(png::BitDepth::Eight);
                let mut writer = encoder.write_header().map_err(|error| error.to_string())?;
                writer.write_image_data(&rgba).map_err(|error| error.to_string())?;
                Ok(())
            })();
            encoded.map(|_| format!("data:image/png;base64,{}", BASE64.encode(png_bytes)))
        };
        SelectObject(memory_dc, old_bitmap);
        DeleteObject(bitmap);
        DeleteDC(memory_dc);
        ReleaseDC(null_mut(), screen_dc);
        result
    }
}

#[cfg(not(target_os = "windows"))]
fn capture_desktop_region_png(_: i32, _: i32, _: i32, _: i32) -> Result<String, String> {
    Err("当前仅支持 Windows 桌面截图".to_string())
}

#[tauri::command]
fn capture_desktop_png() -> Result<String, String> {
    let (x, y, width, height) = virtual_desktop_bounds()?;
    capture_desktop_region_png(x, y, width, height)
}

#[tauri::command]
fn begin_region_capture(app: AppHandle) -> Result<(), String> {
    #[cfg(target_os = "windows")]
    {
        let (x, y, width, height) = virtual_desktop_bounds()?;
        let panel = app.get_webview_window("worker-float").ok_or("找不到桌面面板")?;
        let _ = panel.hide();
        if let Some(previous) = app.get_webview_window(REGION_CAPTURE_LABEL) {
            let _ = previous.close();
        }
        let scale = app.primary_monitor().ok().flatten().map(|monitor| monitor.scale_factor()).unwrap_or(1.0);
        WebviewWindowBuilder::new(&app, REGION_CAPTURE_LABEL, WebviewUrl::App("index.html?capture=region".into()))
            .title("选择截图区域")
            .decorations(false)
            .transparent(true)
            // Without an explicit transparent WebView background, WebView2 can
            // paint an opaque white surface before the overlay document loads.
            .background_color(Color(0, 0, 0, 0))
            .always_on_top(true)
            .skip_taskbar(true)
            .resizable(false)
            .position(x as f64 / scale, y as f64 / scale)
            .inner_size(width as f64 / scale, height as f64 / scale)
            .build()
            .map_err(|error| {
                let _ = panel.show();
                error.to_string()
            })?;
        Ok(())
    }
    #[cfg(not(target_os = "windows"))]
    {
        let _ = app;
        Err("当前仅支持 Windows 框选截图".to_string())
    }
}

#[tauri::command]
fn capture_selected_region_png(app: AppHandle, x: f64, y: f64, width: f64, height: f64, scale: f64) -> Result<String, String> {
    #[cfg(target_os = "windows")]
    {
        let (desktop_x, desktop_y, desktop_width, desktop_height) = virtual_desktop_bounds()?;
        let safe_scale = if scale.is_finite() && scale > 0.0 { scale } else { 1.0 };
        let left = desktop_x.saturating_add((x * safe_scale).round() as i32);
        let top = desktop_y.saturating_add((y * safe_scale).round() as i32);
        let requested_width = (width * safe_scale).round() as i32;
        let requested_height = (height * safe_scale).round() as i32;
        let right = (left.saturating_add(requested_width)).min(desktop_x.saturating_add(desktop_width));
        let bottom = (top.saturating_add(requested_height)).min(desktop_y.saturating_add(desktop_height));
        if left < desktop_x || top < desktop_y || right <= left || bottom <= top {
            return Err("请选择桌面范围内的区域".to_string());
        }
        if let Some(overlay) = app.get_webview_window(REGION_CAPTURE_LABEL) {
            let _ = overlay.hide();
            // Let the compositor remove the translucent selector before GDI
            // samples the desktop, so the resulting image is unshaded.
            thread::sleep(Duration::from_millis(90));
        }
        capture_desktop_region_png(left, top, right - left, bottom - top)
    }
    #[cfg(not(target_os = "windows"))]
    {
        let _ = (app, x, y, width, height, scale);
        Err("当前仅支持 Windows 框选截图".to_string())
    }
}

#[tauri::command]
fn finish_region_capture(app: AppHandle) -> Result<(), String> {
    if let Some(overlay) = app.get_webview_window(REGION_CAPTURE_LABEL) {
        let _ = overlay.close();
    }
    let panel = app.get_webview_window("worker-float").ok_or("找不到桌面面板")?;
    panel.show().map_err(|error| error.to_string())?;
    let _ = panel.set_focus();
    Ok(())
}

fn write_host_dock_status(app: &AppHandle) {
    let state = app.state::<HostDockState>();
    if !state.enabled.load(Ordering::SeqCst) {
        return;
    }
    let Some(path) = state.state_path.lock().ok().and_then(|guard| guard.clone()) else {
        return;
    };
    let Some(window) = app.get_webview_window("worker-float") else {
        return;
    };
    let position = window.outer_position().unwrap_or(PhysicalPosition::new(0, 0));
    let status = HostDockStatus {
        pid: std::process::id(),
        docked: state.docked.load(Ordering::SeqCst),
        visible: window.is_visible().unwrap_or(false),
        x: position.x,
        y: position.y,
        updated_at: now_millis(),
    };
    if let Ok(content) = serde_json::to_vec(&status) {
        let _ = fs::write(path, content);
    }
}

fn set_host_docked(app: &AppHandle, docked: bool) {
    let state = app.state::<HostDockState>();
    if state.docked.swap(docked, Ordering::SeqCst) == docked {
        return;
    }
    if !docked {
        state.desired_visible.store(true, Ordering::SeqCst);
    }
    if let Some(window) = app.get_webview_window("worker-float") {
        if !docked {
            set_native_window_owner(&window, None);
            let _ = window.set_always_on_top(true);
        }
        let _ = window.emit("panel-dock-state", docked);
    }
    write_host_dock_status(app);
}

#[cfg(target_os = "windows")]
fn set_native_window_owner(window: &WebviewWindow, owner: Option<u64>) {
    let Ok(hwnd) = window.hwnd() else { return; };
    unsafe {
        SetWindowLongPtrW(
            hwnd.0 as windows_sys::Win32::Foundation::HWND,
            GWLP_HWNDPARENT,
            owner.unwrap_or(0) as isize,
        );
    }
}

#[cfg(not(target_os = "windows"))]
fn set_native_window_owner(_window: &WebviewWindow, _owner: Option<u64>) {}

fn start_host_dock_bridge(app: AppHandle, control_path: PathBuf, state_path: PathBuf) {
    {
        let state = app.state::<HostDockState>();
        state.enabled.store(true, Ordering::SeqCst);
        state.docked.store(true, Ordering::SeqCst);
        state.desired_visible.store(false, Ordering::SeqCst);
        *state.state_path.lock().unwrap() = Some(state_path);
    }
    if let Some(window) = app.get_webview_window("worker-float") {
        let _ = window.hide();
    }

    thread::spawn(move || {
        let mut last_revision: Option<u64> = None;
        loop {
            thread::sleep(Duration::from_millis(120));
            let Ok(content) = fs::read_to_string(&control_path) else {
                continue;
            };
            let Ok(control) = serde_json::from_str::<HostDockControl>(&content) else {
                continue;
            };
            if last_revision == Some(control.revision) {
                continue;
            }
            last_revision = Some(control.revision);
            let state = app.state::<HostDockState>();
            state.desired_visible.store(control.visible, Ordering::SeqCst);
            state.docked.store(control.docked, Ordering::SeqCst);
            *state.owner_hwnd.lock().unwrap() = control.owner_hwnd;
            let Some(window) = app.get_webview_window("worker-float") else {
                return;
            };
            if control.docked {
                state.applying.store(true, Ordering::SeqCst);
                set_native_window_owner(&window, control.owner_hwnd);
                let _ = window.set_always_on_top(false);
                let _ = resize_panel(&window, ORNAMENT_HEIGHT);
                if control.physical {
                    let _ = window.set_position(PhysicalPosition::new(control.x.round() as i32, control.y.round() as i32));
                } else {
                    let _ = window.set_position(LogicalPosition::new(control.x, control.y));
                }
                if control.visible {
                    let _ = window.show();
                } else {
                    let _ = window.hide();
                }
                let _ = window.emit("panel-dock-state", true);
                thread::sleep(Duration::from_millis(260));
                if let Ok(position) = window.outer_position() {
                    *state.expected_position.lock().unwrap() = Some(position);
                }
                state.applying.store(false, Ordering::SeqCst);
            } else {
                set_native_window_owner(&window, None);
                let _ = window.set_always_on_top(true);
                let _ = window.emit("panel-dock-state", false);
                if control.visible {
                    let _ = window.show();
                }
            }
            write_host_dock_status(&app);
        }
    });
}

fn handle_host_dock_move(app: &AppHandle, position: PhysicalPosition<i32>) -> bool {
    let state = app.state::<HostDockState>();
    if !state.enabled.load(Ordering::SeqCst) {
        return false;
    }
    if state.applying.load(Ordering::SeqCst) {
        return true;
    }
    let expected = state.expected_position.lock().ok().and_then(|guard| *guard);
    if !state.docked.load(Ordering::SeqCst) {
        if state.drag_armed.load(Ordering::SeqCst) {
            schedule_host_drag_finish(app.clone());
            return true;
        }
        return false;
    }
    if !state.drag_armed.load(Ordering::SeqCst) {
        return true;
    }
    let moved_away = expected
        .map(|target| (position.x - target.x).abs() > 16 || (position.y - target.y).abs() > 16)
        .unwrap_or(true);
    if moved_away {
        set_host_docked(app, false);
        schedule_host_drag_finish(app.clone());
    }
    true
}

#[tauri::command]
fn begin_panel_drag(app: AppHandle, state: tauri::State<'_, HostDockState>) {
    state.drag_armed.store(true, Ordering::SeqCst);
    let generation = state.move_generation.fetch_add(1, Ordering::SeqCst) + 1;
    thread::spawn(move || {
        thread::sleep(Duration::from_millis(1_200));
        let state = app.state::<HostDockState>();
        if state.move_generation.load(Ordering::SeqCst) == generation
            && state.docked.load(Ordering::SeqCst)
        {
            state.drag_armed.store(false, Ordering::SeqCst);
        }
    });
}

fn finish_host_drag(app: &AppHandle) {
    let state = app.state::<HostDockState>();
    state.drag_armed.store(false, Ordering::SeqCst);
    if state.docked.load(Ordering::SeqCst) || !state.enabled.load(Ordering::SeqCst) {
        return;
    }
    let expected = state.expected_position.lock().ok().and_then(|guard| *guard);
    let Some(window) = app.get_webview_window("worker-float") else { return; };
    let Ok(position) = window.outer_position() else { return; };
    let close_to_anchor = expected
        .map(|target| (position.x - target.x).abs() <= 96 && (position.y - target.y).abs() <= 96)
        .unwrap_or(false);
    if !close_to_anchor {
        return;
    }
    state.applying.store(true, Ordering::SeqCst);
    let owner = state.owner_hwnd.lock().ok().and_then(|guard| *guard);
    set_native_window_owner(&window, owner);
    let _ = window.set_always_on_top(false);
    let _ = resize_panel(&window, ORNAMENT_HEIGHT);
    if let Some(target) = expected {
        let _ = window.set_position(target);
    }
    state.docked.store(true, Ordering::SeqCst);
    state.desired_visible.store(true, Ordering::SeqCst);
    let _ = window.emit("panel-dock-state", true);
    state.applying.store(false, Ordering::SeqCst);
    write_host_dock_status(app);
}

fn schedule_host_drag_finish(app: AppHandle) {
    let generation = {
        let state = app.state::<HostDockState>();
        state.move_generation.fetch_add(1, Ordering::SeqCst) + 1
    };
    thread::spawn(move || {
        thread::sleep(Duration::from_millis(220));
        let state = app.state::<HostDockState>();
        if state.move_generation.load(Ordering::SeqCst) == generation
            && state.drag_armed.load(Ordering::SeqCst)
        {
            finish_host_drag(&app);
        }
    });
}

#[tauri::command]
fn panel_bootstrap(app: AppHandle) -> PanelBootstrap {
    PanelBootstrap {
        api_url: std::env::var("CHACO_DESKTOP_PANEL_URL").unwrap_or_default().trim().trim_end_matches('/').to_string(),
        token: std::env::var("CHACO_DESKTOP_PANEL_TOKEN").unwrap_or_default(),
        voice_url: std::env::var("CHACO_VOICE_PANEL_URL").unwrap_or_default(),
        voice_token: std::env::var("CHACO_VOICE_PANEL_TOKEN").unwrap_or_default(),
        voice_open_url: std::env::var("CHACO_VOICE_OPEN_URL").unwrap_or_default(),
        docked: app.state::<HostDockState>().docked.load(Ordering::SeqCst),
    }
}

fn max_panel_height(window: &WebviewWindow) -> u32 {
    let fallback = EXPANDED_PREFERRED_HEIGHT;
    let Ok(position) = window.outer_position() else { return fallback; };
    let Ok(Some(monitor)) = window.current_monitor() else { return fallback; };
    let work_area = monitor.work_area();
    let bottom = work_area.position.y + work_area.size.height as i32 - BOTTOM_MARGIN;
    let available_physical = bottom.saturating_sub(position.y).max(ORNAMENT_HEIGHT as i32);
    let scale = window.scale_factor().unwrap_or(1.0);
    (available_physical as f64 / scale).floor() as u32
}

fn resize_panel(window: &WebviewWindow, requested_height: u32) -> Result<(), String> {
    let height = requested_height.max(ORNAMENT_HEIGHT).min(max_panel_height(window));
    // Tauri config is expressed in logical pixels. Keeping native resize in
    // that same coordinate system avoids high-DPI overflow and blank space.
    window.set_size(LogicalSize::new(PANEL_WIDTH, height)).map_err(|error| error.to_string())
}

fn dock_window_right(window: &WebviewWindow) {
    let (Ok(Some(monitor)), Ok(size)) = (window.primary_monitor(), window.outer_size()) else { return; };
    let work_area = monitor.work_area();
    let x = work_area.position.x + work_area.size.width as i32 - size.width as i32;
    let y = work_area.position.y + START_TOP_OFFSET;
    let _ = window.set_position(PhysicalPosition::new(x, y));
    let _ = window.emit("panel-edge-state", false);
}

fn move_panel_to_right_edge(window: &WebviewWindow, hidden: bool) -> Result<(), String> {
    let monitor = window
        .current_monitor()
        .ok()
        .flatten()
        .or_else(|| window.primary_monitor().ok().flatten())
        .ok_or_else(|| "无法确定面板所在显示器".to_string())?;
    let work_area = monitor.work_area();
    let size = window.outer_size().map_err(|error| error.to_string())?;
    let position = window.outer_position().map_err(|error| error.to_string())?;
    let scale = window.scale_factor().unwrap_or(1.0);
    let reveal_width = ((EDGE_REVEAL_WIDTH as f64 * scale).round() as i32).max(1);
    let work_right = work_area.position.x + work_area.size.width as i32;
    let work_bottom = work_area.position.y + work_area.size.height as i32;
    let x = if hidden {
        work_right - reveal_width
    } else {
        work_right - size.width as i32
    };
    let max_y = (work_bottom - size.height as i32).max(work_area.position.y);
    let y = position.y.clamp(work_area.position.y, max_y);
    window
        .set_position(PhysicalPosition::new(x, y))
        .map_err(|error| error.to_string())?;
    if hidden {
        // The edge pocket is deliberately a compact target. Resizing here in
        // the native layer also wins against a late frontend fit-height call.
        resize_panel(window, ORNAMENT_HEIGHT)?;
    }
    let _ = window.emit("panel-edge-state", hidden);
    Ok(())
}

fn panel_is_edge_hidden(window: &WebviewWindow) -> bool {
    let Some(monitor) = window
        .current_monitor()
        .ok()
        .flatten()
        .or_else(|| window.primary_monitor().ok().flatten())
    else {
        return false;
    };
    let (Ok(position), Ok(scale)) = (window.outer_position(), window.scale_factor()) else {
        return false;
    };
    let work_area = monitor.work_area();
    let reveal_width = ((EDGE_REVEAL_WIDTH as f64 * scale).round() as i32).max(1);
    let hidden_x = work_area.position.x + work_area.size.width as i32 - reveal_width;
    position.x >= hidden_x - 2
}

fn maybe_hide_panel_at_right_edge(window: &WebviewWindow, position: PhysicalPosition<i32>) {
    let Some(monitor) = window
        .current_monitor()
        .ok()
        .flatten()
        .or_else(|| window.primary_monitor().ok().flatten())
    else {
        return;
    };
    let Ok(size) = window.outer_size() else { return; };
    let work_area = monitor.work_area();
    let scale = window.scale_factor().unwrap_or(1.0);
    let reveal_width = ((EDGE_REVEAL_WIDTH as f64 * scale).round() as i32).max(1);
    let work_right = work_area.position.x + work_area.size.width as i32;
    let hidden_x = work_right - reveal_width;

    // Programmatic movement into the edge pocket also emits `Moved`; avoid
    // snapping and re-emitting once the reveal rail is already in place.
    if (position.x - hidden_x).abs() <= 2 {
        return;
    }

    let outside_width = (position.x + size.width as i32 - work_right).max(0);
    if outside_width * 100 >= size.width as i32 * EDGE_HIDE_OUTSIDE_PERCENT {
        let _ = move_panel_to_right_edge(window, true);
    }
}

fn show_worker_panel(app: &AppHandle) {
    if let Some(window) = app.get_webview_window("worker-float") {
        let dock = app.state::<HostDockState>();
        if dock.docked.load(Ordering::SeqCst) && !dock.desired_visible.load(Ordering::SeqCst) {
            return;
        }
        if !dock.docked.load(Ordering::SeqCst) {
            dock_window_right(&window);
        }
        let _ = window.show();
        let _ = window.set_focus();
    }
}

fn toggle_worker_panel(app: &AppHandle) {
    let Some(window) = app.get_webview_window("worker-float") else { return; };
    if window.is_visible().unwrap_or(false) {
        let _ = window.emit("panel-hidden", ());
        let _ = window.hide();
    } else {
        show_worker_panel(app);
    }
}

#[tauri::command]
fn set_panel_expanded(window: WebviewWindow, state: tauri::State<'_, HostDockState>, expanded: bool) -> Result<(), String> {
    let height = if expanded && !state.docked.load(Ordering::SeqCst) && !panel_is_edge_hidden(&window) {
        EXPANDED_PREFERRED_HEIGHT
    } else {
        ORNAMENT_HEIGHT
    };
    resize_panel(&window, height)
}

#[tauri::command]
fn set_panel_height(window: WebviewWindow, state: tauri::State<'_, HostDockState>, height: u32) -> Result<(), String> {
    resize_panel(
        &window,
        if state.docked.load(Ordering::SeqCst) || panel_is_edge_hidden(&window) { ORNAMENT_HEIGHT } else { height },
    )
}

#[tauri::command]
fn set_panel_edge_hidden(window: WebviewWindow, hidden: bool) -> Result<(), String> {
    move_panel_to_right_edge(&window, hidden)
}


// ---------------------------------------------------------------------------
// Local Worker service supervision
//
// A standalone node should not depend on someone remembering to start the
// Python service.  The panel probes the configured endpoint first, starts the
// service only when nothing is listening, and then keeps the process alive.
// A service the owner started manually is never touched (the port probe wins).
// ---------------------------------------------------------------------------

const WORKER_SPAWN_GRACE: Duration = Duration::from_secs(4);
const WORKER_RESTART_MIN: Duration = Duration::from_secs(3);
const WORKER_RESTART_MAX: Duration = Duration::from_secs(60);
#[cfg(target_os = "windows")]
const CREATE_NO_WINDOW_FLAG: u32 = 0x0800_0000;

#[derive(Default)]
struct WorkerService {
    child: Mutex<Option<Child>>,
    command: Mutex<Option<Vec<String>>>,
    envs: Mutex<Vec<(String, String)>>,
    workdir: Mutex<Option<PathBuf>>,
    endpoint: Mutex<Option<(String, u16)>>,
    auto_start: AtomicBool,
    monitoring: AtomicBool,
    stopping: AtomicBool,
    last_spawn: Mutex<Option<Instant>>,
}

impl WorkerService {
    fn shutdown(&self) {
        self.stopping.store(true, Ordering::SeqCst);
        if let Ok(mut guard) = self.child.lock() {
            if let Some(mut child) = guard.take() {
                let _ = child.kill();
                let _ = child.wait();
            }
        }
    }
}

struct ServiceCandidate {
    argv: Vec<String>,
    envs: Vec<(String, String)>,
    workdir: Option<PathBuf>,
}

fn parse_worker_endpoint(value: &str) -> Option<(String, u16)> {
    let raw = value.trim();
    if raw.is_empty() {
        return None;
    }
    let without_scheme = raw.split("://").nth(1).unwrap_or(raw);
    let authority = without_scheme.split('/').next().unwrap_or(without_scheme);
    let (host, port) = match authority.rsplit_once(':') {
        Some((host, port)) if !host.is_empty() && !port.is_empty() => {
            (host.trim_matches(['[', ']']).to_string(), port.parse::<u16>().ok()?)
        }
        _ => (authority.trim_matches(['[', ']']).to_string(), 7100u16),
    };
    if host.is_empty() {
        return None;
    }
    Some((host, port))
}

fn worker_loopback(host: &str) -> bool {
    matches!(host, "127.0.0.1" | "localhost" | "::1")
}

fn tcp_alive(host: &str, port: u16) -> bool {
    let Ok(addrs) = (host, port).to_socket_addrs() else {
        return false;
    };
    for addr in addrs {
        if TcpStream::connect_timeout(&addr, Duration::from_millis(700)).is_ok() {
            return true;
        }
    }
    false
}

fn service_argv(prefix: Vec<String>, host: &str, port: u16, token: &str) -> Vec<String> {
    let mut argv = prefix;
    argv.extend([
        "--host".to_string(),
        host.to_string(),
        "--port".to_string(),
        port.to_string(),
    ]);
    if !token.trim().is_empty() {
        argv.extend(["--token".to_string(), token.trim().to_string()]);
    }
    argv
}

fn resolve_service_candidates(
    app: &AppHandle,
    host: &str,
    port: u16,
    token: &str,
) -> Vec<ServiceCandidate> {
    // The panel connects to 127.0.0.1, but the service itself has to accept the
    // main system from another machine, so a loopback endpoint still binds all
    // interfaces.
    let bind_host = if worker_loopback(host) { "0.0.0.0" } else { host };
    let mut envs: Vec<(String, String)> = vec![
        ("CHACO_WORKER_HOST".to_string(), bind_host.to_string()),
        ("CHACO_WORKER_PORT".to_string(), port.to_string()),
    ];
    if !token.trim().is_empty() {
        envs.push((
            "CHACO_WORKER_SHARED_TOKEN".to_string(),
            token.trim().to_string(),
        ));
    }
    let _ = app;
    let exe_dir = std::env::current_exe()
        .ok()
        .and_then(|path| path.parent().map(|dir| dir.to_path_buf()));
    let resource_dir = app.path().resource_dir().ok();
    let mut candidates: Vec<ServiceCandidate> = Vec::new();

    // 1) A packaged Worker beside the panel executable.
    if let Some(dir) = exe_dir.as_ref() {
        for name in ["chaco-worker.exe", "chaco-worker"] {
            let binary = dir.join(name);
            if binary.is_file() {
                candidates.push(ServiceCandidate {
                    argv: service_argv(
                        vec![binary.to_string_lossy().to_string()],
                        bind_host,
                        port,
                        token,
                    ),
                    envs: envs.clone(),
                    workdir: Some(dir.clone()),
                });
            }
        }
    }

    // 2) `python -m chaco_worker` from a source checkout or a bundle.
    let mut roots: Vec<PathBuf> = Vec::new();
    if let Ok(value) = std::env::var("CHACO_WORKER_PYTHONPATH") {
        if !value.trim().is_empty() {
            roots.push(PathBuf::from(value));
        }
    }
    if let Some(dir) = resource_dir.as_ref() {
        roots.push(dir.join("worker-runtime"));
    }
    roots.push(PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("..").join(".."));
    if let Some(dir) = exe_dir.as_ref() {
        roots.push(dir.clone());
    }
    let package_root = roots
        .into_iter()
        .find(|root| root.join("chaco_worker").join("__main__.py").is_file());
    if let Some(root) = package_root {
        let root = root.canonicalize().unwrap_or(root);
        let mut python_envs = envs.clone();
        python_envs.push((
            "PYTHONPATH".to_string(),
            root.to_string_lossy().to_string(),
        ));
        let mut interpreters: Vec<Vec<String>> = Vec::new();
        if let Ok(value) = std::env::var("CHACO_WORKER_PYTHON") {
            if !value.trim().is_empty() {
                interpreters.push(vec![value.trim().to_string()]);
            }
        }
        if let Some(dir) = resource_dir.as_ref() {
            let bundled_python = dir
                .join("python-env")
                .join(if cfg!(target_os = "windows") { "python.exe" } else { "bin/python3" });
            if bundled_python.is_file() {
                interpreters.push(vec![bundled_python.to_string_lossy().to_string()]);
            }
        }
        interpreters.push(vec!["python".to_string()]);
        interpreters.push(vec!["py".to_string(), "-3".to_string()]);
        for interpreter in interpreters {
            let mut prefix = interpreter;
            prefix.extend(["-m".to_string(), "chaco_worker".to_string()]);
            candidates.push(ServiceCandidate {
                argv: service_argv(prefix, bind_host, port, token),
                envs: python_envs.clone(),
                workdir: Some(root.clone()),
            });
        }
    }
    candidates
}

fn spawn_worker_service(
    app: &AppHandle,
    state: &WorkerService,
    candidate: &ServiceCandidate,
) -> Result<(), String> {
    let log_path = app
        .path()
        .app_data_dir()
        .map(|dir| dir.join("worker-service.log"))
        .unwrap_or_else(|_| PathBuf::from("worker-service.log"));
    if let Some(parent) = log_path.parent() {
        let _ = fs::create_dir_all(parent);
    }
    let stdout = fs::OpenOptions::new()
        .create(true)
        .append(true)
        .open(&log_path)
        .map_err(|error| format!("cannot open {}: {error}", log_path.display()))?;
    let stderr = stdout
        .try_clone()
        .map_err(|error| format!("cannot clone log handle: {error}"))?;
    let mut command = Command::new(&candidate.argv[0]);
    command
        .args(&candidate.argv[1..])
        .envs(
            candidate
                .envs
                .iter()
                .map(|(key, value)| (key.as_str(), value.as_str())),
        )
        .stdin(Stdio::null())
        .stdout(stdout)
        .stderr(stderr);
    if let Some(dir) = candidate.workdir.as_ref() {
        command.current_dir(dir);
    }
    #[cfg(target_os = "windows")]
    {
        use std::os::windows::process::CommandExt;
        command.creation_flags(CREATE_NO_WINDOW_FLAG);
    }
    let child = command
        .spawn()
        .map_err(|error| format!("{}: {error}", candidate.argv[0]))?;
    *state.child.lock().unwrap() = Some(child);
    *state.command.lock().unwrap() = Some(candidate.argv.clone());
    *state.envs.lock().unwrap() = candidate.envs.clone();
    *state.workdir.lock().unwrap() = candidate.workdir.clone();
    Ok(())
}

fn ensure_worker_monitor(app: AppHandle) {
    {
        let state = app.state::<WorkerService>();
        if state.monitoring.swap(true, Ordering::SeqCst) {
            return;
        }
    }
    thread::spawn(move || worker_monitor_loop(app));
}

fn worker_monitor_loop(app: AppHandle) {
    let mut backoff = WORKER_RESTART_MIN;
    loop {
        thread::sleep(Duration::from_millis(900));
        let (host, port) = {
            let state = app.state::<WorkerService>();
            if state.stopping.load(Ordering::SeqCst) || !state.auto_start.load(Ordering::SeqCst) {
                state.monitoring.store(false, Ordering::SeqCst);
                return;
            }
            let Some(endpoint) = state.endpoint.lock().unwrap().clone() else {
                state.monitoring.store(false, Ordering::SeqCst);
                return;
            };
            endpoint
        };
        let exited = {
            let state = app.state::<WorkerService>();
            let mut guard = state.child.lock().unwrap();
            match guard.as_mut() {
                None => {
                    state.monitoring.store(false, Ordering::SeqCst);
                    return;
                }
                Some(child) => match child.try_wait() {
                    Ok(Some(_)) => {
                        *guard = None;
                        true
                    }
                    Ok(None) => false,
                    Err(_) => {
                        *guard = None;
                        true
                    }
                },
            }
        };
        if !exited {
            continue;
        }
        thread::sleep(backoff);
        {
            let state = app.state::<WorkerService>();
            if state.stopping.load(Ordering::SeqCst) || !state.auto_start.load(Ordering::SeqCst) {
                state.monitoring.store(false, Ordering::SeqCst);
                return;
            }
        }
        // The owner may have started the service manually in the meantime.
        if tcp_alive(&host, port) {
            backoff = WORKER_RESTART_MIN;
            continue;
        }
        let candidate = {
            let state = app.state::<WorkerService>();
            let argv = state.command.lock().unwrap().clone();
            let envs = state.envs.lock().unwrap().clone();
            let workdir = state.workdir.lock().unwrap().clone();
            argv.map(|argv| ServiceCandidate {
                argv,
                envs,
                workdir,
            })
        };
        let Some(candidate) = candidate else {
            let state = app.state::<WorkerService>();
            state.monitoring.store(false, Ordering::SeqCst);
            return;
        };
        let result = {
            let state = app.state::<WorkerService>();
            spawn_worker_service(&app, &state, &candidate)
        };
        backoff = if result.is_ok() {
            WORKER_RESTART_MIN
        } else {
            (backoff * 2).min(WORKER_RESTART_MAX)
        };
    }
}

#[tauri::command]
fn ensure_worker_service(app: AppHandle, worker_url: String, token: String, auto_start: bool) -> Result<serde_json::Value, String> {
    let state = app.state::<WorkerService>();
    state.auto_start.store(auto_start, Ordering::SeqCst);
    state.stopping.store(false, Ordering::SeqCst);
    let Some((host, port)) = parse_worker_endpoint(&worker_url) else {
        return Ok(serde_json::json!({"status": "invalid_url"}));
    };
    if !worker_loopback(&host) {
        // A remote endpoint is not ours to start.
        return Ok(serde_json::json!({"status": "remote"}));
    }
    *state.endpoint.lock().unwrap() = Some((host.clone(), port));
    if tcp_alive(&host, port) {
        return Ok(serde_json::json!({"status": "reachable"}));
    }
    if !auto_start {
        return Ok(serde_json::json!({"status": "disabled"}));
    }
    {
        let mut last = state.last_spawn.lock().unwrap();
        if let Some(at) = *last {
            if at.elapsed() < WORKER_SPAWN_GRACE {
                return Ok(serde_json::json!({"status": "starting"}));
            }
        }
        *last = Some(Instant::now());
    }
    {
        let mut guard = state.child.lock().unwrap();
        if let Some(child) = guard.as_mut() {
            match child.try_wait() {
                Ok(None) => return Ok(serde_json::json!({"status": "starting"})),
                _ => *guard = None,
            }
        }
    }
    let candidates = resolve_service_candidates(&app, &host, port, &token);
    let mut errors: Vec<String> = Vec::new();
    for candidate in candidates {
        match spawn_worker_service(&app, &state, &candidate) {
            Ok(()) => {
                ensure_worker_monitor(app.clone());
                return Ok(serde_json::json!({"status": "started", "command": candidate.argv}));
            }
            Err(error) => errors.push(error),
        }
    }
    Ok(serde_json::json!({"status": "no_launcher", "errors": errors}))
}

/// Register or remove this panel in the current user's login startup list.
///
/// It writes HKCU\...\Run directly so the panel does not need an extra
/// autostart plugin; the value is the current executable path.
/// Copy text with the Windows clipboard directly.
///
/// The WebView clipboard API behaves inconsistently in the packaged shell
/// (security-origin dependent), so the panel writes through `clip` instead.
#[tauri::command]
fn copy_to_clipboard(text: String) -> Result<(), String> {
    #[cfg(windows)]
    {
        use std::io::Write;
        use std::os::windows::process::CommandExt;
        let mut child = std::process::Command::new("clip.exe")
            .stdin(std::process::Stdio::piped())
            .stdout(std::process::Stdio::null())
            .stderr(std::process::Stdio::piped())
            .creation_flags(0x0800_0000) // CREATE_NO_WINDOW
            .spawn()
            .map_err(|e| e.to_string())?;
        if let Some(mut stdin) = child.stdin.take() {
            stdin.write_all(text.as_bytes()).map_err(|e| e.to_string())?;
        }
        let output = child.wait_with_output().map_err(|e| e.to_string())?;
        if !output.status.success() {
            return Err(String::from_utf8_lossy(&output.stderr).to_string());
        }
        Ok(())
    }
    #[cfg(not(windows))]
    {
        let _ = text;
        Err("clipboard helper is Windows-only".to_string())
    }
}

#[tauri::command]
fn set_panel_autostart(enabled: bool) -> Result<(), String> {
    let exe = std::env::current_exe().map_err(|e| e.to_string())?;
    let exe_path = exe.to_string_lossy().to_string();
    let key = "HKCU\\Software\\Microsoft\\Windows\\CurrentVersion\\Run";
    let name = "ChacoWorkerPanel";

    #[cfg(windows)]
    {
        let mut cmd = std::process::Command::new("reg");
        if enabled {
            cmd.args([
                "add", key, "/v", name, "/t", "REG_SZ", "/d", &format!("\"{}\"", exe_path), "/f",
            ]);
        } else {
            cmd.args(["delete", key, "/v", name, "/f"]);
        }
        let output = cmd.output().map_err(|e| e.to_string())?;
        if enabled && !output.status.success() {
            return Err(String::from_utf8_lossy(&output.stderr).to_string());
        }
        Ok(())
    }

    #[cfg(not(windows))]
    {
        let _ = (key, name, exe_path);
        Err("autostart is only implemented on Windows".to_string())
    }
}

#[tauri::command]
fn set_worker_autostart(app: AppHandle, enabled: bool) -> Result<(), String> {
    let state = app.state::<WorkerService>();
    state.auto_start.store(enabled, Ordering::SeqCst);
    if !enabled {
        // Stop only the process this panel started; a manual service is not
        // in `child` and therefore untouched.
        state.shutdown();
        state.stopping.store(false, Ordering::SeqCst);
    }
    Ok(())
}

fn main() {
    tauri::Builder::default()
        .manage(WorkerService::default())
        .manage(HostDockState::default())
        .invoke_handler(tauri::generate_handler![
            set_panel_expanded, set_panel_height, set_panel_edge_hidden, begin_panel_drag,
            list_shortcuts, add_shortcut_paths,
            create_shortcut_category, set_shortcut_category, remove_shortcut,
            open_shortcut_target, open_web_url, choose_shortcut_paths,
            capture_desktop_png, begin_region_capture, capture_selected_region_png,
            finish_region_capture, panel_bootstrap, load_panel_settings, save_panel_settings,
            save_panel_announcer_settings, ensure_worker_service, set_worker_autostart,
            set_panel_autostart, copy_to_clipboard
        ])
        .setup(|app| {
            monitor_integrated_host(app.handle().clone());
            let control_path = std::env::var("CHACO_WORKER_DOCK_CONTROL")
                .ok()
                .filter(|value| !value.trim().is_empty())
                .map(PathBuf::from);
            let state_path = std::env::var("CHACO_WORKER_DOCK_STATE")
                .ok()
                .filter(|value| !value.trim().is_empty())
                .map(PathBuf::from);
            if let (Some(control_path), Some(state_path)) = (control_path, state_path) {
                start_host_dock_bridge(app.handle().clone(), control_path, state_path);
            } else if let Some(window) = app.get_webview_window("worker-float") {
                dock_window_right(&window);
            }

            let toggle_item = MenuItem::with_id(
                app,
                "toggle-panel",
                "显示/隐藏面板",
                true,
                None::<&str>,
            )?;
            let quit_item = MenuItem::with_id(
                app,
                "quit",
                "退出 Chaco Worker",
                true,
                None::<&str>,
            )?;
            let tray_menu = Menu::with_items(app, &[&toggle_item, &quit_item])?;
            let mut tray = TrayIconBuilder::new()
                .tooltip("Chaco Worker")
                .menu(&tray_menu)
                .show_menu_on_left_click(false)
                .on_menu_event(|app, event| match event.id().as_ref() {
                    "toggle-panel" => toggle_worker_panel(app),
                    "quit" => app.exit(0),
                    _ => {}
                })
                .on_tray_icon_event(|tray, event| {
                    if let TrayIconEvent::Click {
                        button: MouseButton::Left,
                        button_state: MouseButtonState::Up,
                        ..
                    } = event
                    {
                        show_worker_panel(tray.app_handle());
                    }
                });
            if let Some(icon) = app.default_window_icon() {
                tray = tray.icon(icon.clone());
            }
            tray.build(app)?;
            Ok(())
        })
        .on_window_event(|window, event| {
            if window.label() == "worker-float" {
                match event {
                    WindowEvent::CloseRequested { api, .. } => {
                        api.prevent_close();
                        if let Some(panel) = window.app_handle().get_webview_window("worker-float") {
                            let _ = panel.emit("panel-hidden", ());
                        }
                        let _ = window.hide();
                    }
                    WindowEvent::Moved(position) => {
                        if handle_host_dock_move(window.app_handle(), *position) {
                            return;
                        }
                        if let Some(panel) = window.app_handle().get_webview_window("worker-float") {
                            maybe_hide_panel_at_right_edge(&panel, *position);
                        }
                    }
                    _ => {}
                }
            }
        })
        .build(tauri::generate_context!())
        .expect("error while building Chaco Worker desktop")
        .run(|app_handle, event| {
            if let RunEvent::Exit = event {
                let state = app_handle.state::<WorkerService>();
                state.shutdown();
            }
        });
}
