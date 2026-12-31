use serde_json::Value;
use std::io::{BufRead, BufReader, Write};
use std::path::PathBuf;
use std::process::{Command, Stdio};
use std::collections::HashMap;
use std::sync::{Arc, Mutex};
use tauri::{AppHandle, Emitter, State};

#[derive(Default)]
struct PlannerProcesses(Arc<Mutex<HashMap<String, Arc<Mutex<std::process::Child>>>>>);

fn python_path() -> String {
    for candidate in ["/opt/homebrew/bin/python3", "/usr/local/bin/python3", "/usr/bin/python3"] {
        if PathBuf::from(candidate).exists() {
            return candidate.to_string();
        }
    }
    "python3".to_string()
}

#[tauri::command]
fn start_loop(app: AppHandle, request: Value) -> Result<(), String> {
    let repo_value = request.get("repo").and_then(Value::as_str)
        .ok_or_else(|| "repo must be a non-empty path".to_string())?;
    let repo = PathBuf::from(repo_value);
    if !repo.is_dir() {
        return Err("Selected repository does not exist".to_string());
    }

    std::thread::spawn(move || {
        let engine_root = PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("../..");
        // Finder-launched apps do not inherit the Homebrew PATH that Terminal has.
        // Codex uses Node internally, so expose the standard Mac tool locations.
        let inherited_path = std::env::var("PATH").unwrap_or_default();
        let app_path = format!("/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:{inherited_path}");
        let payload = serde_json::to_string(&request).unwrap_or_default();

        let child_result = Command::new(python_path())
            .args(["-m", "loop_engine.bridge"])
            .current_dir(&repo)
            .env("PYTHONPATH", engine_root)
            .env("PATH", app_path)
            .stdin(Stdio::piped())
            .stdout(Stdio::piped())
            .stderr(Stdio::piped())
            .spawn();

        let mut child = match child_result {
            Ok(child) => child,
            Err(error) => {
                let _ = app.emit("loop-event", serde_json::json!({"type":"error", "message": error.to_string()}));
                return;
            }
        };
        if let Some(mut stdin) = child.stdin.take() {
            let _ = stdin.write_all(payload.as_bytes());
        }
        if let Some(stdout) = child.stdout.take() {
            for line in BufReader::new(stdout).lines().flatten() {
                if let Ok(value) = serde_json::from_str::<Value>(&line) {
                    let _ = app.emit("loop-event", value);
                }
            }
        }
        let _ = child.wait();
    });
    Ok(())
}

fn bridge_request(request: &Value) -> Result<Value, String> {
    let repo_value = request.get("repo").and_then(Value::as_str)
        .ok_or_else(|| "repo must be a non-empty path".to_string())?;
    let repo = PathBuf::from(repo_value);
    if !repo.is_dir() {
        return Err("Selected repository does not exist".to_string());
    }
    let engine_root = PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("../..");
    let inherited_path = std::env::var("PATH").unwrap_or_default();
    let app_path = format!("/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:{inherited_path}");
    let mut child = Command::new(python_path())
        .args(["-m", "loop_engine.bridge"])
        .current_dir(&repo)
        .env("PYTHONPATH", engine_root)
        .env("PATH", app_path)
        .stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .stderr(Stdio::piped())
        .spawn()
        .map_err(|error| format!("Could not start Loop bridge: {error}"))?;
    if let Some(mut stdin) = child.stdin.take() {
        stdin.write_all(serde_json::to_string(request).unwrap_or_default().as_bytes())
            .map_err(|error| format!("Could not send bridge request: {error}"))?;
    }
    let output = child.wait_with_output().map_err(|error| format!("Bridge failed: {error}"))?;
    let lines: Vec<Value> = String::from_utf8_lossy(&output.stdout).lines()
        .filter_map(|line| serde_json::from_str::<Value>(line).ok()).collect();
    let response = lines.last().cloned().ok_or_else(|| {
        let stderr = String::from_utf8_lossy(&output.stderr);
        format!("Bridge returned no structured response: {stderr}")
    })?;
    if response.get("type").and_then(Value::as_str) == Some("error") {
        return Err(response.get("message").and_then(Value::as_str).unwrap_or("Unknown bridge error").to_string());
    }
    Ok(response)
}

#[tauri::command]
fn control_continuous_run(request: Value) -> Result<Value, String> {
    bridge_request(&request)
}

#[tauri::command]
fn recover_continuous_run(request: Value) -> Result<Value, String> {
    bridge_request(&request)
}

#[tauri::command]
fn discover_signal_sources(request: Value) -> Result<Value, String> {
    bridge_request(&request)
}

#[tauri::command]
fn list_continuous_runs(request: Value) -> Result<Value, String> {
    bridge_request(&request)
}

#[tauri::command]
fn preflight(request: Value) -> Result<Value, String> {
    bridge_request(&request)
}

#[tauri::command]
fn codex_status(request: Value) -> Result<Value, String> {
    bridge_request(&request)
}

#[tauri::command]
fn start_planner_chat(app: AppHandle, state: State<'_, PlannerProcesses>, request: Value) -> Result<(), String> {
    let request_id = request.get("request_id").and_then(Value::as_str)
        .ok_or_else(|| "request_id is required".to_string())?.to_string();
    let workspace = request.get("workspace").and_then(Value::as_str).map(PathBuf::from);
    if let Some(path) = &workspace {
        if !path.is_dir() { return Err("Selected workspace does not exist".to_string()); }
    }
    let engine_root = PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("../..");
    let current_dir = workspace.unwrap_or_else(|| engine_root.clone());
    let inherited_path = std::env::var("PATH").unwrap_or_default();
    let app_path = format!("/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:{inherited_path}");
    let payload = serde_json::to_string(&serde_json::json!({
        "action": "planner_chat", "request_id": request_id, "messages": request.get("messages"),
        "workspace": request.get("workspace"),
    })).unwrap_or_default();
    let mut child = Command::new(python_path())
        .args(["-m", "loop_engine.bridge"])
        .current_dir(current_dir)
        .env("PYTHONPATH", engine_root)
        .env("PATH", app_path)
        .stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .stderr(Stdio::null())
        .spawn()
        .map_err(|error| format!("Could not start Planner: {error}"))?;
    if let Some(mut stdin) = child.stdin.take() { stdin.write_all(payload.as_bytes()).map_err(|error| error.to_string())?; }
    let stdout = child.stdout.take();
    let handle = Arc::new(Mutex::new(child));
    state.0.lock().map_err(|_| "Planner process state is unavailable".to_string())?.insert(request_id.clone(), handle.clone());
    let processes = state.0.clone();
    std::thread::spawn(move || {
        if let Some(stdout) = stdout {
            for line in BufReader::new(stdout).lines().flatten() {
                if let Ok(value) = serde_json::from_str::<Value>(&line) { let _ = app.emit("loop-event", value); }
            }
        }
        if let Ok(mut child) = handle.lock() { let _ = child.wait(); }
        if let Ok(mut map) = processes.lock() { map.remove(&request_id); }
    });
    Ok(())
}

#[tauri::command]
fn cancel_planner_chat(state: State<'_, PlannerProcesses>, request_id: String) -> Result<(), String> {
    let handle = state.0.lock().map_err(|_| "Planner process state is unavailable".to_string())?.get(&request_id).cloned();
    if let Some(handle) = handle {
        handle.lock().map_err(|_| "Planner process is unavailable".to_string())?.kill().map_err(|error| error.to_string())?;
    }
    Ok(())
}

#[tauri::command]
fn open_codex_login() -> Result<(), String> {
    #[cfg(target_os = "macos")]
    {
        Command::new("osascript")
            .args(["-e", "tell application \"Terminal\" to do script \"codex login\""])
            .spawn()
            .map_err(|error| format!("Could not open Codex sign-in: {error}"))?;
        return Ok(());
    }
    #[cfg(not(target_os = "macos"))]
    Err("Codex sign-in from Loop is currently supported on macOS only".to_string())
}

#[cfg_attr(mobile, tauri::mobile_entry_point)]
pub fn run() {
    tauri::Builder::default()
        .plugin(tauri_plugin_dialog::init())
        .plugin(tauri_plugin_opener::init())
        .manage(PlannerProcesses::default())
        .invoke_handler(tauri::generate_handler![start_loop, control_continuous_run, recover_continuous_run, discover_signal_sources, list_continuous_runs, preflight, codex_status, start_planner_chat, cancel_planner_chat, open_codex_login])
        .run(tauri::generate_context!())
        .expect("error while running Loop");
}

fn main() {
    run();
}
