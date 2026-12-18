"""Flask Blueprint for the Unified xCombine Leadgen & Outreach Hub (/api/admin/leadgen/*)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Callable

from flask import Blueprint, Flask, Response, jsonify, request

from .db import LeadgenDB
from .importer import (
    export_prospects,
    import_records_into_db,
    import_workspace_preset,
    parse_import_payload,
)
from .jobs import DEFAULT_JOB_RUNNER, JobRunner
from .outreach import preview_outreach, send_outreach
from .signals import audit_website


def _parse_bool(value: Any, default: bool = False) -> bool:
    if value is None:
        return default
    if isinstance(value, bool):
        return value
    return str(value).strip().lower() in ("1", "true", "yes", "on")


def _parse_int(value: Any, default: int, *, low: int | None = None, high: int | None = None) -> int:
    try:
        num = int(value)
    except (TypeError, ValueError):
        num = default
    if low is not None:
        num = max(low, num)
    if high is not None:
        num = min(high, num)
    return num


def create_leadgen_blueprint(
    *,
    admin_required: Callable,
    get_data_dir: Callable[[], Path],
    workspace_root: Path | None = None,
    job_runner: JobRunner | None = None,
) -> Blueprint:
    """Create the /api/admin/leadgen Blueprint bound to dynamic get_data_dir()."""
    bp = Blueprint("leadgen", __name__, url_prefix="/api/admin/leadgen")
    runner = job_runner or DEFAULT_JOB_RUNNER
    ws_root = workspace_root or Path(__file__).resolve().parent.parent.parent

    def _db_path() -> Path:
        return Path(get_data_dir()) / "leadgen.db"

    def _db() -> LeadgenDB:
        return LeadgenDB(_db_path())

    # ---------------- Summary ----------------

    @bp.get("/summary")
    @admin_required
    def leadgen_summary():
        data = _db().summary()
        return jsonify({"ok": True, **data})

    # ---------------- Prospects CRUD ----------------

    @bp.get("/prospects")
    @admin_required
    def list_prospects_route():
        min_pain_raw = request.args.get("min_pain", "").strip()
        min_pain = _parse_int(min_pain_raw, 0, low=0, high=100) if min_pain_raw else None
        limit = _parse_int(request.args.get("limit", "50"), 50, low=1, high=500)
        offset = _parse_int(request.args.get("offset", "0"), 0, low=0)

        items, total = _db().list_prospects(
            q=request.args.get("q", ""),
            source=request.args.get("source", ""),
            market=request.args.get("market", ""),
            status=request.args.get("status", ""),
            offer_track=request.args.get("offer_track", ""),
            site_status=request.args.get("site_status", ""),
            min_pain=min_pain,
            sort=request.args.get("sort", "pain_desc"),
            limit=limit,
            offset=offset,
        )
        return jsonify(
            {
                "ok": True,
                "items": items,
                "total": total,
                "limit": limit,
                "offset": offset,
            }
        )

    @bp.post("/prospects")
    @admin_required
    def create_prospect_route():
        payload = request.get_json(silent=True)
        if not isinstance(payload, dict):
            return jsonify({"ok": False, "error": "Invalid JSON body"}), 400
        try:
            item, outcome = _db().add_prospect(payload)
        except ValueError as exc:
            return jsonify({"ok": False, "error": str(exc)}), 422

        if outcome == "dnc":
            return (
                jsonify(
                    {
                        "ok": False,
                        "outcome": "dnc",
                        "error": "Контакт находится в списке DNC (черном списке).",
                    }
                ),
                409,
            )
        if outcome == "rejected_rf_or_invalid":
            return (
                jsonify(
                    {
                        "ok": False,
                        "outcome": outcome,
                        "error": "Некорректный или запрещённый (+7 РФ) номер телефона для UA-трека.",
                    }
                ),
                422,
            )
        status_code = 201 if outcome == "created" else 200
        return jsonify({"ok": True, "item": item, "outcome": outcome}), status_code

    @bp.get("/prospects/<int:pid>")
    @admin_required
    def get_prospect_route(pid: int):
        db = _db()
        item = db.get_prospect(pid)
        if not item:
            return jsonify({"ok": False, "error": "Prospect not found"}), 404
        logs = db.list_outreach_logs(pid)
        return jsonify({"ok": True, "item": item, "logs": logs})

    @bp.patch("/prospects/<int:pid>")
    @admin_required
    def patch_prospect_route(pid: int):
        payload = request.get_json(silent=True)
        if not isinstance(payload, dict):
            return jsonify({"ok": False, "error": "Invalid JSON body"}), 400
        try:
            item = _db().update_prospect(pid, payload)
        except ValueError as exc:
            return jsonify({"ok": False, "error": str(exc)}), 422
        if not item:
            return jsonify({"ok": False, "error": "Prospect not found"}), 404
        return jsonify({"ok": True, "item": item})

    @bp.delete("/prospects/<int:pid>")
    @admin_required
    def delete_prospect_route(pid: int):
        deleted = _db().delete_prospect(pid)
        if not deleted:
            return jsonify({"ok": False, "error": "Prospect not found"}), 404
        return jsonify({"ok": True})

    # ---------------- Prospect Actions (Audit, DNC, Outreach) ----------------

    @bp.post("/prospects/<int:pid>/audit")
    @admin_required
    def audit_prospect_route(pid: int):
        db = _db()
        item = db.get_prospect(pid)
        if not item:
            return jsonify({"ok": False, "error": "Prospect not found"}), 404

        payload = request.get_json(silent=True) or {}
        target_url = str(
            payload.get("website") or payload.get("url") or item.get("website") or ""
        ).strip()
        audit_res = audit_website(target_url, timeout=6.0)
        if audit_res.get("ssrf_blocked"):
            return (
                jsonify(
                    {
                        "ok": False,
                        "error": audit_res.get("error") or "URL blocked by SSRF policy",
                        "audit": audit_res,
                        "item": item,
                    }
                ),
                400,
            )

        extra_updates: dict[str, Any] = {}
        if payload.get("website") or payload.get("url"):
            extra_updates["website"] = target_url
        updated = db.update_prospect(pid, extra_updates, audit_result=audit_res)
        return jsonify({"ok": True, "item": updated, "audit": audit_res})

    @bp.post("/prospects/<int:pid>/dnc")
    @admin_required
    def mark_prospect_dnc_route(pid: int):
        payload = request.get_json(silent=True) or {}
        reason = str(payload.get("reason") or "Marked DNC from admin").strip()
        item = _db().mark_prospect_dnc(pid, reason=reason)
        if not item:
            return jsonify({"ok": False, "error": "Prospect not found"}), 404
        return jsonify({"ok": True, "item": item})

    @bp.post("/prospects/<int:pid>/outreach/preview")
    @admin_required
    def preview_outreach_route(pid: int):
        db = _db()
        item = db.get_prospect(pid)
        if not item:
            return jsonify({"ok": False, "error": "Prospect not found"}), 404
        payload = request.get_json(silent=True) or {}
        channel = str(payload.get("channel") or "whatsapp").strip().lower()
        tpl_raw = payload.get("template_id")
        try:
            template_id = int(tpl_raw) if tpl_raw not in (None, "") else None
        except (TypeError, ValueError):
            return jsonify({"ok": False, "error": "Invalid template_id"}), 422
        subject = payload.get("subject") if "subject" in payload else None
        body = payload.get("body") if "body" in payload else None
        try:
            res = preview_outreach(
                db,
                item,
                channel=channel,
                template_id=template_id,
                subject=subject,
                body=body,
            )
        except ValueError as exc:
            return jsonify({"ok": False, "error": str(exc)}), 422
        return jsonify(
            {
                "ok": True,
                "channel": res["channel"],
                "template_id": res["template_id"],
                "recipient": res["recipient"],
                "subject": res["subject"],
                "body": res["body"],
                "wa_url": res["wa_url"],
                "tg_url": res["tg_url"],
                "preflight": res["preflight"],
            }
        )

    @bp.post("/prospects/<int:pid>/outreach/send")
    @admin_required
    def send_outreach_route(pid: int):
        db = _db()
        item = db.get_prospect(pid)
        if not item:
            return jsonify({"ok": False, "error": "Prospect not found"}), 404
        payload = request.get_json(silent=True) or {}
        channel = str(payload.get("channel") or "whatsapp").strip().lower()
        tpl_raw = payload.get("template_id")
        try:
            template_id = int(tpl_raw) if tpl_raw not in (None, "") else None
        except (TypeError, ValueError):
            return jsonify({"ok": False, "error": "Invalid template_id"}), 422
        subject = payload.get("subject") if "subject" in payload else None
        body = payload.get("body") if "body" in payload else None
        dry_run = _parse_bool(payload.get("dry_run"), False)

        try:
            res = send_outreach(
                db,
                item,
                channel=channel,
                template_id=template_id,
                subject=subject,
                body=body,
                dry_run=dry_run,
            )
        except PermissionError as exc:
            return jsonify({"ok": False, "error": str(exc)}), 403
        except ValueError as exc:
            return jsonify({"ok": False, "error": str(exc)}), 422
        except RuntimeError as exc:
            return jsonify({"ok": False, "error": str(exc)}), 400

        return jsonify(
            {
                "ok": True,
                "log": res["log"],
                "wa_url": res["wa_url"],
                "tg_url": res["tg_url"],
                "item": res["item"],
                "preflight": res["preflight"],
            }
        )

    # ---------------- Background Scrape & Batch Jobs ----------------

    @bp.post("/jobs/scrape")
    @admin_required
    def start_scrape_job_route():
        payload = request.get_json(silent=True)
        if not isinstance(payload, dict):
            return jsonify({"ok": False, "error": "Invalid JSON body"}), 400
        source = str(payload.get("source") or "").strip().lower()
        params = payload.get("params") if isinstance(payload.get("params"), dict) else {}
        try:
            job = runner.start_scrape_job(_db_path(), source, params)
        except ValueError as exc:
            return jsonify({"ok": False, "error": str(exc)}), 422
        return jsonify({"ok": True, "job": job}), 202

    @bp.post("/jobs/batch")
    @admin_required
    def start_batch_job_route():
        payload = request.get_json(silent=True)
        if not isinstance(payload, dict):
            return jsonify({"ok": False, "error": "Invalid JSON body"}), 400
        action = str(payload.get("action") or "").strip().lower()
        params = payload.get("params") if isinstance(payload.get("params"), dict) else {}
        try:
            job = runner.start_batch_job(_db_path(), action, params)
        except ValueError as exc:
            return jsonify({"ok": False, "error": str(exc)}), 422
        return jsonify({"ok": True, "job": job}), 202

    @bp.get("/jobs")
    @admin_required
    def list_jobs_route():
        limit = _parse_int(request.args.get("limit", "50"), 50, low=1, high=200)
        status = request.args.get("status", "")
        items = _db().list_jobs(limit=limit, status=status)
        return jsonify({"ok": True, "items": items})

    @bp.get("/jobs/<int:jid>")
    @admin_required
    def get_job_route(jid: int):
        job = _db().get_job(jid)
        if not job:
            return jsonify({"ok": False, "error": "Job not found"}), 404
        return jsonify({"ok": True, "job": job})

    @bp.post("/jobs/<int:jid>/cancel")
    @admin_required
    def cancel_job_route(jid: int):
        job = runner.cancel_job(_db_path(), jid)
        if not job:
            return jsonify({"ok": False, "error": "Job not found"}), 404
        return jsonify({"ok": True, "job": job})

    # ---------------- Import & Export ----------------

    @bp.post("/import")
    @admin_required
    def import_prospects_route():
        raw_text = ""
        filename = ""
        fmt = "auto"
        source_hint = "import"
        market = ""
        niche = ""
        audit_sites = False
        limit = 2000

        if request.files and "file" in request.files:
            uploaded = request.files["file"]
            filename = uploaded.filename or ""
            raw_bytes = uploaded.read()
            if not raw_bytes:
                return jsonify({"ok": False, "error": "Uploaded file is empty"}), 400
            if len(raw_bytes) > 10 * 1024 * 1024:
                return jsonify({"ok": False, "error": "File exceeds 10 MB limit"}), 413
            raw_text = raw_bytes.decode("utf-8-sig", errors="replace")
            fmt = str(request.form.get("format") or "auto")
            source_hint = str(request.form.get("source_hint") or "import")
            market = str(request.form.get("market") or "")
            niche = str(request.form.get("niche") or "")
            audit_sites = _parse_bool(request.form.get("audit_sites"), False)
            limit = _parse_int(request.form.get("limit", "2000"), 2000, low=1, high=5000)
        else:
            payload = request.get_json(silent=True)
            if not isinstance(payload, dict):
                return jsonify({"ok": False, "error": "Provide multipart 'file' or JSON 'text'"}), 400
            raw_text = str(payload.get("text") or "")
            if not raw_text.strip():
                return jsonify({"ok": False, "error": "Import text is empty"}), 400
            fmt = str(payload.get("format") or "auto")
            source_hint = str(payload.get("source_hint") or "import")
            market = str(payload.get("market") or "")
            niche = str(payload.get("niche") or "")
            audit_sites = _parse_bool(payload.get("audit_sites"), False)
            limit = _parse_int(payload.get("limit", 2000), 2000, low=1, high=5000)

        try:
            records = parse_import_payload(
                raw_text,
                fmt=fmt,
                filename=filename,
                source_hint=source_hint,
                default_market=market,
                default_niche=niche,
            )
            stats = import_records_into_db(
                _db(), records, limit=limit, audit_sites=audit_sites
            )
        except (ValueError, json.JSONDecodeError) as exc:
            return jsonify({"ok": False, "error": f"Failed to parse import payload: {exc}"}), 422

        return jsonify({"ok": True, "stats": stats})

    @bp.post("/import/workspace")
    @admin_required
    def import_workspace_route():
        payload = request.get_json(silent=True)
        if not isinstance(payload, dict):
            return jsonify({"ok": False, "error": "Invalid JSON body"}), 400
        preset = str(payload.get("preset") or "").strip()
        limit = _parse_int(payload.get("limit", 1000), 1000, low=1, high=5000)
        audit_sites = _parse_bool(payload.get("audit_sites"), False)
        try:
            stats = import_workspace_preset(
                _db(),
                preset,
                ws_root,
                limit=limit,
                audit_sites=audit_sites,
            )
        except ValueError as exc:
            return jsonify({"ok": False, "error": str(exc)}), 400
        except FileNotFoundError as exc:
            return jsonify({"ok": False, "error": str(exc)}), 404
        return jsonify({"ok": True, "stats": stats})

    @bp.get("/export.csv")
    @admin_required
    def export_csv_route():
        min_pain_raw = request.args.get("min_pain", "").strip()
        min_pain = _parse_int(min_pain_raw, 0, low=0, high=100) if min_pain_raw else None
        fmt = request.args.get("format", "standard")
        items, _ = _db().list_prospects(
            q=request.args.get("q", ""),
            source=request.args.get("source", ""),
            market=request.args.get("market", ""),
            status=request.args.get("status", ""),
            offer_track=request.args.get("offer_track", ""),
            site_status=request.args.get("site_status", ""),
            min_pain=min_pain,
            sort=request.args.get("sort", "pain_desc"),
            limit=2000,
            offset=0,
        )
        data, mimetype, filename = export_prospects(items, fmt=fmt)
        return Response(
            data,
            mimetype=mimetype,
            headers={
                "Content-Disposition": f'attachment; filename="{filename}"',
                "Cache-Control": "no-store",
            },
        )

    # ---------------- Templates CRUD ----------------

    @bp.get("/templates")
    @admin_required
    def list_templates_route():
        return jsonify({"ok": True, "items": _db().list_templates()})

    @bp.post("/templates")
    @admin_required
    def create_template_route():
        payload = request.get_json(silent=True)
        if not isinstance(payload, dict):
            return jsonify({"ok": False, "error": "Invalid JSON body"}), 400
        try:
            item = _db().create_template(payload)
        except ValueError as exc:
            return jsonify({"ok": False, "error": str(exc)}), 422
        return jsonify({"ok": True, "item": item}), 201

    @bp.put("/templates/<int:tid>")
    @admin_required
    def update_template_route(tid: int):
        payload = request.get_json(silent=True)
        if not isinstance(payload, dict):
            return jsonify({"ok": False, "error": "Invalid JSON body"}), 400
        try:
            item = _db().update_template(tid, payload)
        except ValueError as exc:
            return jsonify({"ok": False, "error": str(exc)}), 422
        if not item:
            return jsonify({"ok": False, "error": "Template not found"}), 404
        return jsonify({"ok": True, "item": item})

    @bp.delete("/templates/<int:tid>")
    @admin_required
    def delete_template_route(tid: int):
        deleted = _db().delete_template(tid)
        if not deleted:
            return jsonify({"ok": False, "error": "Template not found"}), 404
        return jsonify({"ok": True})

    # ---------------- DNC CRUD ----------------

    @bp.get("/dnc")
    @admin_required
    def list_dnc_route():
        return jsonify({"ok": True, "items": _db().list_dnc()})

    @bp.post("/dnc")
    @admin_required
    def create_dnc_route():
        payload = request.get_json(silent=True)
        if not isinstance(payload, dict):
            return jsonify({"ok": False, "error": "Invalid JSON body"}), 400
        kind = str(payload.get("kind") or "").strip().lower()
        value = str(payload.get("value") or "").strip()
        reason = str(payload.get("reason") or "").strip()
        # Infer kind automatically if omitted
        if not kind and value:
            if "@" in value and not value.startswith("@"):
                kind = "email"
            elif value.startswith("@") or ("." in value and not any(ch.isdigit() for ch in value[:4])):
                kind = "domain"
            else:
                kind = "phone"
        try:
            item = _db().add_dnc(kind, value, reason=reason)
        except ValueError as exc:
            return jsonify({"ok": False, "error": str(exc)}), 422
        return jsonify({"ok": True, "item": item}), 201

    @bp.delete("/dnc/<int:did>")
    @admin_required
    def delete_dnc_route(did: int):
        deleted = _db().delete_dnc(did)
        if not deleted:
            return jsonify({"ok": False, "error": "DNC entry not found"}), 404
        return jsonify({"ok": True})

    # ---------------- Settings ----------------

    @bp.get("/settings")
    @admin_required
    def get_settings_route():
        return jsonify({"ok": True, "settings": _db().get_public_settings()})

    @bp.put("/settings")
    @admin_required
    def update_settings_route():
        payload = request.get_json(silent=True)
        if not isinstance(payload, dict):
            return jsonify({"ok": False, "error": "Invalid JSON body"}), 400
        try:
            settings = _db().update_settings(payload)
        except ValueError as exc:
            return jsonify({"ok": False, "error": str(exc)}), 422
        return jsonify({"ok": True, "settings": settings})

    return bp


def register_leadgen(
    app: Flask,
    admin_required: Callable,
    get_data_dir: Callable[[], Path],
    *,
    workspace_root: Path | None = None,
    job_runner: JobRunner | None = None,
) -> Blueprint:
    """Register the Leadgen & Outreach Hub blueprint on the given Flask app."""
    bp = create_leadgen_blueprint(
        admin_required=admin_required,
        get_data_dir=get_data_dir,
        workspace_root=workspace_root,
        job_runner=job_runner,
    )
    app.register_blueprint(bp)
    return bp
