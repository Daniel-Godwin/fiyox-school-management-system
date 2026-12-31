"""A person's own profile picture. Only the owner of the account can see it,
change it or remove it here."""
from fastapi import APIRouter, File, HTTPException, UploadFile
from sqlalchemy import delete, select

from app.core.acting import acting_owner
from app.core.deps import CurrentUser, DbDep
from app.models.photos import UserPhoto
from app.models.school import Role
from app.services.photos import data_uri, to_profile_picture

router = APIRouter(prefix="/api/auth/me/photo", tags=["auth"])


def _own_account(user: CurrentUser) -> None:
    if user.role == Role.STUDENT:
        # pupils are children: a picture of them is for the school and parents to agree first
        raise HTTPException(status_code=403, detail="Student accounts do not have profile pictures.")
    if acting_owner.get():
        raise HTTPException(status_code=403, detail="You are in support mode. Only the person can change their picture.")


@router.get("")
async def my_photo(db: DbDep, user: CurrentUser):
    photo = (await db.execute(select(UserPhoto).where(UserPhoto.user_id == user.id))).scalars().first()
    return {"image": data_uri(photo.image, photo.mime) if photo else None}


@router.put("")
async def set_photo(db: DbDep, user: CurrentUser, file: UploadFile = File(...)):
    _own_account(user)
    image = await to_profile_picture(file)
    photo = (await db.execute(select(UserPhoto).where(UserPhoto.user_id == user.id))).scalars().first()
    if photo:
        photo.image, photo.mime, photo.updated_by = image, "image/jpeg", user.id
    else:
        db.add(UserPhoto(user_id=user.id, school_id=user.school_id, image=image, created_by=user.id))
    await db.commit()
    return {"image": data_uri(image, "image/jpeg")}


@router.delete("", status_code=204)
async def remove_photo(db: DbDep, user: CurrentUser):
    _own_account(user)
    await db.execute(delete(UserPhoto).where(UserPhoto.user_id == user.id))
    await db.commit()
