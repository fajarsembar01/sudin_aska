"""TOA authorization-code bridge. Passwords and Flask cookies stay in admin."""
from __future__ import annotations

import base64
import hashlib
import hmac
import re
import secrets
from urllib.parse import urlencode, urlsplit

from flask import Blueprint, abort, current_app, jsonify, redirect, request, url_for

from .auth import current_user
from .db_access import get_cursor

toa_sso_bp = Blueprint("toa_sso", __name__)
CLIENT_ID = "toa"
CODE_TTL_SECONDS = 120
_OPAQUE = re.compile(r"^[A-Za-z0-9_-]{43}$")
_VERIFIER = re.compile(r"^[A-Za-z0-9._~-]{43,128}$")
_STATE = re.compile(r"^[A-Za-z0-9_-]{32,256}$")


def sso_ready() -> bool:
    config = current_app.config
    if not config.get("TOA_SSO_ENABLED") or len(config.get("TOA_SSO_CLIENT_SECRET", "")) < 32:
        return False
    callback = urlsplit(config.get("TOA_SSO_REDIRECT_URI", ""))
    start = urlsplit(config.get("TOA_SSO_START_URL", ""))
    return bool(
        callback.scheme == start.scheme == "https"
        and callback.netloc and callback.netloc == start.netloc
        and not callback.username and not start.username
        and callback.path and start.path
        and not callback.query and not callback.fragment
        and not start.query and not start.fragment
    )


@toa_sso_bp.app_context_processor
def inject_toa_sso():
    return {"toa_sso_enabled": sso_ready()}


@toa_sso_bp.after_request
def private_response(response):
    response.headers["Cache-Control"] = "no-store"
    response.headers["Pragma"] = "no-cache"
    response.headers["Referrer-Policy"] = "no-referrer"
    return response


def fetch_operator(user_id):
    """Always recheck approval, role and school in the authoritative database."""
    with get_cursor() as cur:
        cur.execute("""
            SELECT u.id, u.email, u.full_name, u.school_id,
                   s.npsn, s.name AS school_name, s.jenjang
            FROM dashboard_users u
            JOIN portal_schools s ON s.id = u.school_id
            WHERE u.id = %s AND u.role = 'sekolah'
              AND COALESCE(u.account_status, 'approved') = 'approved'
              AND s.npsn IS NOT NULL AND BTRIM(s.npsn) <> ''
        """, (user_id,))
        row = cur.fetchone()
        return dict(row) if row else None


def _digest(code):
    return hashlib.sha256(code.encode("ascii")).hexdigest()


def issue_code(operator, challenge, redirect_uri):
    code = secrets.token_urlsafe(32)
    with get_cursor(commit=True) as cur:
        cur.execute("DELETE FROM dashboard_toa_sso_codes WHERE expires_at <= NOW()")
        cur.execute("""
            INSERT INTO dashboard_toa_sso_codes
                (code_hash, client_id, user_id, school_id, code_challenge, redirect_uri, expires_at)
            VALUES (%s, %s, %s, %s, %s, %s, NOW() + %s * INTERVAL '1 second')
        """, (_digest(code), CLIENT_ID, operator["id"], operator["school_id"], challenge, redirect_uri, CODE_TTL_SECONDS))
    return code


def redeem_code(code, challenge, redirect_uri):
    # DELETE ... RETURNING is atomic across workers: only one exchange can succeed.
    with get_cursor(commit=True) as cur:
        cur.execute("""
            DELETE FROM dashboard_toa_sso_codes
            WHERE code_hash = %s AND client_id = %s AND code_challenge = %s
              AND redirect_uri = %s AND expires_at > NOW()
            RETURNING user_id, school_id
        """, (_digest(code), CLIENT_ID, challenge, redirect_uri))
        row = cur.fetchone()
        return dict(row) if row else None


@toa_sso_bp.get("/auth/sso/toa")
def launch():
    if not sso_ready():
        abort(503, "Integrasi TOA belum diaktifkan.")
    # TOA creates state and a PKCE verifier in its own session before authorization.
    return redirect(current_app.config["TOA_SSO_START_URL"])


@toa_sso_bp.get("/auth/sso/toa/authorize")
def authorize():
    if not sso_ready():
        abort(503, "Integrasi TOA belum diaktifkan.")
    callback = current_app.config["TOA_SSO_REDIRECT_URI"]
    state = request.args.get("state", "")
    challenge = request.args.get("code_challenge", "")
    if (
        request.args.get("client_id") != CLIENT_ID
        or request.args.get("response_type") != "code"
        or request.args.get("redirect_uri") != callback
        or request.args.get("code_challenge_method") != "S256"
        or not _OPAQUE.fullmatch(challenge)
        or not _STATE.fullmatch(state)
    ):
        abort(400, "Permintaan SSO tidak valid.")
    user = current_user()
    if not user:
        return redirect(url_for("auth.login", next=request.full_path))
    operator = fetch_operator(user["id"])
    if not operator:
        abort(403, "TOA hanya tersedia untuk akun sekolah yang disetujui dan memiliki NPSN.")
    code = issue_code(operator, challenge, callback)
    return redirect(callback + "?" + urlencode({"code": code, "state": state}))


@toa_sso_bp.post("/api/sso/toa/token")
def token():
    if not sso_ready():
        return jsonify(error="temporarily_unavailable"), 503
    auth = request.authorization
    if not (
        auth and auth.type == "basic" and auth.username == CLIENT_ID
        and hmac.compare_digest(
            (auth.password or "").encode(), current_app.config["TOA_SSO_CLIENT_SECRET"].encode()
        )
    ):
        response = jsonify(error="invalid_client")
        response.status_code = 401
        response.headers["WWW-Authenticate"] = 'Basic realm="TOA SSO"'
        return response
    if request.form.get("grant_type") != "authorization_code":
        return jsonify(error="unsupported_grant_type"), 400
    code = request.form.get("code", "")
    verifier = request.form.get("code_verifier", "")
    callback = request.form.get("redirect_uri", "")
    if (not _OPAQUE.fullmatch(code) or not _VERIFIER.fullmatch(verifier)
            or callback != current_app.config["TOA_SSO_REDIRECT_URI"]):
        return jsonify(error="invalid_grant"), 400
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode("ascii")).digest()).rstrip(b"=").decode()
    grant = redeem_code(code, challenge, callback)
    operator = fetch_operator(grant["user_id"]) if grant else None
    if not operator or operator["school_id"] != grant["school_id"]:
        return jsonify(error="invalid_grant"), 400
    # This is a one-time identity exchange, not an OAuth access-token issuer.
    return jsonify(
        issuer="https://admin.sudindikju2.com", audience=CLIENT_ID,
        user={"id": operator["id"], "sub": f"dashboard:{operator['id']}",
              "name": operator["full_name"], "email": operator["email"], "role": "operator"},
        school={"npsn": operator["npsn"], "name": operator["school_name"], "jenjang": operator["jenjang"]},
    )
