use serde::Deserialize;
use serde_json::Value;
use std::io::{BufRead, BufReader, Write};
use std::path::PathBuf;
use std::process::{Command, Stdio};
use tauri::{AppHandle, Emitter};

#[derive(Clone, Deserialize)]
struct LoopRequest {
    repo: String,
    goal: String,
    max_iterations: u32,
    max_runtime_seconds: u32,
    deliver: bool,
}

fn python_path() -> String {
    for candidate in ["/opt/homebrew/bin/python3", "/usr/local/bin/python3", "/usr/bin/python3"] {
        if PathBuf::from(candidate).exists() {
            return candidate.to_string();
        }
    }
    "python3".to_string()
}

#[tauri::command]
fn start_loop(app: AppHandle, request: LoopRequest) -> Result<(), String> {
    let repo = PathBuf::from(&request.repo);
    if !repo.is_dir() {
        return Err("Selected repository does not exist".to_string());
    }

    std::thread::spawn(move || {
        let engine_root = PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("../..");
        // Finder-launched apps do not inherit the Homebrew PATH that Terminal has.
        // Codex uses Node internally, so expose the standard Mac tool locations.
        let inherited_path = std::env::var("PATH").unwrap_or_default();
        let app_path = format!("/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:{inherited_path}");
        let payload = serde_json::to_string(&serde_json::json!({
            "repo": request.repo,
            "goal": request.goal,
            "max_iterations": request.max_iterations,
            "max_runtime_seconds": request.max_runtime_seconds,
            "deliver": request.deliver,
        })).unwrap_or_default();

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

#[cfg_attr(mobile, tauri::mobile_entry_point)]
pub fn run() {
    tauri::Builder::default()
        .plugin(tauri_plugin_dialog::init())
        .plugin(tauri_plugin_opener::init())
        .invoke_handler(tauri::generate_handler![start_loop])
        .run(tauri::generate_context!())
        .expect("error while running Loop");
}

fn main() {
    run();
}
