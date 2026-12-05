import httpx
from fastapi import HTTPException

from app.core.config import settings


async def auth_request(
    endpoint: str,
    *,
    payload: dict[str, object] | None = None,
    access_token: str | None = None,
) -> dict[str, object]:
    if not settings.supabase_url or not settings.supabase_anon_key:
        raise HTTPException(status_code=503, detail="Supabase Auth is not configured")

    headers = {"apikey": settings.supabase_anon_key}
    if access_token:
        headers["Authorization"] = f"Bearer {access_token}"

    url = f"{settings.supabase_url.rstrip('/')}/auth/v1/{endpoint.lstrip('/')}"
    try:
        async with httpx.AsyncClient(timeout=15) as client:
            response = await client.post(url, json=payload, headers=headers)
    except httpx.TimeoutException as exc:
        raise HTTPException(status_code=504, detail="Supabase Auth request timed out") from exc
    except httpx.RequestError as exc:
        raise HTTPException(status_code=502, detail="Could not reach Supabase Auth") from exc

    try:
        result = response.json() if response.content else {}
    except ValueError as exc:
        raise HTTPException(status_code=502, detail="Supabase Auth returned an invalid response") from exc

    if not response.is_success:
        if isinstance(result, dict):
            detail = (result.get("msg") or result.get("message") or
                      result.get("error_description") or result.get("error"))
        else:
            detail = None
        status_code = response.status_code if 400 <= response.status_code < 500 else 502
        raise HTTPException(status_code=status_code, detail=detail or "Supabase Auth request failed")

    if isinstance(result, dict):
        return result
    return {"data": result}
