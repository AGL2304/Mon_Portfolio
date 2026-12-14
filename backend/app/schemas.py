from pydantic import BaseModel, ConfigDict, Field, field_validator


def _reject_unsafe_url_scheme(value: str) -> str:
    """Rejette les schemas d'URL dangereux (javascript:, data:, vbscript:...).

    Ces champs sont rendus en <a href=...> cote frontend : React n'assainit
    PAS les schemas dans un attribut href, donc un javascript: stocke serait
    execute au clic par n'importe quel visiteur du site public. On n'accepte
    que les URLs relatives/vides ou explicitement http(s).
    """
    stripped = value.strip()
    if not stripped:
        return stripped
    if stripped.startswith(("http://", "https://", "/")):
        return stripped
    raise ValueError("L'URL doit etre vide, relative, ou commencer par http(s)://.")


class Profile(BaseModel):
    """Profil personnel — affiche dans le hero et la section contact."""

    model_config = ConfigDict(extra="ignore")

    full_name: str = Field(min_length=1)
    headline: str = Field(min_length=1)
    tagline: str = Field(default="")  # sous-titre nav / hero
    short_bio: str = Field(min_length=1)
    about: str = Field(min_length=1)
    availability: str = Field(default="")  # ex: "Alternance Septembre 2026"
    location: str = Field(default="")
    address: str = Field(default="")
    phone: str = Field(default="")
    email: str = Field(min_length=3)
    github_url: str = Field(default="")
    linkedin_url: str = Field(default="")
    tryhackme_url: str = Field(default="")
    cv_url: str = Field(default="")  # mis a jour automatiquement apres upload
    profile_image: str = Field(default="")  # idem apres upload photo
    english_level: str = Field(default="")

    @field_validator("github_url", "linkedin_url", "tryhackme_url", "cv_url", "profile_image")
    @classmethod
    def validate_url_scheme(cls, value: str) -> str:
        return _reject_unsafe_url_scheme(value)


class Experience(BaseModel):
    model_config = ConfigDict(extra="ignore")

    id: str = Field(min_length=1)
    title: str = Field(min_length=1)
    company: str = Field(min_length=1)
    location: str = Field(default="")
    period: str = Field(min_length=1)
    current: bool = Field(default=False)
    highlights: list[str] = Field(default_factory=list)


class Project(BaseModel):
    model_config = ConfigDict(extra="ignore")

    id: str = Field(min_length=1)
    title: str = Field(min_length=1)
    date: str = Field(default="")
    categories: list[str] = Field(default_factory=list)
    description: str = Field(min_length=1)
    technologies: list[str] = Field(default_factory=list)
    repository_url: str | None = None
    private_note: str | None = None  # si le repo n'est pas public

    @field_validator("repository_url")
    @classmethod
    def validate_repository_url(cls, value: str | None) -> str | None:
        if value is None:
            return value
        return _reject_unsafe_url_scheme(value)


class SkillCategory(BaseModel):
    model_config = ConfigDict(extra="ignore")

    id: str = Field(min_length=1)
    title: str = Field(min_length=1)
    items: list[str] = Field(default_factory=list)


class Certification(BaseModel):
    model_config = ConfigDict(extra="ignore")

    id: str = Field(min_length=1)
    title: str = Field(min_length=1)
    subtitle: str = Field(default="")
    description: str = Field(default="")
    in_progress: bool = Field(default=False)


class Interest(BaseModel):
    model_config = ConfigDict(extra="ignore")

    id: str = Field(min_length=1)
    title: str = Field(min_length=1)
    description: str = Field(default="")
    emoji: str = Field(default="")


class PortfolioContent(BaseModel):
    profile: Profile
    hero_tags: list[str] = Field(default_factory=list)
    experiences: list[Experience] = Field(default_factory=list)
    projects: list[Project] = Field(default_factory=list)
    skill_categories: list[SkillCategory] = Field(default_factory=list)
    certifications: list[Certification] = Field(default_factory=list)
    interests: list[Interest] = Field(default_factory=list)


class LoginRequest(BaseModel):
    """Login admin : email ET mot de passe obligatoires."""

    email: str = Field(min_length=3)
    password: str = Field(min_length=1)


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"


class UploadResponse(BaseModel):
    url: str
    filename: str
    content_type: str
