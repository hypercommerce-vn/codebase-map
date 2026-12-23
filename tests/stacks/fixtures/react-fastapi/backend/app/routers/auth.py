from fastapi import APIRouter, HTTPException

router = APIRouter()


def verify_password(email: str, password: str) -> bool:
    return bool(email and password)


@router.post("/login")
def login(payload: dict):
    if not verify_password(payload["email"], payload["password"]):
        raise HTTPException(401)
    return {"token": "x"}
