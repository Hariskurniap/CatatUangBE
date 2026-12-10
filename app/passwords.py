import bcrypt

# Hash palsu agar waktu respons login sama, baik email terdaftar maupun tidak.
_DUMMY_HASH = bcrypt.hashpw(b"dummy-password", bcrypt.gensalt()).decode()


def hash_password(password: str) -> str:
    return bcrypt.hashpw(password.encode("utf-8"), bcrypt.gensalt(rounds=12)).decode()


def verify_password(password: str, hashed: str | None) -> bool:
    ok = bcrypt.checkpw(password.encode("utf-8"), (hashed or _DUMMY_HASH).encode())
    return ok and hashed is not None
