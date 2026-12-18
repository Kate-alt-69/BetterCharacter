mod app;
mod cli;
mod ui_mode;

use cli::CliCommand;

fn main() {
    match cli::parse(std::env::args().skip(1)) {
        Ok(CliCommand::Run(mode)) => app::run(mode),
        Ok(CliCommand::ListUis) => {
            for mode in ui_mode::UiMode::ALL {
                println!("{}", mode.as_str());
            }
        }
        Ok(CliCommand::Help) => print!("{}", cli::HELP),
        Err(error) => {
            eprintln!("better-character: {error}");
            eprintln!("Run 'better-character --help' for usage.");
            std::process::exit(2);
        }
    }
}
