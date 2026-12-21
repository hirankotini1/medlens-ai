"""Single-worker, password-protected demo deployment. Never load live data here."""
import os
import secrets
from urllib.parse import parse_qs

from fastapi import Request
from fastapi.responses import HTMLResponse, RedirectResponse, PlainTextResponse

from disease_prediction.api.postgres import schema_name, connection_options

password = os.environ["PREVIEW_PASSWORD"]
if (not schema_name().startswith("medlens_stage_preview_")
        or not connection_options()["user"].startswith("preview_")
        or len(password) < 20 or os.getenv("SMS_GATEWAY_ENABLED") != "false"):
    raise RuntimeError("Preview requires isolated staging settings")

from disease_prediction.api.main import app

# A restart expires preview sessions. The application still enforces its own logins.
session = secrets.token_urlsafe(40)
cookie = "__Host-medlens-preview"
page = """<!doctype html><html lang="en"><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>MedLens preview</title>
<style>
*{box-sizing:border-box}body{margin:0;display:grid;place-items:center;min-height:100svh;background:#edf7f6;color:#133349;font:16px/1.5 system-ui}
form{background:white;border-radius:24px;padding:30px;width:min(90vw,395px);box-shadow:0 12px 44px #11454b14}
strong{letter-spacing:2px;color:#006d70;font-size:13px}h1{line-height:1.2}
input,button{display:block;width:100%;border-radius:12px;padding:14px;font:inherit;margin:8px 0 18px;border:1px solid #aac6ce}
button{background:#006d70;color:white;font-weight:bold;border:none;margin-bottom:0}
</style><form method="post" action="/preview-login">
<strong>AVENQRA AI · MEDLENS</strong><h1>Private preview</h1>
<p>Use fictional information only. This test site is separate from the live hospital.</p>
<label>Preview password<input type="password" name="password" required autocomplete="current-password"></label>
<!--error--><button>Open preview &rarr;</button></form></html>"""


@app.middleware("http")
async def preview_gate(request: Request, call_next):
    path = request.url.path
    if path == "/preview-health" and request.method in ("GET", "HEAD"):
        return PlainTextResponse("ready")
    if path == "/preview-login" and request.method == "POST":
        body = await request.body()
        given = parse_qs(body.decode(errors="replace")).get("password", [""])[0]
        if secrets.compare_digest(given.encode(), password.encode()):
            response = RedirectResponse("/", status_code=303)
            response.set_cookie(cookie, session, max_age=28800, secure=True, httponly=True, samesite="strict")
        else:
            response = HTMLResponse(page.replace("<!--error-->", "<p>Incorrect preview password.</p>"), 401)
    elif secrets.compare_digest(request.cookies.get(cookie, "").encode(), session.encode()):
        response = await call_next(request)
    elif request.method == "GET" and path in ("/", "/patient", "/hospital"):
        response = HTMLResponse(page)
    else:
        response = PlainTextResponse("Preview sign-in required", 401)
    response.headers["Cache-Control"] = "private, no-store"
    response.headers["X-Robots-Tag"] = "noindex, nofollow"
    response.headers["X-Frame-Options"] = "DENY"
    return response
