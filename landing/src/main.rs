use std::net::SocketAddr;
use std::process::ExitCode;

use scriptguard_landing::{app, listen_addr, DEFAULT_ADDR, SERVICE_NAME, VERSION};

#[tokio::main]
async fn main() -> ExitCode {
    let raw_addr = listen_addr();
    let addr: SocketAddr = match raw_addr.parse() {
        Ok(addr) => addr,
        Err(error) => {
            eprintln!(
                "Invalid listen address {raw_addr:?}: {error}. Set SCRIPTGUARD_LANDING_ADDR or PORT (default {DEFAULT_ADDR})."
            );
            return ExitCode::FAILURE;
        }
    };

    let listener = match tokio::net::TcpListener::bind(addr).await {
        Ok(listener) => listener,
        Err(error) => {
            eprintln!("Could not bind {addr}: {error}");
            return ExitCode::FAILURE;
        }
    };

    let local = listener.local_addr().unwrap_or(addr);
    println!("{SERVICE_NAME} {VERSION} - SCRIPTGUARD landing page");
    println!("Listening on http://{local}");
    println!("Timings dataset: http://{local}/api/timings | health: http://{local}/healthz");

    match axum::serve(listener, app())
        .with_graceful_shutdown(shutdown_signal())
        .await
    {
        Ok(()) => ExitCode::SUCCESS,
        Err(error) => {
            eprintln!("Server error: {error}");
            ExitCode::FAILURE
        }
    }
}

async fn shutdown_signal() {
    let _ = tokio::signal::ctrl_c().await;
    println!("\nShutting down {SERVICE_NAME}.");
}
