from fastapi.responses import Response

SESSION_COOKIE = "mg_session"


def attach_session(response: Response, session_id: str) -> Response:
    response.set_cookie(
        key=SESSION_COOKIE,
        value=session_id,
        httponly=True,
        samesite="lax",
        path="/",
    )
    return response
