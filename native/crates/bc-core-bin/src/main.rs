//! `core.exe` — Standalone headless brains and resident IPC daemon for BetterCharacter.
//!
//! Usage:
//!   core --serve [--port <u16>]   Run the persistent local IPC daemon (default port: 0 / ephemeral)
//!   core --status                 Query the running daemon and print JSON status
//!   core --stop                   Gracefully stop the running daemon
//!   core --exec-stdin             Read one JSON `CoreRequest` from stdin, execute, and print `CoreResponse`

use bc_core::server::{CoreSession, serve};
use bc_ipc::{CoreClient, CoreRequest};
use std::io::{self, Read};
use std::sync::atomic::AtomicBool;

const HELP: &str = "BetterCharacter headless core engine (core.exe)\n\
\n\
Usage:\n\
  core --serve [--port <port>]   Start the persistent local IPC daemon\n\
  core --status                  Check whether a core daemon is running\n\
  core --stop                    Stop the running core daemon\n\
  core --exec-stdin              Execute a single JSON CoreRequest from stdin\n\
  core --help                    Show this help message\n";

fn main() {
	let mut args = std::env::args().skip(1);
	let Some(cmd) = args.next() else {
		// Default behavior when launched directly: run the resident daemon.
		if let Err(err) = serve(0) {
			eprintln!("core: failed to start daemon: {err}");
			std::process::exit(1);
		}
		return;
	};

	match cmd.as_str() {
		"--help" | "-h" => print!("{HELP}"),
		"--serve" => {
			let mut port: u16 = 0;
			while let Some(arg) = args.next() {
				if arg == "--port" {
					if let Some(val) = args.next() {
						port = val.parse::<u16>().unwrap_or(0);
					}
				} else if let Some(val) = arg.strip_prefix("--port=") {
					port = val.parse::<u16>().unwrap_or(0);
				}
			}
			if let Err(err) = serve(port) {
				eprintln!("core: server exited with error: {err}");
				std::process::exit(1);
			}
		}
		"--status" => match CoreClient::discover() {
			Ok(client) => match client.call(&CoreRequest::Ping) {
				Ok(resp) => println!(
					"{}",
					serde_json::to_string_pretty(&resp).unwrap_or_default()
				),
				Err(err) => {
					eprintln!("core: ping failed: {err}");
					std::process::exit(1);
				}
			},
			Err(err) => {
				eprintln!("core: not running ({err})");
				std::process::exit(1);
			}
		},
		"--stop" => match CoreClient::discover() {
			Ok(client) => {
				let _ = client.call(&CoreRequest::Shutdown);
			}
			Err(_) => {}
		},
		"--exec-stdin" => {
			let mut input = String::new();
			if let Err(err) = io::stdin().read_to_string(&mut input) {
				eprintln!("core: failed to read stdin: {err}");
				std::process::exit(1);
			}
			let req: CoreRequest = match serde_json::from_str(&input) {
				Ok(r) => r,
				Err(err) => {
					eprintln!("core: invalid JSON request: {err}");
					std::process::exit(2);
				}
			};
			let mut session = CoreSession::new();
			let shutdown = AtomicBool::new(false);
			let resp = session.handle(req, &shutdown);
			println!("{}", serde_json::to_string(&resp).unwrap_or_default());
		}
		other => {
			eprintln!("core: unknown argument '{other}'");
			eprintln!("Run 'core --help' for usage.");
			std::process::exit(2);
		}
	}
}
