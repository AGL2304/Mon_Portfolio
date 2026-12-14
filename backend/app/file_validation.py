"""Verification du contenu reel des fichiers uploades (magic bytes).

Le nom de fichier et le header Content-Type envoyes par le client ne sont
pas fiables (modifiables librement avec curl/Postman). On verifie donc la
signature binaire reelle avant de faire confiance au type stocke/servi.
"""

PDF_SIGNATURE = b"%PDF-"


def is_pdf(data: bytes) -> bool:
    return data[:5] == PDF_SIGNATURE


def sniff_image_mimetype(data: bytes) -> str | None:
    """Retourne le vrai MIME type de l'image d'apres sa signature, sinon None."""
    if data[:3] == b"\xff\xd8\xff":
        return "image/jpeg"
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return "image/png"
    if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    return None
