from datetime import timedelta

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import VerificationError
from fastapi import Depends, HTTPException, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app.domain.logistics import utcnow

password_hasher = PasswordHasher()
bearer = HTTPBearer(auto_error=False)


def token_for(user, secret):
    now = utcnow()
    return jwt.encode({
        "sub": str(user["id"]), "iat": now, "exp": now + timedelta(hours=8),
        "iss": "smartlocker-operator",
    }, secret, algorithm="HS256")


def valid_password(encoded, password):
    try:
        return password_hasher.verify(encoded, password)
    except VerificationError:
        return False


def operator(request: Request, credential: HTTPAuthorizationCredentials | None = Depends(bearer)):
    unauthorized = HTTPException(401, "Inicia sesión con una cuenta autorizada.", {"WWW-Authenticate": "Bearer"})
    if credential is None:
        raise unauthorized
    try:
        payload = jwt.decode(credential.credentials, request.app.state.secret, algorithms=["HS256"],
                             issuer="smartlocker-operator", options={"require": ["exp", "sub", "iat"]})
        user_id = int(payload["sub"])
    except (jwt.InvalidTokenError, ValueError):
        raise unauthorized from None
    with request.app.state.database.session() as repository:
        user = repository.connection.execute("""
            SELECT id,username,name,role,company_id,site_code FROM operators WHERE id=%s AND enabled
        """, (user_id,)).fetchone()
    if not user:
        raise unauthorized
    request.state.operator_user = user
    return user


def require(*roles):
    def authorized(user=Depends(operator)):
        if user["role"] != "admin" and user["role"] not in roles:
            raise HTTPException(403, "Tu perfil no tiene permiso para esta operación.")
        return user
    return authorized
