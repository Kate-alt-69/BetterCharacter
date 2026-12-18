use crate::ui_mode::UiMode;

pub enum CliCommand {
    Run(UiMode),
    ListUis,
    Help,
}

pub const HELP: &str = "BetterCharacter native companion\n\
\n\
Usage:\n\
  better-character [--ui <name>]\n\
  better-character --ui=<name>\n\
  better-character --list-uis\n\
\n\
UI modes:\n\
  stage       Character Stage (default)\n\
  painting    Painting workspace\n\
  garments    Garments and accessories workspace\n\
  states      Character States workspace\n\
  post-edit   Rig post-edit workspace\n\
\n\
Examples:\n\
  better-character --ui stage\n\
  better-character --ui=painting\n";

pub fn parse<I>(args: I) -> Result<CliCommand, String>
where
    I: IntoIterator<Item = String>,
{
    let mut args = args.into_iter();
    let mut selected_ui: Option<String> = None;

    while let Some(arg) = args.next() {
        if arg == "--help" || arg == "-h" {
            return Ok(CliCommand::Help);
        }

        if arg == "--list-uis" {
            return Ok(CliCommand::ListUis);
        }

        if arg == "--ui" {
            let value = args
                .next()
                .ok_or_else(|| "--ui requires a UI name".to_string())?;
            selected_ui = Some(value);
            continue;
        }

        if let Some(value) = arg.strip_prefix("--ui=") {
            if value.is_empty() {
                return Err("--ui requires a UI name".to_string());
            }
            selected_ui = Some(value.to_string());
            continue;
        }

        return Err(format!("unknown argument: {arg}"));
    }

    let mode = match selected_ui {
        Some(value) => UiMode::parse(&value)
            .ok_or_else(|| format!("unknown UI '{value}'. Use --list-uis to see available UIs."))?,
        None => UiMode::Stage,
    };

    Ok(CliCommand::Run(mode))
}

#[cfg(test)]
mod tests {
    use super::*;

    fn args(values: &[&str]) -> Vec<String> {
        values.iter().map(|value| (*value).to_string()).collect()
    }

    #[test]
    fn defaults_to_stage_ui() {
        match parse(args(&[])).unwrap() {
            CliCommand::Run(UiMode::Stage) => {}
            _ => panic!("expected Stage UI"),
        }
    }

    #[test]
    fn accepts_separate_ui_argument() {
        match parse(args(&["--ui", "painting"])).unwrap() {
            CliCommand::Run(UiMode::Painting) => {}
            _ => panic!("expected Painting UI"),
        }
    }

    #[test]
    fn accepts_equals_ui_argument() {
        match parse(args(&["--ui=garments"])).unwrap() {
            CliCommand::Run(UiMode::Garments) => {}
            _ => panic!("expected Garments UI"),
        }
    }

    #[test]
    fn rejects_unknown_arguments() {
        assert!(parse(args(&["--mystery"])).is_err());
    }

    #[test]
    fn rejects_missing_ui_value() {
        assert!(parse(args(&["--ui"])).is_err());
    }
}
