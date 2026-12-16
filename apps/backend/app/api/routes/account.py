"""
/api/account — a logged-in customer's own details: profile, saved delivery
addresses, password, email confirmation.

Checkout fills itself from here (2026-10-29), so a returning customer
doesn't type their details or address again; they edit them only when
something changed. Every route acts on the caller's own account and nothing
else -- there is no user id in any path.
"""

import re
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field, field_validator

from app.api.core.db import db
from app.api.routes.auth import (
    PASSWORD_MIN_LENGTH,
    get_current_user,
    get_password_hash,
    issue_access_token,
    verify_password,
)

router = APIRouter()

MAX_ADDRESSES = 20
PINCODE = re.compile(r"^[1-9][0-9]{5}$")


def _clean(value: Optional[str]) -> Optional[str]:
    value = (value or "").strip()
    return value or None


# ── Models ─────────────────────────────────────────────────────────────────

class AddressIn(BaseModel):
    """A delivery place. Who to contact is the account's own name and phone."""
    label: Optional[str] = Field(None, max_length=40)
    line1: str = Field(..., min_length=1, max_length=200)
    line2: Optional[str] = Field(None, max_length=200)
    city: str = Field(..., min_length=1, max_length=80)
    state: str = Field(..., min_length=1, max_length=80)
    pincode: str
    isDefault: bool = False

    @field_validator("pincode")
    @classmethod
    def _pincode(cls, v: str) -> str:
        v = v.strip()
        if not PINCODE.match(v):
            raise ValueError("Enter a 6-digit PIN code.")
        return v


class AddressOut(BaseModel):
    id: str
    label: Optional[str] = None
    line1: str
    line2: Optional[str] = None
    city: str
    state: str
    pincode: str
    country: str
    isDefault: bool


class ProfileUpdate(BaseModel):
    name: Optional[str] = Field(None, min_length=1, max_length=120)
    phone: Optional[str] = Field(None, max_length=20)
    company: Optional[str] = Field(None, max_length=120)


class AccountOut(BaseModel):
    id: str
    name: str
    email: str
    phone: Optional[str] = None
    company: Optional[str] = None
    emailVerified: bool
    addresses: List[AddressOut]


class PasswordChange(BaseModel):
    currentPassword: str
    newPassword: str


class MessageOut(BaseModel):
    message: str


class PasswordChangeOut(BaseModel):
    """A password change ends every older session (#527), including the one
    that made it, so the caller gets a new token to carry on with."""
    message: str
    access_token: str
    token_type: str = "bearer"


# ── Helpers ────────────────────────────────────────────────────────────────

def _address_out(a) -> dict:
    return {
        "id": a.id, "label": a.label, "line1": a.line1, "line2": a.line2, "city": a.city,
        "state": a.state, "pincode": a.pincode, "country": a.country, "isDefault": a.isDefault,
    }


def _address_data(body: AddressIn) -> dict:
    return {
        "label": _clean(body.label),
        "line1": body.line1.strip(),
        "line2": _clean(body.line2),
        "city": body.city.strip(),
        "state": body.state.strip(),
        "pincode": body.pincode,
    }


async def _addresses(user_id: str) -> list:
    # Default first, then the most recently changed.
    return await db.address.find_many(
        where={"userId": user_id}, order=[{"isDefault": "desc"}, {"updatedAt": "desc"}]
    )


async def _own_address(address_id: str, user_id: str):
    address = await db.address.find_first(where={"id": address_id, "userId": user_id})
    if not address:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Address not found.")
    return address


async def _account_out(user_id: str) -> dict:
    user = await db.user.find_unique(where={"id": user_id})
    if not user:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Account not found.")
    return {
        "id": user.id, "name": user.name, "email": user.email, "phone": user.phone,
        "company": user.company, "emailVerified": bool(getattr(user, "emailVerifiedAt", None)),
        "addresses": [_address_out(a) for a in await _addresses(user.id)],
    }


# ── Profile ────────────────────────────────────────────────────────────────

@router.get("", response_model=AccountOut)
async def get_account(current_user: dict = Depends(get_current_user)):
    return await _account_out(current_user["id"])


@router.patch("", response_model=AccountOut)
async def update_profile(body: ProfileUpdate, current_user: dict = Depends(get_current_user)):
    data = {}
    if body.name is not None:
        data["name"] = body.name.strip()
    if body.phone is not None:
        data["phone"] = _clean(body.phone)
    if body.company is not None:
        data["company"] = _clean(body.company)
    if data:
        await db.user.update(where={"id": current_user["id"]}, data=data)
    return await _account_out(current_user["id"])


@router.post("/password", response_model=PasswordChangeOut)
async def change_password(body: PasswordChange, current_user: dict = Depends(get_current_user)):
    user = await db.user.find_unique(where={"id": current_user["id"]})
    if not user or not user.passwordHash or not verify_password(body.currentPassword, user.passwordHash):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Your current password isn't right.")
    if len(body.newPassword) < PASSWORD_MIN_LENGTH:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, f"Use at least {PASSWORD_MIN_LENGTH} characters for your new password.")
    user = await db.user.update(where={"id": user.id}, data={"passwordHash": get_password_hash(body.newPassword)})
    return {
        "message": "Password changed.",
        "access_token": issue_access_token(user.id, user.role, user.passwordHash),
        "token_type": "bearer",
    }


@router.post("/verify-email/send", response_model=MessageOut)
async def resend_verification(current_user: dict = Depends(get_current_user)):
    user = await db.user.find_unique(where={"id": current_user["id"]})
    if not user:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Account not found.")
    if getattr(user, "emailVerifiedAt", None):
        return {"message": "Your email is already confirmed."}
    from app.services.account_mail import send_verification_email
    if not await send_verification_email(user):
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "We couldn't send the email right now. Try again in a few minutes.")
    return {"message": f"We've sent a confirmation link to {user.email}."}


# ── Addresses ──────────────────────────────────────────────────────────────

@router.post("/addresses", response_model=AddressOut, status_code=status.HTTP_201_CREATED)
async def add_address(body: AddressIn, current_user: dict = Depends(get_current_user)):
    user_id = current_user["id"]
    existing = await db.address.count(where={"userId": user_id})
    if existing >= MAX_ADDRESSES:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, f"You can save up to {MAX_ADDRESSES} addresses. Delete one you no longer use.")
    # The first address is the default; a new default replaces the old one.
    make_default = body.isDefault or existing == 0
    async with db.tx() as tx:
        if make_default:
            await tx.address.update_many(where={"userId": user_id, "isDefault": True}, data={"isDefault": False})
        address = await tx.address.create(data={**_address_data(body), "userId": user_id, "isDefault": make_default})
    return _address_out(address)


@router.put("/addresses/{address_id}", response_model=AddressOut)
async def update_address(address_id: str, body: AddressIn, current_user: dict = Depends(get_current_user)):
    user_id = current_user["id"]
    current = await _own_address(address_id, user_id)
    make_default = body.isDefault or current.isDefault
    async with db.tx() as tx:
        if make_default and not current.isDefault:
            await tx.address.update_many(where={"userId": user_id, "isDefault": True}, data={"isDefault": False})
        address = await tx.address.update(
            where={"id": address_id}, data={**_address_data(body), "isDefault": make_default}
        )
    return _address_out(address)


@router.post("/addresses/{address_id}/default", response_model=AddressOut)
async def make_default_address(address_id: str, current_user: dict = Depends(get_current_user)):
    user_id = current_user["id"]
    await _own_address(address_id, user_id)
    async with db.tx() as tx:
        await tx.address.update_many(where={"userId": user_id, "isDefault": True}, data={"isDefault": False})
        address = await tx.address.update(where={"id": address_id}, data={"isDefault": True})
    return _address_out(address)


@router.delete("/addresses/{address_id}", response_model=MessageOut)
async def delete_address(address_id: str, current_user: dict = Depends(get_current_user)):
    user_id = current_user["id"]
    address = await _own_address(address_id, user_id)
    async with db.tx() as tx:
        await tx.address.delete(where={"id": address_id})
        if address.isDefault:
            # Keep a default while any address is left: the most recently changed.
            newest = await tx.address.find_first(where={"userId": user_id}, order={"updatedAt": "desc"})
            if newest:
                await tx.address.update(where={"id": newest.id}, data={"isDefault": True})
    return {"message": "Address deleted."}
