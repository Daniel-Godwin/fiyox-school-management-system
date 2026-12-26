"""Bulk import endpoints: download a template, then upload students in one file."""
from typing import Annotated
from fastapi import (
    APIRouter, Depends, File, HTTPException, Query, Request, UploadFile,
)
from fastapi.responses import StreamingResponse
from io import BytesIO
from app.core.deps import DbDep, require_roles, tenant_scope
from app.models.school import User, Role
from app.services.importer import (
    MAX_ROWS, REQUIRED, import_students, parse_upload, template_csv, template_xlsx,
)

MAX_BYTES = 5 * 1024 * 1024

router = APIRouter(prefix="/api/import")


@router.get("/students/template", tags=["import"])
async def download_template(
    _: Annotated[User, Depends(require_roles(Role.SCHOOL_ADMIN))],
    format: str = Query("csv", pattern="^(csv|xlsx)$"),
):
    if format == "xlsx":
        return StreamingResponse(
            BytesIO(template_xlsx()),
            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            headers={"Content-Disposition":
                     'attachment; filename="Fiyox student list.xlsx"'})
    data = template_csv().encode("utf-8-sig")
    return StreamingResponse(
        BytesIO(data), media_type="text/csv",
        headers={"Content-Disposition": 'attachment; filename="fiyox_students_template.csv"'})


@router.post("/students", tags=["import"])
async def upload_students(
    request: Request,
    db: DbDep,
    user: Annotated[User, Depends(require_roles(Role.SCHOOL_ADMIN))],
    file: UploadFile = File(...),
    auto_create_classes: bool = Query(True,
        description="Create missing classes/arms from the sheet instead of erroring"),
    dry_run: bool = Query(False, description="Validate only; write nothing"),
):
    school_id = tenant_scope(user)
    content = await file.read(MAX_BYTES + 1)
    if len(content) > MAX_BYTES:
        raise HTTPException(status_code=413, detail="The file is larger than 5 MB")
    if not content:
        raise HTTPException(status_code=400, detail="Empty file")
    try:
        rows = parse_upload(file.filename, content)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    if not rows:
        raise HTTPException(status_code=400, detail="No students found in the file")
    missing = [f.replace("_", " ") for f in REQUIRED if f not in rows[0]]
    if missing:
        raise HTTPException(status_code=400, detail=(
            f"The first row must name the columns. Not found: {', '.join(missing)}. "
            "Download the template to see how it should look."))
    if len(rows) > MAX_ROWS:
        raise HTTPException(status_code=400, detail=(
            f"The file has {len(rows)} students. Import at most {MAX_ROWS} at a time."))

    ip = request.client.host if request.client else None
    try:
        return await import_students(
            db, school_id, user.id, rows,
            auto_create=auto_create_classes, dry_run=dry_run, ip=ip)
    except ValueError as e:
        raise HTTPException(status_code=409, detail=str(e))
