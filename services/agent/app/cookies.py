from fastapi.responses import JSONResponse

SESSION_COOKIE = "mg_session"


def attach_session(response: JSONResponse, session_id: str) -> JSONResponse:
    response.set_cookie(
        key=SESSION_COOKIE,
        value=session_id,
        httponly=True,
        samesite="lax",
        path="/",
    )
    return response
