//! UI mode registry for the BetterCharacter native executable.
//!
//! Each workspace is its own dedicated interface rather than a combined multi-app shell.
//! `Stage` / `PostEdit` launch the dedicated AutoRig Studio UI.

#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub enum UiMode {
	Stage,
	Painting,
	Garments,
	States,
	PostEdit,
}

impl UiMode {
	/// All registered CLI UI entry points (verified by `native/tests/test_cli_contract.py`).
	pub const ALL: [Self; 5] = [
		Self::Stage,
		Self::Painting,
		Self::Garments,
		Self::States,
		Self::PostEdit,
	];

	/// Parse a `--ui` flag value into a known `UiMode`.
	pub fn parse(value: &str) -> Option<Self> {
		match value.trim().to_ascii_lowercase().as_str() {
			"stage" | "character-stage" | "autorig" | "auto-rig" => Some(Self::Stage),
			"paint" | "painting" => Some(Self::Painting),
			"garment" | "garments" | "accessories" => Some(Self::Garments),
			"state" | "states" => Some(Self::States),
			"post-edit" | "post_edit" => Some(Self::PostEdit),
			_ => None,
		}
	}

	/// Canonical CLI identifier for this UI mode.
	pub const fn as_str(self) -> &'static str {
		match self {
			Self::Stage => "stage",
			Self::Painting => "painting",
			Self::Garments => "garments",
			Self::States => "states",
			Self::PostEdit => "post-edit",
		}
	}

	/// Human-readable title shown in the window header.
	pub const fn label(self) -> &'static str {
		match self {
			Self::Stage => "AutoRig",
			Self::Painting => "Painting",
			Self::Garments => "Garments",
			Self::States => "Character States",
			Self::PostEdit => "AutoRig · Post-Edit",
		}
	}
}
