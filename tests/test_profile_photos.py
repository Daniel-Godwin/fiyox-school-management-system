"""Profile pictures: a person's own, small, clean, and gone with the account."""
import base64
import io

from PIL import Image
from sqlalchemy import select

from app.models.photos import UserPhoto
from tests.conftest import headers

URL = "/api/auth/me/photo"


def picture(size=(900, 600), fmt="JPEG", colour=(20, 120, 80), exif=None) -> bytes:
    out = io.BytesIO()
    Image.new("RGBA" if fmt == "PNG" else "RGB", size, colour).save(out, fmt, **({"exif": exif} if exif else {}))
    return out.getvalue()


def sent(raw: bytes, name="me.jpg"):
    return {"file": (name, raw, "application/octet-stream")}


def opened(uri: str) -> Image.Image:
    assert uri.startswith("data:image/jpeg;base64,")
    return Image.open(io.BytesIO(base64.b64decode(uri.split(",", 1)[1])))


async def _account(client, role, email):
    admin = await headers(client, "admin@gss-ikeja.ng", "admin123")
    r = await client.post("/api/users", headers=admin, json={
        "email": email, "role": role, "first_name": "T", "last_name": "P", "password": "passw0rd"})
    assert r.status_code == 201, r.text
    return await headers(client, email, "passw0rd"), r.json()["user"]["id"], admin


async def test_upload_replace_and_remove(ctx):
    client, ids = ctx
    h = await headers(client, "teacher@gss-ikeja.ng", "teach123")
    assert (await client.get(URL, headers=h)).json() == {"image": None}

    r = await client.put(URL, headers=h, files=sent(picture()))
    assert r.status_code == 200, r.text
    assert opened(r.json()["image"]).size == (256, 256)
    assert len(r.json()["image"]) < 60_000
    assert (await client.get(URL, headers=h)).json() == r.json()

    r2 = await client.put(URL, headers=h, files=sent(picture(fmt="PNG", colour=(200, 20, 20, 255))))
    assert r2.json()["image"] != r.json()["image"]
    async with ids["session_factory"]() as db:
        rows = (await db.execute(select(UserPhoto))).scalars().all()
        assert len(rows) == 1 and rows[0].school_id == ids["school_id"]

    assert (await client.delete(URL, headers=h)).status_code == 204
    assert (await client.get(URL, headers=h)).json() == {"image": None}


async def test_hidden_details_are_dropped(ctx):
    client, _ = ctx
    h = await headers(client, "teacher@gss-ikeja.ng", "teach123")
    exif = Image.Exif()
    exif[271] = "A phone maker"
    raw = picture(exif=exif)
    assert b"A phone maker" in raw
    uri = (await client.put(URL, headers=h, files=sent(raw))).json()["image"]
    assert b"A phone maker" not in base64.b64decode(uri.split(",", 1)[1])


async def test_only_pictures_of_a_sensible_size(ctx):
    client, _ = ctx
    h = await headers(client, "teacher@gss-ikeja.ng", "teach123")
    for raw in (b"", b"<svg onload=alert(1)>", b"\xff\xd8\xff not really a jpeg", picture()[:400]):
        r = await client.put(URL, headers=h, files=sent(raw))
        assert r.status_code == 400, raw[:20]
    assert (await client.put(URL, headers=h, files=sent(b"x" * 5_000_001))).status_code == 413
    assert (await client.put(URL, headers=h, files=sent(picture((8000, 6000), "PNG", 0)))).status_code == 413
    assert (await client.get(URL, headers=h)).json() == {"image": None}


async def test_signed_out_and_students_cannot(ctx):
    client, _ = ctx
    assert (await client.get(URL)).status_code == 401
    assert (await client.put(URL, files=sent(picture()))).status_code == 401
    student, _, _ = await _account(client, "student", "pupil@gss-ikeja.ng")
    assert (await client.put(URL, headers=student, files=sent(picture()))).status_code == 403


async def test_each_person_sees_only_their_own(ctx):
    client, _ = ctx
    h = await headers(client, "teacher@gss-ikeja.ng", "teach123")
    await client.put(URL, headers=h, files=sent(picture()))
    parent, _, admin = await _account(client, "parent", "mum@gss-ikeja.ng")
    assert (await client.get(URL, headers=parent)).json() == {"image": None}
    assert (await client.get(URL, headers=admin)).json() == {"image": None}


async def test_the_owner_has_one_and_leaves_others_alone(ctx):
    client, ids = ctx
    owner = await headers(client, "owner@fiyox.ng", "owner123")
    assert (await client.put(URL, headers=owner, files=sent(picture()))).status_code == 200
    r = await client.post(f"/api/schools/{ids['school_id']}/impersonate", headers=owner)
    acting = {"Authorization": f"Bearer {r.json()['access_token']}"}
    assert (await client.put(URL, headers=acting, files=sent(picture()))).status_code == 403
    assert (await client.delete(URL, headers=acting)).status_code == 403


async def test_it_goes_when_the_account_is_offboarded(ctx):
    client, ids = ctx
    h, user_id, admin = await _account(client, "bursar", "leaving@gss-ikeja.ng")
    await client.put(URL, headers=h, files=sent(picture()))
    assert (await client.delete(f"/api/users/{user_id}", headers=admin)).status_code == 200
    async with ids["session_factory"]() as db:
        assert (await db.execute(select(UserPhoto))).scalars().first() is None
