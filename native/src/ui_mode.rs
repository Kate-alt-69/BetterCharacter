#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub enum UiMode {
    Stage,
    Painting,
    Garments,
    States,
    PostEdit,
}

impl UiMode {
    pub const ALL: [Self; 5] = [
        Self::Stage,
        Self::Painting,
        Self::Garments,
        Self::States,
        Self::PostEdit,
    ];

    pub fn parse(value: &str) -> Option<Self> {
        match value.trim().to_ascii_lowercase().as_str() {
            "stage" | "character-stage" => Some(Self::Stage),
            "paint" | "painting" => Some(Self::Painting),
            "garment" | "garments" | "accessories" => Some(Self::Garments),
            "state" | "states" => Some(Self::States),
            "post-edit" | "post_edit" => Some(Self::PostEdit),
            _ => None,
        }
    }

    pub const fn as_str(self) -> &'static str {
        match self {
            Self::Stage => "stage",
            Self::Painting => "painting",
            Self::Garments => "garments",
            Self::States => "states",
            Self::PostEdit => "post-edit",
        }
    }

    pub const fn label(self) -> &'static str {
        match self {
            Self::Stage => "Character Stage",
            Self::Painting => "Painting",
            Self::Garments => "Garments",
            Self::States => "Character States",
            Self::PostEdit => "Post-Edit",
        }
    }
}
