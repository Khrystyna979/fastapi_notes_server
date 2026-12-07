import os
import logging
import redis.asyncio as redis
from redis.exceptions import RedisError
from typing import Optional
from src.schemas import UserDb
from dotenv import load_dotenv
from jose import JWTError, jwt
from fastapi import HTTPException, status, Depends
from fastapi.security import OAuth2PasswordBearer
from passlib.context import CryptContext
from datetime import datetime, timedelta, timezone
from sqlalchemy.orm import Session

from src.database.db import get_db
from src.repository import users as repository_users
from src.conf.config import settings

load_dotenv()

SECRET_KEY = settings.secret_key

if not SECRET_KEY:
    raise RuntimeError("Environment SECRET_KEY variable not set.")

ALGORITHM = settings.algorithm

logger = logging.getLogger(__name__)

USER_CACHE_TTL = 900

class Auth:

    pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")
    oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/api/auth/login")
    r = redis.Redis(host=settings.redis_host, port=settings.redis_port, db=0, decode_responses=True)
    
    @staticmethod
    def _user_key(email: str) -> str:
        return f"user:{email}"
    
    def verify_password(self, plain_password, hashed_password):
        return self.pwd_context.verify(plain_password, hashed_password)

    def get_password_hash(self, password: str):
        return self.pwd_context.hash(password)

    # define a function to generate a new access token
    async def create_access_token(self, data: dict, expires_delta: Optional[float] = None):
        to_encode = data.copy()
        now = datetime.now(timezone.utc)
        if expires_delta:
            expire = now + timedelta(seconds=expires_delta)
        else:
            expire = now + timedelta(minutes=15)
        to_encode.update({"iat": now, "exp": expire, "scope": "access_token"})
        encoded_access_token = jwt.encode(to_encode, SECRET_KEY, algorithm=ALGORITHM)
        return encoded_access_token

    # define a function to generate a new refresh token
    async def create_refresh_token(self, data: dict, expires_delta: Optional[float] = None):
        to_encode = data.copy()
        now = datetime.now(timezone.utc)
        if expires_delta:
            expire = now + timedelta(seconds=expires_delta)
        else:
            expire = now + timedelta(days=7)
        to_encode.update({"iat": now, "exp": expire, "scope": "refresh_token"})
        encoded_refresh_token = jwt.encode(to_encode, SECRET_KEY, algorithm=ALGORITHM)
        return encoded_refresh_token

    async def decode_refresh_token(self, refresh_token: str):
        try:
            payload = jwt.decode(refresh_token, SECRET_KEY, algorithms=[ALGORITHM])
            if payload['scope'] == 'refresh_token':
                email = payload['sub']
                return email
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail='Invalid scope for token')
        except JWTError:
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail='Could not validate credentials')

    async def invalidate_user_cache(self, email: str) -> None:
        try:
            await self.r.delete(self._user_key(email))
        except RedisError as err:
            logger.warning("Redis unavailable on delete: %s", err)
    
    async def get_current_user(self, token: str = Depends(oauth2_scheme),
                               db: Session = Depends(get_db)):
        credentials_exception = HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Could not validate credentials",
            headers={"WWW-Authenticate": "Bearer"},
        )

        try:
            payload = jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM])
            if payload.get("scope") != "access_token":
                raise credentials_exception
            email = payload.get("sub")
            if email is None:
                raise credentials_exception
        except JWTError:
            raise credentials_exception

        key = self._user_key(email)

        try:
            cached = await self.r.get(key)
        except RedisError as err:
            logger.warning("Redis unavailable on get: %s", err)
            cached = None

        if cached is not None:
            return UserDb.model_validate_json(cached)

        user = await repository_users.get_user_by_email(email, db)
        if user is None:
            raise credentials_exception

        user_data = UserDb.model_validate(user)

        try:
            await self.r.set(key, user_data.model_dump_json(), ex=USER_CACHE_TTL)
        except RedisError as err:
            logger.warning("Redis unavailable on set: %s", err)

        return user_data
    
    def create_email_token(self, data: dict):
        to_encode = data.copy()
        now = datetime.now(timezone.utc)
        expire = now + timedelta(hours=24)
        to_encode.update({"iat": now, "exp": expire, "scope": "email_token"})
        token = jwt.encode(to_encode, SECRET_KEY, algorithm=ALGORITHM)
        return token

    async def get_email_from_token(self, token: str):
        try:
            payload = jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM])
        except JWTError as e:
            print(e)
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="Invalid token for email verification",
            )

        if payload.get("scope") != "email_token" or not payload.get("sub"):
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="Invalid token for email verification",
            )

        return payload["sub"]

auth_service = Auth()
