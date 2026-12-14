from pathlib import Path

from fastapi import Depends, FastAPI, File, HTTPException, Request, UploadFile, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import Response
from fastapi.staticfiles import StaticFiles
from slowapi import _rate_limit_exceeded_handler
from slowapi.errors import RateLimitExceeded
from sqlalchemy.orm import Session

from .config import get_settings
from .crud import (
    get_cv,
    get_profile_image,
    read_portfolio_content,
    update_portfolio_content,
    upsert_cv,
    upsert_profile_image,
)
from .database import get_db, init_db
from .file_validation import is_pdf, sniff_image_mimetype
from .rate_limit import limiter
from .schemas import (
    LoginRequest,
    PortfolioContent,
    TokenResponse,
    UploadResponse,
)
from .security import create_access_token, require_admin, verify_admin_credentials

settings = get_settings()

# En prod on masque /docs, /redoc et /openapi.json : ca evite d'exposer le
# schema exact de tous les endpoints admin (upload/delete/edit) a qui ne lit
# pas le repo public. Toujours actifs en debug (dev local).
app = FastAPI(
    title=settings.app_name,
    version=settings.app_version,
    debug=settings.debug,
    docs_url="/docs" if settings.debug else None,
    redoc_url="/redoc" if settings.debug else None,
    openapi_url="/openapi.json" if settings.debug else None,
)

app.state.limiter = limiter
app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)


@app.middleware("http")
async def security_headers(request: Request, call_next):
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    response.headers["Content-Security-Policy"] = "default-src 'none'; frame-ancestors 'none'"
    return response


# CORS : on n'accepte JAMAIS allow_origins=["*"] avec allow_credentials=True
# (combinaison interdite par la spec CORS / refusee par les navigateurs).
# Si aucune origine n'est configuree, on refuse tout cross-origin par defaut.
if not settings.cors_origins:
    raise RuntimeError("CORS_ORIGINS doit etre defini explicitement (liste d'origines autorisees).")

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "DELETE", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type"],
)


@app.on_event("startup")
def startup() -> None:
    init_db()


# ============================================================
#  HEALTHCHECK & AUTH
# ============================================================


@app.get("/api/health")
def healthcheck() -> dict[str, str]:
    return {"status": "ok"}


@app.post("/api/auth/login", response_model=TokenResponse)
@limiter.limit("5/15minutes")
def login(request: Request, payload: LoginRequest) -> TokenResponse:
    if not verify_admin_credentials(payload.email, payload.password):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Email ou mot de passe invalide.",
        )
    token = create_access_token()
    return TokenResponse(access_token=token)


# ============================================================
#  CONTENT (public + admin)
# ============================================================


@app.get("/api/public/content", response_model=PortfolioContent)
def get_public_content(db: Session = Depends(get_db)) -> PortfolioContent:
    return read_portfolio_content(db)


@app.get(
    "/api/admin/content",
    response_model=PortfolioContent,
    dependencies=[Depends(require_admin)],
)
def get_admin_content(db: Session = Depends(get_db)) -> PortfolioContent:
    return read_portfolio_content(db)


@app.put(
    "/api/admin/content",
    response_model=PortfolioContent,
    dependencies=[Depends(require_admin)],
)
def put_admin_content(content: PortfolioContent, db: Session = Depends(get_db)) -> PortfolioContent:
    return update_portfolio_content(db, content)


# ============================================================
#  CV (upload admin + download public)
# ============================================================


@app.post(
    "/api/admin/cv",
    response_model=UploadResponse,
    dependencies=[Depends(require_admin)],
)
async def upload_cv(file: UploadFile = File(...), db: Session = Depends(get_db)) -> UploadResponse:
    if not file.filename or not file.filename.lower().endswith(".pdf"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Seuls les fichiers PDF sont acceptes.",
        )

    data = await file.read()
    if len(data) > settings.max_cv_size:
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail=f"CV trop volumineux (max {settings.max_cv_size // (1024 * 1024)} MB).",
        )

    # L'extension ".pdf" et le Content-Type sont fournis par le client et
    # falsifiables : on verifie la signature binaire reelle avant stockage.
    if not is_pdf(data):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Le fichier ne semble pas etre un PDF valide.",
        )

    upsert_cv(
        db,
        data=data,
        filename=file.filename,
        content_type="application/pdf",
    )

    base_url = settings.app_base_url.rstrip("/")
    cv_url = f"{base_url}/api/public/cv" if base_url else "/api/public/cv"

    content = read_portfolio_content(db)
    content.profile.cv_url = cv_url
    update_portfolio_content(db, content)

    return UploadResponse(url=cv_url, filename=file.filename, content_type="application/pdf")


@app.delete(
    "/api/admin/cv",
    status_code=status.HTTP_204_NO_CONTENT,
    dependencies=[Depends(require_admin)],
)
def delete_cv(db: Session = Depends(get_db)) -> Response:
    cv = get_cv(db)
    if cv is not None:
        db.delete(cv)
        db.commit()
    content = read_portfolio_content(db)
    content.profile.cv_url = ""
    update_portfolio_content(db, content)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@app.get("/api/public/cv")
def download_cv(db: Session = Depends(get_db)) -> Response:
    cv = get_cv(db)
    if cv is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="CV non disponible.")
    return Response(
        content=cv.data,
        media_type=cv.content_type or "application/pdf",
        headers={
            "Content-Disposition": f'attachment; filename="{cv.filename}"',
            "Cache-Control": "no-cache",
        },
    )


# ============================================================
#  PHOTO de profil (upload admin + GET public)
# ============================================================


@app.post(
    "/api/admin/photo",
    response_model=UploadResponse,
    dependencies=[Depends(require_admin)],
)
async def upload_photo(
    file: UploadFile = File(...), db: Session = Depends(get_db)
) -> UploadResponse:
    data = await file.read()
    if len(data) > settings.max_photo_size:
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail=f"Photo trop volumineuse (max {settings.max_photo_size // (1024 * 1024)} MB).",
        )

    # Le header Content-Type vient du client et est falsifiable : on verifie
    # la signature binaire reelle et on stocke CE type-la, jamais celui annonce.
    real_content_type = sniff_image_mimetype(data)
    if real_content_type is None or real_content_type not in settings.allowed_photo_mimetypes:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=(
                "Format non supporte. Formats autorises : "
                + ", ".join(settings.allowed_photo_mimetypes)
            ),
        )

    upsert_profile_image(
        db,
        data=data,
        filename=file.filename or "profile",
        content_type=real_content_type,
    )

    base_url = settings.app_base_url.rstrip("/")
    photo_url = f"{base_url}/api/public/photo" if base_url else "/api/public/photo"

    content = read_portfolio_content(db)
    content.profile.profile_image = photo_url
    update_portfolio_content(db, content)

    return UploadResponse(
        url=photo_url,
        filename=file.filename or "profile",
        content_type=real_content_type,
    )


@app.delete(
    "/api/admin/photo",
    status_code=status.HTTP_204_NO_CONTENT,
    dependencies=[Depends(require_admin)],
)
def delete_photo(db: Session = Depends(get_db)) -> Response:
    img = get_profile_image(db)
    if img is not None:
        db.delete(img)
        db.commit()
    content = read_portfolio_content(db)
    content.profile.profile_image = ""
    update_portfolio_content(db, content)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@app.get("/api/public/photo")
def get_photo(db: Session = Depends(get_db)) -> Response:
    img = get_profile_image(db)
    if img is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Photo non disponible.")
    return Response(
        content=img.data,
        media_type=img.content_type or "image/jpeg",
        headers={"Cache-Control": "public, max-age=3600"},
    )


# ============================================================
#  STATIC FILES : /grc/ — livrables Gouvernance Risques & Conformite
# ============================================================
#  Servis directement par FastAPI via StaticFiles. Le frontend
#  (nginx ou Vercel) proxie /grc/* vers ce backend.
#
#  Chemin : backend/grc/ contient les .md et .csv publies.
# ============================================================
GRC_DIR = Path(__file__).resolve().parent.parent / "grc"
if GRC_DIR.is_dir():
    app.mount(
        "/grc",
        StaticFiles(directory=str(GRC_DIR), html=False, check_dir=True),
        name="grc",
    )


# JSON endpoint pour lister les livrables GRC (utile au frontend)
@app.get("/api/grc/files")
def list_grc_files() -> dict[str, list[dict[str, str]]]:
    if not GRC_DIR.is_dir():
        return {"files": []}
    files = [
        {
            "name": path.name,
            "url": f"/grc/{path.name}",
            "size_bytes": str(path.stat().st_size),
        }
        for path in sorted(GRC_DIR.glob("*"))
        if path.is_file()
    ]
    return {"files": files}
