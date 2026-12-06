from datetime import timedelta

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import VerificationError
from fastapi import Depends, HTTPException, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app.domain.logistics import utcnow

password_hasher = PasswordHasher()
bearer = HTTPBearer(auto_error=False)


def token_for(user, secret, issuer="smartlocker-operator"):
    now = utcnow()
    return jwt.encode({
        "sub": str(user["id"]), "iat": now, "exp": now + timedelta(hours=8),
        "iss": issuer,
    }, secret, algorithm="HS256")


def valid_password(encoded, password):
    try:
        return password_hasher.verify(encoded, password)
    except VerificationError:
        return False


def token_subject(request, credential, issuer):
    unauthorized = HTTPException(401, "Inicia sesión con una cuenta autorizada.", {"WWW-Authenticate": "Bearer"})
    if credential is None:
        raise unauthorized
    try:
        payload = jwt.decode(credential.credentials, request.app.state.secret, algorithms=["HS256"],
                             issuer=issuer, options={"require": ["exp", "sub", "iat"]})
        return int(payload["sub"])
    except (jwt.InvalidTokenError, ValueError):
        raise unauthorized from None


def authenticated_operator(request: Request, credential: HTTPAuthorizationCredentials | None = Depends(bearer)):
    user_id = token_subject(request, credential, "smartlocker-operator")
    with request.app.state.database.session() as repository:
        user = repository.connection.execute("""
            SELECT id,username,name,role,company_id,site_code FROM operators WHERE id=%s AND enabled
        """, (user_id,)).fetchone()
    if not user:
        raise HTTPException(401, "La cuenta no está habilitada.")
    request.state.operator_user = user
    return user


def operator(user=Depends(authenticated_operator)):
    if not user["company_id"]:
        raise HTTPException(403, "Abre el espacio de administración de SmartLocker.")
    return user


def platform_admin(user=Depends(authenticated_operator)):
    if user["company_id"] or user["role"] != "admin":
        raise HTTPException(403, "Este espacio requiere acceso de plataforma.")
    return user


def require(*roles):
    def authorized(user=Depends(operator)):
        if user["role"] != "admin" and user["role"] not in roles:
            raise HTTPException(403, "Tu perfil no tiene permiso para esta operación.")
        return user
    return authorized
