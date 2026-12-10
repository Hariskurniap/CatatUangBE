from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import APIRouter, Depends, HTTPException, status
from google.auth.transport import requests as google_requests
from google.oauth2 import id_token
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..config import settings
from ..database import get_db
from ..models import User
from ..passwords import hash_password, verify_password
from ..schemas import GoogleLoginIn, LoginIn, PasswordChangeIn, RegisterIn, TokenOut, UserOut, UserUpdate
from ..security import create_token, get_current_user
from ..seed import seed_default_categories

router = APIRouter(prefix="/api/auth", tags=["auth"])
_google_request = google_requests.Request()


def _token(user: User) -> TokenOut:
    return TokenOut(access_token=create_token(user.id), user=UserOut.model_validate(user))


def _norm(email: str) -> str:
    return email.strip().lower()


# ---------- Email + password ----------
@router.post("/register", response_model=TokenOut, status_code=201)
def register(body: RegisterIn, db: Session = Depends(get_db)):
    email = _norm(body.email)
    if db.scalar(select(User.id).where(User.email == email)):
        raise HTTPException(status.HTTP_409_CONFLICT, "Email sudah terdaftar. Silakan masuk.")
    user = User(email=email, name=body.name.strip(), password_hash=hash_password(body.password))
    db.add(user)
    try:
        db.flush()
    except IntegrityError:  # dua pendaftaran bersamaan
        db.rollback()
        raise HTTPException(status.HTTP_409_CONFLICT, "Email sudah terdaftar. Silakan masuk.")
    seed_default_categories(db, user.id)
    db.commit()
    db.refresh(user)
    return _token(user)


@router.post("/login", response_model=TokenOut)
def login(body: LoginIn, db: Session = Depends(get_db)):
    user = db.scalar(select(User).where(User.email == _norm(body.email)))
    if not verify_password(body.password, user.password_hash if user else None):
        msg = "Email atau password salah"
        if user and not user.password_hash and user.google_sub:
            msg = "Akun ini terdaftar lewat Google. Silakan masuk dengan Google."
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, msg)
    return _token(user)


@router.post("/password", response_model=UserOut)
def change_password(body: PasswordChangeIn, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """Ganti password, atau buat password untuk akun yang sebelumnya hanya login lewat Google."""
    if user.password_hash and not verify_password(body.current_password or "", user.password_hash):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Password lama salah")
    user.password_hash = hash_password(body.new_password)
    db.commit()
    return user


# ---------- Google ----------
@router.post("/google", response_model=TokenOut)
def login_google(body: GoogleLoginIn, db: Session = Depends(get_db)):
    """Terima ID token dari Google Sign-In (web atau native Capacitor), verifikasi, lalu terbitkan JWT aplikasi."""
    if not settings.google_audiences:
        raise HTTPException(status.HTTP_500_INTERNAL_SERVER_ERROR, "GOOGLE_CLIENT_IDS belum diatur di server")
    try:
        info = id_token.verify_oauth2_token(body.credential, _google_request, audience=settings.google_audiences)
    except ValueError as e:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, f"Token Google tidak valid: {e}")
    if not info.get("email_verified", False):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Email Google belum terverifikasi")

    sub, email = info["sub"], _norm(info["email"])
    user = db.scalar(select(User).where(User.google_sub == sub))
    if user is None:
        user = db.scalar(select(User).where(User.email == email))
        if user is not None:
            # Akun email+password dengan email yang sama -> sambungkan ke Google.
            # Email pendaftaran manual belum pernah diverifikasi, jadi bisa saja didaftarkan orang lain lebih dulu.
            # Google membuktikan pemilik email asli, maka password lama dihapus agar akun tidak bisa diambil alih.
            if not user.email_verified:
                user.password_hash = None
            user.google_sub = sub
        else:
            user = User(google_sub=sub, email=email, name=info.get("name", ""))
            db.add(user)
            db.flush()
            seed_default_categories(db, user.id)
    user.email_verified = True
    user.picture = info.get("picture") or user.picture
    if not user.name:
        user.name = info.get("name", "")
    db.commit()
    db.refresh(user)
    return _token(user)


# ---------- Profil ----------
@router.get("/me", response_model=UserOut)
def me(user: User = Depends(get_current_user)):
    return user


@router.patch("/me", response_model=UserOut)
def update_me(body: UserUpdate, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    data = body.model_dump(exclude_unset=True)
    if "timezone" in data:
        try:
            ZoneInfo(data["timezone"])
        except (ZoneInfoNotFoundError, ValueError):
            raise HTTPException(422, "Zona waktu tidak dikenal")
    for k, v in data.items():
        setattr(user, k, v)
    db.commit()
    return user
