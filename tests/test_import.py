"""Bulk student import — validation, duplicates, auto-create, dry-run, xlsx."""
import io
from tests.conftest import headers

CSV = (
    "admission_number,first_name,last_name,gender,class,arm\n"
    "GSS/25/201,Blessing,Adewale,female,SS3,C\n"   # new class+arm auto-created
    "GSS/25/202,Emeka,Okonkwo,male,SS3,C\n"        # reuses SS3/C
    "GSS/25/001,Chinedu,Eze,male,JSS1,A\n"         # duplicate of seeded student
    "GSS/25/203,Bad,Gender,unknown,JSS1,A\n"       # invalid gender
    "GSS/25/204,,NoName,male,JSS1,A\n"             # missing first name
)


async def test_dry_run_writes_nothing(ctx):
    client, _ = ctx
    h = await headers(client, "admin@gss-ikeja.ng", "admin123")
    before = len((await client.get("/api/students", headers=h)).json())
    res = (await client.post("/api/import/students?dry_run=true", headers=h,
           files={"file": ("s.csv", CSV, "text/csv")})).json()
    assert res["dry_run"] is True
    assert res["created"] == 2 and res["skipped"] == 1 and res["errors"] == 2
    after = len((await client.get("/api/students", headers=h)).json())
    assert before == after  # nothing persisted


async def test_real_import_counts_and_reasons(ctx):
    client, _ = ctx
    h = await headers(client, "admin@gss-ikeja.ng", "admin123")
    res = (await client.post("/api/import/students", headers=h,
           files={"file": ("s.csv", CSV, "text/csv")})).json()
    assert res["created"] == 2
    assert res["skipped"] == 1
    assert res["errors"] == 2
    assert res["classes_created"] == 1  # SS3
    assert res["arms_created"] == 1     # C
    reasons = {r["status"] for r in res["results"]}
    assert {"created", "skipped", "error"} <= reasons


async def test_import_template_downloads(ctx):
    client, _ = ctx
    h = await headers(client, "admin@gss-ikeja.ng", "admin123")
    r = await client.get("/api/import/students/template", headers=h)
    assert r.status_code == 200
    assert "admission_number" in r.content.decode("utf-8-sig")


async def test_xlsx_import(ctx):
    client, _ = ctx
    import openpyxl
    h = await headers(client, "admin@gss-ikeja.ng", "admin123")
    wb = openpyxl.Workbook(); ws = wb.active
    ws.append(["admission_number", "first_name", "last_name", "gender", "class", "arm"])
    ws.append(["GSS/25/301", "Aisha", "Bello", "female", "JSS1", "A"])
    bio = io.BytesIO(); wb.save(bio); bio.seek(0)
    res = (await client.post("/api/import/students", headers=h, files={"file": (
        "s.xlsx", bio.read(),
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")})).json()
    assert res["created"] == 1


XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


async def _send(client, h, rows, *, dry=False, create=False, name="list.xlsx"):
    import openpyxl
    wb = openpyxl.Workbook()
    for r in rows:
        wb.active.append(r)
    bio = io.BytesIO()
    wb.save(bio)
    return await client.post(
        f"/api/import/students?dry_run={dry}&auto_create_classes={create}",
        headers=h, files={"file": (name, bio.getvalue(), XLSX)})


async def test_a_schools_own_list_is_understood(ctx):
    """Their headings, Excel dates and spacing of class names, as they come."""
    from datetime import date, datetime
    from sqlalchemy import select
    from app.models.academics import SchoolClass
    from app.models.student import Student
    client, ids = ctx
    h = await headers(client, "admin@gss-ikeja.ng", "admin123")
    r = await _send(client, h, [
        ["Adm. No", "Surname", "First Name", "Sex", "Class", "Arm", "DOB"],
        [401, "Bello", "Aisha", "F", "JSS 1", "a", datetime(2014, 5, 14)],
        ["GSS/402", "Okafor", "Emeka", "Male", "jss1 A", None, "14/05/2014"],
        ["GSS/403", "Yusuf", "Halima", "female", "JSS1", "A", "sometime"]])
    body = r.json()
    assert r.status_code == 200 and body["created"] == 3, body
    assert body["classes_created"] == body["arms_created"] == 0
    assert "sometime" in body["results"][2]["reason"]
    async with ids["session_factory"]() as db:
        got = {s.admission_number: s for s in (await db.execute(select(Student).where(
            Student.last_name.in_(["Bello", "Okafor", "Yusuf"])))).scalars()}
        assert got["401"].date_of_birth == got["GSS/402"].date_of_birth == date(2014, 5, 14)
        assert got["GSS/403"].date_of_birth is None
        assert {s.current_arm_id for s in got.values()} == {ids["arm_id"]}
        assert len((await db.execute(select(SchoolClass))).scalars().all()) == 1


async def test_unknown_class_is_a_problem_unless_asked_to_create_it(ctx):
    client, _ = ctx
    h = await headers(client, "admin@gss-ikeja.ng", "admin123")
    rows = [["Admission number", "First name", "Last name", "Gender", "Class"],
            ["N/1", "Ada", "Obi", "Female", "Primary 3"]]
    first = (await _send(client, h, rows)).json()
    assert first["errors"] == 1 and "Primary 3" in first["results"][0]["reason"]
    second = (await _send(client, h, rows, create=True)).json()
    assert second["created"] == 1 and second["classes_created"] == 1


async def test_the_template_is_empty_and_imports_once_filled(ctx):
    import openpyxl
    client, _ = ctx
    h = await headers(client, "admin@gss-ikeja.ng", "admin123")
    r = await client.get("/api/import/students/template?format=xlsx", headers=h)
    empty = await client.post("/api/import/students", headers=h,
                              files={"file": ("t.xlsx", r.content, XLSX)})
    assert empty.status_code == 400          # no example pupil sneaks in
    wb = openpyxl.load_workbook(io.BytesIO(r.content))
    for i, v in enumerate(("FAD/26/001", "Aisha", "Bello", "", "Female", "JSS1", "A"), 1):
        wb["Students"].cell(row=2, column=i, value=v)
    wb.active = 1                            # saved while looking at the help sheet
    bio = io.BytesIO()
    wb.save(bio)
    done = (await client.post("/api/import/students?auto_create_classes=false", headers=h,
                              files={"file": ("t.xlsx", bio.getvalue(), XLSX)})).json()
    assert done["created"] == 1 and done["total_rows"] == 1


async def test_unusable_files_get_a_clear_answer(ctx):
    client, _ = ctx
    h = await headers(client, "admin@gss-ikeja.ng", "admin123")
    for name, data in (("a.xlsx", b"not a workbook"), ("a.pdf", b"%PDF"),
                       ("a.csv", b"Aisha,Bello\nEmeka,Okafor\n")):
        r = await client.post("/api/import/students", headers=h, files={"file": (name, data)})
        assert r.status_code == 400 and len(r.json()["detail"]) > 20
    th = await headers(client, "teacher@gss-ikeja.ng", "teach123")
    r = await client.post("/api/import/students", headers=th, files={"file": ("s.csv", CSV)})
    assert r.status_code == 403


async def test_a_large_school_imports_in_one_go(ctx):
    client, _ = ctx
    h = await headers(client, "admin@gss-ikeja.ng", "admin123")
    rows = [["Admission number", "First name", "Last name", "Gender", "Class"]]
    rows += [[f"L/{i}", "Pupil", str(i), "Male", "JSS1"] for i in range(800)]
    assert (await _send(client, h, rows)).json()["created"] == 800
    again = (await _send(client, h, rows)).json()      # sent twice by mistake
    assert again["created"] == 0 and again["skipped"] == 800
