use std::fs::{self, OpenOptions};
use std::io::{BufRead, BufReader, Read, Write};
use std::net::{SocketAddr, TcpListener, TcpStream, ToSocketAddrs};
use std::path::PathBuf;
use std::process::{Child, Command, Stdio};
use std::str::FromStr;
use std::sync::Mutex;
use std::thread;
use std::time::{Duration, Instant};

use tauri::path::BaseDirectory;
use tauri::{AppHandle, Emitter, Manager};

pub struct BackendProcess(pub Mutex<Option<Child>>);

// -- PER-REPO: Customize these constants --
const BACKEND_NAME: &str = "resonite-mcp-backend.exe";
const BACKEND_PORT: u16 = 11363;
const BACKEND_TAG: &str = "resonite-mcp-backend-x86_64-pc-windows-msvc.exe";
const ENV_PORT: &str = "MCP_PORT";
const ENV_HOST: &str = "MCP_HOST";
const ENV_TAURI: &str = "RESONITE_TAURI";
// The real health/status route this backend serves - NOT a placeholder to
// leave as "/". port_holder_is_responsive hits this path specifically and
// requires an actual 200; a generic "/" or "any HTTP response" check would
// also pass for a process that's bound but stuck mid-init or 500ing on
// everything. Fill in this repo's real health endpoint before shipping.
const HEALTH_PATH: &str = "/health";
/// Longest wait for one PowerShell helper.
const HELPER_LIMIT: Duration = Duration::from_secs(30);

/// A helper program without a console window: this app has no console, so every powershell or
/// taskkill started from it would open one for a moment.
fn hidden(program: &str) -> Command {
    let mut command = Command::new(program);
    #[cfg(windows)]
    {
        use std::os::windows::process::CommandExt;
        command.creation_flags(0x0800_0000); // CREATE_NO_WINDOW
    }
    command
}

/// Runs a helper program, but never waits longer than `limit`: PowerShell can hang, and the app
/// would stay on its start screen forever (seen in Windows Sandbox, 2027-01-01).
/// Returns false if the helper had to be stopped or could not start.
fn run_limited(mut command: Command, limit: Duration) -> bool {
    let Ok(mut child) = command.stdin(Stdio::null()).stdout(Stdio::null()).stderr(Stdio::null()).spawn() else {
        return false;
    };
    let started = Instant::now();
    while started.elapsed() < limit {
        if !matches!(child.try_wait(), Ok(None)) {
            return true;
        }
        thread::sleep(Duration::from_millis(50));
    }
    let _ = child.kill();
    let _ = child.wait();
    false
}

/// True if our server could open the port right now. Asks Windows directly, no helper program.
fn port_is_free(port: u16) -> bool {
    TcpListener::bind(("127.0.0.1", port)).is_ok()
}

fn dev_backend_path() -> Option<PathBuf> {
    if !cfg!(debug_assertions) {
        return None;
    }
    let path = PathBuf::from(env!("CARGO_MANIFEST_DIR"))
        .join("binaries")
        .join(BACKEND_TAG);
    path.exists().then_some(path)
}

fn log_line(app: &AppHandle, message: &str) {
    eprintln!("[backend] {message}");
    if let Ok(dir) = app.path().app_log_dir() {
        let _ = fs::create_dir_all(&dir);
        let log_path = dir.join("backend-spawn.log");
        if let Ok(mut file) = OpenOptions::new().create(true).append(true).open(log_path) {
            let _ = writeln!(file, "{message}");
        }
    }
}

fn resolve_bundled_backend(app: &AppHandle) -> Result<PathBuf, String> {
    let mut tried = Vec::new();

    if let Ok(path) = app.path().resolve(BACKEND_NAME, BaseDirectory::Resource) {
        tried.push(path.display().to_string());
        if path.exists() {
            return Ok(path);
        }
    }

    let resources_path = format!("resources/{BACKEND_NAME}");
    if let Ok(path) = app.path().resolve(&resources_path, BaseDirectory::Resource) {
        tried.push(path.display().to_string());
        if path.exists() {
            return Ok(path);
        }
    }

    if let Ok(dir) = app.path().executable_dir() {
        let path = dir.join("resources").join(BACKEND_NAME);
        tried.push(path.display().to_string());
        if path.exists() {
            return Ok(path);
        }
    }

    Err(format!("bundled backend missing from resources (tried: {})", tried.join("; ")))
}

fn install_dir_from_backend(path: &PathBuf) -> PathBuf {
    if let Some(parent) = path.parent() {
        if parent
            .file_name()
            .is_some_and(|name| name.eq_ignore_ascii_case("resources"))
        {
            if let Some(install_dir) = parent.parent() {
                return install_dir.to_path_buf();
            }
        }
        return parent.to_path_buf();
    }
    PathBuf::from(".")
}

pub fn materialize_backend(app: &AppHandle) -> Result<PathBuf, String> {
    if let Some(dev_path) = dev_backend_path() {
        log_line(app, &format!("using dev backend: {}", dev_path.display()));
        return Ok(dev_path);
    }

    let bundled = resolve_bundled_backend(app)?;
    log_line(app, &format!("using bundled backend: {}", bundled.display()));
    Ok(bundled)
}

/// True if the backend at 127.0.0.1:port answers HEALTH_PATH with HTTP 200
/// - i.e. is actually healthy, not just "a process is bound to this port"
/// or "something answered a request, any request."
///
/// A bare TCP connect isn't enough to justify skipping free_port: a hung or
/// crashing process can still hold the port open while answering nothing.
/// Hitting an arbitrary path and accepting any HTTP response isn't enough
/// either: a process wedged mid-startup, or one that 500s on everything,
/// would pass that check too. This hits HEALTH_PATH specifically and
/// requires the actual 200 status this app's health route returns on
/// success - fill in HEALTH_PATH above with the real one, not "/".
///
/// This is the check that was missing when free_port's image-name kill (see
/// its doc comment) was added: image-scoping stops it from killing
/// unrelated processes like Docker's wslrelay, but it still unconditionally
/// killed whatever `resonite-mcp-backend`/`resonite-mcp-native` process it found - which
/// is wrong whenever that process is a legitimate, shared, always-on
/// backend (an NSSM-managed service other MCP clients depend on staying up,
/// or simply this same app already running). free_port should still run,
/// unchanged, for a genuinely dead/hung holder - this only adds the "don't
/// kill something healthy just because it's there" check spawn_backend was
/// missing entirely.
fn port_holder_is_responsive(port: u16) -> bool {
    let addr = match ("127.0.0.1", port).to_socket_addrs() {
        Ok(mut addrs) => match addrs.next() {
            Some(addr) => addr,
            None => return false,
        },
        Err(_) => return false,
    };
    let mut stream = match TcpStream::connect_timeout(&addr, Duration::from_millis(500)) {
        Ok(s) => s,
        Err(_) => return false, // nothing listening at all
    };
    let _ = stream.set_read_timeout(Some(Duration::from_millis(1500)));
    let _ = stream.set_write_timeout(Some(Duration::from_millis(500)));
    let request = format!("GET {HEALTH_PATH} HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\nConnection: close\r\n\r\n");
    if stream.write_all(request.as_bytes()).is_err() {
        return false; // connected but can't even send - treat as a zombie
    }
    let mut buf = [0u8; 64];
    let n = match stream.read(&mut buf) {
        Ok(n) if n > 0 => n,
        _ => return false,
    };
    // Status line looks like "HTTP/1.1 200 OK\r\n..." - the second
    // whitespace-separated token is the status code.
    String::from_utf8_lossy(&buf[..n]).split_whitespace().nth(1) == Some("200")
}

/// Image-scoped kill + poll: kills only `resonite-mcp-backend`/`resonite-mcp-native`
/// processes, then polls up to 240s with a re-kill at 5s and a UAC-elevated
/// escalation at 15s if the port is still occupied.
///
/// Deliberately does NOT fall back to a blind port-PID kill
/// (`Get-NetTCPConnection -LocalPort {port} | taskkill /F /PID
/// $_.OwningProcess`) the way earlier versions of this template did - see
/// TAURI_PRODUCTION_PITFALLS.md, the wslrelay incident: that exact pattern
/// once killed Docker Desktop because its `wslrelay`/`com.docker.backend`
/// happened to be squatting the target port. If image-scoped killing
/// doesn't free the port, the right move is to fail loudly (spawn_backend
/// does, below) and let a human look, not escalate to killing an arbitrary
/// PID we can't identify.
///
/// `free_port` runs from *inside* the currently-running `resonite-mcp-native`
/// process (spawn_backend is called from setup(), i.e. on the process's own
/// startup) - so a plain `Stop-Process -Name 'resonite-mcp-native'` matches and
/// kills the caller itself (process-name matching has no "not me" concept).
/// Every native-image kill below excludes the caller's own PID for this
/// reason; the backend-image kill needs no such exclusion since
/// resonite-mcp-backend.exe is always a distinct child process.
fn free_port(port: u16) -> bool {
    if port_is_free(port) {
        return true;
    }
    #[cfg(windows)]
    {
        let self_pid = std::process::id();
        let img_kill = format!(
            "Stop-Process -Name 'resonite-mcp-backend' -Force -ErrorAction SilentlyContinue; \
             Get-Process -Name 'resonite-mcp-native' -ErrorAction SilentlyContinue \
             | Where-Object {{ $_.Id -ne {self_pid} }} | Stop-Process -Force -ErrorAction SilentlyContinue; \
             taskkill /F /IM resonite-mcp-backend.exe /T 2>$null; \
             Get-Process -Name 'resonite-mcp-native' -ErrorAction SilentlyContinue \
             | Where-Object {{ $_.Id -ne {self_pid} }} \
             | ForEach-Object {{ taskkill /F /PID $_.Id /T 2>$null }}"
        );
        let kill = || {
            let mut command = hidden("powershell.exe");
            command.args(["-NoProfile", "-Command", &img_kill]);
            run_limited(command, HELPER_LIMIT);
        };
        kill();

        for i in 0..240 {
            if port_is_free(port) {
                return true;
            }

            if i == 5 {
                kill();
            }
            if i == 15 {
                // Elevated retry is still image-scoped only - no blind
                // port-PID fallback here either, same reasoning as img_kill
                // above (TAURI_PRODUCTION_PITFALLS.md wslrelay incident).
                let elevated = format!(
                    "Start-Process powershell -Verb RunAs -WindowStyle Hidden -ArgumentList \
                     '-NoProfile -Command \"Stop-Process -Name resonite-mcp-backend -Force -ErrorAction SilentlyContinue; \
                     taskkill /F /IM resonite-mcp-backend.exe /T 2>$null\"'"
                );
                let mut command = hidden("powershell.exe");
                command.args(["-NoProfile", "-Command", &elevated]);
                run_limited(command, HELPER_LIMIT);
            }
            thread::sleep(Duration::from_secs(1));
        }
        false
    }
    #[cfg(not(windows))]
    {
        true
    }
}

/// Stops the backend with its whole process tree: the PyInstaller onefile exe is only a
/// launcher, and killing it alone leaves the real server running (BUG-136).
pub fn stop_managed_child(state: &BackendProcess) {
    if let Some(mut child) = state.0.lock().unwrap().take() {
        #[cfg(windows)]
        {
            // Before kill(): once the launcher is gone, /T cannot find the server through it.
            let _ = hidden("taskkill")
                .args(["/F", "/T", "/PID", &child.id().to_string()])
                .stdout(Stdio::null())
                .stderr(Stdio::null())
                .status();
        }
        let _ = child.kill();
        let _ = child.wait();
    }
}

/// Stops a backend that an earlier run of this app left behind: after a crash, or from a
/// version that stopped only the launcher (BUG-136). Without this the app would use that old
/// server, also after an update.
///
/// Only processes started from this app's own backend file whose parent has ended count as
/// left behind. A dev server, a service or a second open window is not touched.
fn stop_leftover_backend(backend_path: &std::path::Path) -> bool {
    #[cfg(windows)]
    {
        const SCRIPT: &str = "$all = Get-CimInstance Win32_Process; \
            $left = foreach ($p in $all) { \
                if ($p.ExecutablePath -ne $env:LEFTOVER_EXE) { continue }; \
                $parent = $all | Where-Object ProcessId -eq $p.ParentProcessId; \
                if (-not $parent -or $parent.CreationDate -gt $p.CreationDate) { $p.ProcessId } \
            }; \
            foreach ($id in $left) { taskkill.exe /F /T /PID $id }; \
            if ($left) { Start-Sleep -Milliseconds 500 }";
        let exe = backend_path.to_string_lossy();
        let mut command = hidden("powershell.exe");
        command
            .args(["-NoProfile", "-Command", SCRIPT])
            .env("LEFTOVER_EXE", exe.strip_prefix(r"\\?\").unwrap_or(&exe));
        run_limited(command, HELPER_LIMIT)
    }
    #[cfg(not(windows))]
    {
        let _ = backend_path;
        true
    }
}

pub fn spawn_backend(app: AppHandle, state: &BackendProcess) -> Result<String, String> {
    stop_managed_child(state);
    // First, or a server left behind by an earlier run would be used below.
    let backend_path = materialize_backend(&app);
    if let Ok(path) = &backend_path {
        let started = Instant::now();
        let finished = stop_leftover_backend(path);
        log_line(
            &app,
            &format!(
                "check for a leftover backend: {} after {:.1} s",
                if finished { "done" } else { "given up" },
                started.elapsed().as_secs_f32()
            ),
        );
    }

    // Attach to an already-healthy backend instead of killing it - see
    // port_holder_is_responsive's doc comment. A genuinely dead/hung
    // holder still gets killed below via free_port, unchanged. state.0 is
    // left None here, so RunEvent::Exit in main.rs correctly does NOT kill
    // a backend this instance never spawned.
    if port_holder_is_responsive(BACKEND_PORT) {
        log_line(
            &app,
            &format!("port {BACKEND_PORT} already serving and responsive - attaching instead of spawning a second backend"),
        );
        let _ = app.emit("backend-status", "ready");
        return Ok(format!("Attached to existing backend on port {BACKEND_PORT}"));
    }

    if !free_port(BACKEND_PORT) {
        let msg = format!("Could not free port {BACKEND_PORT} after 240s - TIME_WAIT not cleared");
        log_line(&app, &msg);
        return Err(msg);
    }

    let backend_path = backend_path?;
    // The user's data folder, so a relative path never writes into the install folder.
    let workdir = app
        .path()
        .app_local_data_dir()
        .ok()
        .filter(|dir| fs::create_dir_all(dir).is_ok())
        .unwrap_or_else(|| install_dir_from_backend(&backend_path));

    log_line(
        &app,
        &format!("spawning {} (cwd {}) on port {BACKEND_PORT}",
            backend_path.display(), workdir.display()),
    );

    let mut command = Command::new(&backend_path);
    command
        .current_dir(&workdir)
        .env(ENV_PORT, BACKEND_PORT.to_string())
        .env(ENV_HOST, "127.0.0.1")
        .env(ENV_TAURI, "1")
        .stdout(Stdio::piped())
        .stderr(Stdio::piped());

    #[cfg(windows)]
    {
        use std::os::windows::process::CommandExt;
        const CREATE_NO_WINDOW: u32 = 0x0800_0000;
        command.creation_flags(CREATE_NO_WINDOW);
    }

    let mut child = command
        .spawn()
        .map_err(|e| format!("Failed to spawn {}: {e}", backend_path.display()))?;

    let stdout = child.stdout.take();
    let stderr = child.stderr.take();
    state.0.lock().unwrap().replace(child);

    if let Some(out) = stdout {
        let app_handle = app.clone();
        thread::spawn(move || watch_backend_stream(out, app_handle));
    }
    if let Some(err) = stderr {
        let app_handle = app.clone();
        thread::spawn(move || watch_backend_stream(err, app_handle));
    }

    // Poll the backend TCP port to confirm it is actually listening. This is
    // the primary readiness signal (stdout text-matching in
    // watch_backend_stream is a secondary/faster signal but is fragile to
    // buffering and log-format changes; the TCP poll is authoritative).
    let addr = SocketAddr::from_str(&format!("127.0.0.1:{BACKEND_PORT}")).unwrap();
    let app_health = app.clone();
    thread::spawn(move || {
        for attempt in 0..30 {
            thread::sleep(Duration::from_secs(2));
            match TcpStream::connect_timeout(&addr, Duration::from_secs(2)) {
                Ok(_) => {
                    log_line(&app_health, &format!(
                        "Backend health check PASSED on port {BACKEND_PORT} (attempt {})", attempt + 1));
                    let _ = app_health.emit("backend-status", "ready");
                    return;
                }
                Err(e) => {
                    log_line(&app_health, &format!(
                        "Backend health check: {e} (attempt {})", attempt + 1));
                }
            }
        }
        log_line(&app_health, &format!(
            "Backend health check FAILED - not listening on port {BACKEND_PORT} after 30 attempts"));
        let _ = app_health.emit("backend-status", "error: backend not reachable");
    });

    Ok(format!("Backend starting on port {BACKEND_PORT}"))
}

fn watch_backend_stream<R: std::io::Read + Send + 'static>(stream: R, app: AppHandle) {
    let reader = BufReader::new(stream);
    let mut ready = false;
    for line in reader.lines().map_while(Result::ok) {
        log_line(&app, &line);
        if !ready
            && (line.contains("Uvicorn running") || line.contains("Application startup complete"))
        {
            ready = true;
            let _ = app.emit("backend-status", "ready");
        }
    }
}

#[cfg(all(test, windows))]
mod tests {
    use super::*;

    #[test]
    fn a_stuck_helper_is_stopped() {
        let mut command = hidden("ping.exe");
        command.args(["-n", "30", "127.0.0.1"]);
        let started = Instant::now();
        assert!(!run_limited(command, Duration::from_millis(500)));
        assert!(started.elapsed() < Duration::from_secs(5));
    }

    #[test]
    fn a_used_port_is_not_free() {
        let listener = TcpListener::bind(("127.0.0.1", 0)).unwrap();
        let port = listener.local_addr().unwrap().port();
        assert!(!port_is_free(port));
        drop(listener);
        assert!(port_is_free(port));
    }
}
