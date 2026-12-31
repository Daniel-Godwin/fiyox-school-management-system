"""Turn whatever a person uploads into one small, clean profile picture.

The file is opened and drawn again rather than stored as sent: that proves it is
a picture, drops the hidden details phones put in (such as where it was taken),
and keeps every picture to a few kilobytes.
"""
import base64
import io

from fastapi import HTTPException, UploadFile
from PIL import Image, ImageOps, UnidentifiedImageError

MAX_BYTES = 5_000_000
MAX_PIXELS = 40_000_000       # a small file can unpack into a huge picture
SIDE = 256


async def to_profile_picture(file: UploadFile) -> bytes:
    raw = await file.read(MAX_BYTES + 1)
    if not raw:
        raise HTTPException(status_code=400, detail="The file is empty")
    if len(raw) > MAX_BYTES:
        raise HTTPException(status_code=413, detail="That picture is over 5 MB. Please choose a smaller one.")
    try:
        picture = Image.open(io.BytesIO(raw), formats=("JPEG", "PNG", "WEBP"))
        if picture.width * picture.height > MAX_PIXELS:
            raise HTTPException(status_code=413, detail="That picture is too large. Please choose a smaller one.")
        picture = ImageOps.exif_transpose(picture).convert("RGBA")
    except (UnidentifiedImageError, OSError, SyntaxError, ValueError, Image.DecompressionBombError) as e:
        raise HTTPException(status_code=400,
                            detail="That file is not a picture Fiyox can read. Please use a JPEG, PNG or WebP.") from e
    square = ImageOps.fit(picture, (SIDE, SIDE), Image.Resampling.LANCZOS)
    page = Image.new("RGB", (SIDE, SIDE), "white")       # see-through parts become white
    page.paste(square, mask=square.getchannel("A"))
    out = io.BytesIO()
    page.save(out, "JPEG", quality=82, optimize=True)
    return out.getvalue()


def data_uri(image: bytes, mime: str) -> str:
    return f"data:{mime};base64,{base64.b64encode(image).decode()}"
