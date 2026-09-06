from fastapi import FastAPI, Request, Form, Depends
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from sqlalchemy.orm import Session
from datetime import datetime
import os

from database import get_db, Member, AccessLog
from gates_config import GATES
from config import WHATSAPP_ENABLED
from phone_utils import normalize_phone

TEMPLATES_DIR = os.path.join(os.path.dirname(__file__), "templates")
STATIC_DIR    = os.path.join(os.path.dirname(os.path.dirname(__file__)), "static")

templates = Jinja2Templates(directory=TEMPLATES_DIR)


def create_app() -> FastAPI:
    app = FastAPI(title="Gate Bot")
    app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")

    if WHATSAPP_ENABLED:
        from adapters.whatsapp_bot import router as whatsapp_router
        app.include_router(whatsapp_router)

    # ── Privacy policy (public, served via policy.example.com) ──
    @app.get("/privacy", response_class=HTMLResponse)
    async def privacy(request: Request):
        return templates.TemplateResponse("privacy.html", {"request": request})

    # ── Dashboard ────────────────────────────────────────────────
    @app.get("/", response_class=HTMLResponse)
    async def dashboard(request: Request, db: Session = Depends(get_db)):
        recent = db.query(AccessLog).order_by(AccessLog.timestamp.desc()).limit(20).all()
        members_count = db.query(Member).filter(Member.active == True).count()
        total_opens   = db.query(AccessLog).filter(AccessLog.success == True).count()
        return templates.TemplateResponse("dashboard.html", {
            "request": request, "recent": recent,
            "members_count": members_count, "total_opens": total_opens,
            "gates": GATES,
        })

    # ── Members list ─────────────────────────────────────────────
    @app.get("/members", response_class=HTMLResponse)
    async def members_list(request: Request, db: Session = Depends(get_db)):
        members = db.query(Member).order_by(Member.surname).all()
        return templates.TemplateResponse("members.html", {
            "request": request, "members": members, "gates": GATES,
        })

    # ── Add member ───────────────────────────────────────────────
    @app.get("/members/add", response_class=HTMLResponse)
    async def add_member_form(request: Request):
        return templates.TemplateResponse("member_form.html", {
            "request": request, "member": None, "gates": GATES, "error": None,
        })

    @app.post("/members/add")
    async def add_member(
        request:          Request,
        name:             str  = Form(...),
        surname:          str  = Form(...),
        phone:            str  = Form(...),
        telegram_id:      str  = Form(""),
        whatsapp_number:  str  = Form(""),
        selected_gates:   list[str] = Form([]),
        db:               Session = Depends(get_db),
    ):
        existing = db.query(Member).filter(Member.phone == phone).first()
        if existing:
            return templates.TemplateResponse("member_form.html", {
                "request": request, "member": None, "gates": GATES,
                "error": f"Numer telefonu {phone} już istnieje.",
            })
        m = Member(
            name            = name.strip(),
            surname         = surname.strip(),
            phone           = phone.strip(),
            telegram_id     = telegram_id.strip() or None,
            whatsapp_number = normalize_phone(whatsapp_number) or None,
            gates           = ",".join(selected_gates) if selected_gates else "gate_se",
            active          = True,
        )
        db.add(m)
        db.commit()
        return RedirectResponse("/members", status_code=303)

    # ── Edit member ──────────────────────────────────────────────
    @app.get("/members/{member_id}/edit", response_class=HTMLResponse)
    async def edit_member_form(member_id: int, request: Request, db: Session = Depends(get_db)):
        m = db.query(Member).filter(Member.id == member_id).first()
        if not m:
            return RedirectResponse("/members", status_code=303)
        return templates.TemplateResponse("member_form.html", {
            "request": request, "member": m, "gates": GATES, "error": None,
        })

    @app.post("/members/{member_id}/edit")
    async def edit_member(
        member_id:        int,
        request:          Request,
        name:             str  = Form(...),
        surname:          str  = Form(...),
        phone:            str  = Form(...),
        telegram_id:      str  = Form(""),
        whatsapp_number:  str  = Form(""),
        selected_gates:   list[str] = Form([]),
        active:           str  = Form("on"),
        db:               Session = Depends(get_db),
    ):
        m = db.query(Member).filter(Member.id == member_id).first()
        if not m:
            return RedirectResponse("/members", status_code=303)
        m.name            = name.strip()
        m.surname         = surname.strip()
        m.phone           = phone.strip()
        m.telegram_id     = telegram_id.strip() or None
        m.whatsapp_number = normalize_phone(whatsapp_number) or None
        m.gates           = ",".join(selected_gates) if selected_gates else "gate_se"
        m.active          = (active == "on")
        db.commit()
        return RedirectResponse("/members", status_code=303)

    # ── Deactivate member (reversible — revokes access, keeps record) ──
    @app.post("/members/{member_id}/delete")
    async def delete_member(member_id: int, db: Session = Depends(get_db)):
        m = db.query(Member).filter(Member.id == member_id).first()
        if m:
            m.active = False
            db.commit()
        return RedirectResponse("/members", status_code=303)

    # ── Remove member permanently (irreversible — access logs kept, ──
    # ── shown as "Nieznany" once the member record is gone) ───────
    @app.post("/members/{member_id}/remove")
    async def remove_member(member_id: int, db: Session = Depends(get_db)):
        m = db.query(Member).filter(Member.id == member_id).first()
        if m:
            db.query(AccessLog).filter(AccessLog.member_id == member_id).update({"member_id": None})
            db.delete(m)
            db.commit()
        return RedirectResponse("/members", status_code=303)

    # ── History ──────────────────────────────────────────────────
    @app.get("/history", response_class=HTMLResponse)
    async def history(
        request:  Request,
        page:     int = 1,
        gate_id:  str = "",
        db:       Session = Depends(get_db),
    ):
        PAGE_SIZE = 50
        q = db.query(AccessLog).order_by(AccessLog.timestamp.desc())
        if gate_id:
            q = q.filter(AccessLog.gate_id == gate_id)
        total  = q.count()
        logs   = q.offset((page - 1) * PAGE_SIZE).limit(PAGE_SIZE).all()
        pages  = (total + PAGE_SIZE - 1) // PAGE_SIZE
        return templates.TemplateResponse("history.html", {
            "request": request, "logs": logs, "page": page,
            "pages": pages, "gate_id": gate_id, "gates": GATES,
        })

    return app
