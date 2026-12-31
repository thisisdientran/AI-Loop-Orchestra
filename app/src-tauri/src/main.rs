use serde_json::Value;
use std::io::{BufRead, BufReader, Write};
use std::path::PathBuf;
use std::process::{Command, Stdio};
use tauri::{AppHandle, Emitter};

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
        .invoke_handler(tauri::generate_handler![start_loop, control_continuous_run, recover_continuous_run, discover_signal_sources, list_continuous_runs, preflight, open_codex_login])
        .run(tauri::generate_context!())
        .expect("error while running Loop");
}

fn main() {
    run();
}
