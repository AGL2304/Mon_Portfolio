from fastapi import Request
from slowapi import Limiter


def get_client_ip(request: Request) -> str:
    """IP du client reel derriere un proxy (Render/Cloudflare terminent le TLS).

    X-Forwarded-For peut contenir plusieurs IP (client, proxy1, proxy2, ...),
    la premiere est celle du client d'origine. A defaut on retombe sur
    request.client.host (utile en local / tests).
    """
    forwarded = request.headers.get("x-forwarded-for")
    if forwarded:
        return forwarded.split(",")[0].strip()
    return request.client.host if request.client else "unknown"


limiter = Limiter(key_func=get_client_ip)
