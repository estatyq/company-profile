"""Threaded background job runner with SQLite WAL progress persistence and cooperative cancellation."""

from __future__ import annotations

import threading
from pathlib import Path
from typing import Any

from .db import LeadgenDB
from .outreach import run_email_campaign, validate_email_mx
from .scrapers import (
    scrape_google_maps,
    scrape_hotfrog,
    scrape_realtors_ua,
    scrape_ua_region_kved,
)
from .signals import audit_website

SCRAPE_SOURCES: frozenset[str] = frozenset(
    {"google_maps", "realtors_ua", "ua_region_kved", "hotfrog"}
)
BATCH_ACTIONS: frozenset[str] = frozenset(
    {"audit_sites", "validate_mx", "rescore_all", "email_campaign"}
)


class JobRunner:
    """Manages daemon threads & stop events for scrape and batch jobs."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._stop_events: dict[tuple[str, int], threading.Event] = {}
        self._threads: dict[tuple[str, int], threading.Thread] = {}

    @staticmethod
    def _key(db_path: Path, job_id: int) -> tuple[str, int]:
        return (str(Path(db_path).resolve()), int(job_id))

    def start_scrape_job(
        self,
        db_path: Path,
        source: str,
        params: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        src = (source or "").strip().lower()
        if src not in SCRAPE_SOURCES:
            raise ValueError(
                f"Unsupported scrape source '{source}'. Expected one of: {', '.join(sorted(SCRAPE_SOURCES))}"
            )
        clean_params = dict(params or {})
        db = LeadgenDB(db_path)
        limit = max(1, min(int(clean_params.get("limit") or 50), 500))
        job = db.create_job(
            job_type="scrape",
            source=src,
            params=clean_params,
            total_expected=limit,
        )
        self._spawn(db_path, job["id"], self._run_scrape, src, clean_params)
        return job

    def start_batch_job(
        self,
        db_path: Path,
        action: str,
        params: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        act = (action or "").strip().lower()
        if act not in BATCH_ACTIONS:
            raise ValueError(
                f"Unsupported batch action '{action}'. Expected one of: {', '.join(sorted(BATCH_ACTIONS))}"
            )
        clean_params = dict(params or {})
        db = LeadgenDB(db_path)
        job = db.create_job(
            job_type="batch",
            source=act,
            params=clean_params,
            total_expected=int(clean_params.get("limit") or 100),
        )
        self._spawn(db_path, job["id"], self._run_batch, act, clean_params)
        return job

    def cancel_job(self, db_path: Path, job_id: int) -> dict[str, Any] | None:
        key = self._key(db_path, job_id)
        with self._lock:
            ev = self._stop_events.get(key)
            if ev is not None:
                ev.set()
        db = LeadgenDB(db_path)
        job = db.get_job(job_id)
        if not job:
            return None
        if job["status"] in ("queued", "running"):
            return db.update_job(
                job_id,
                status="cancelled",
                progress_message="Cancelled by operator",
                append_log="Cancellation requested by operator",
                finished=True,
            )
        return job

    def _spawn(
        self,
        db_path: Path,
        job_id: int,
        worker_fn,
        kind: str,
        params: dict[str, Any],
    ) -> None:
        key = self._key(db_path, job_id)
        stop_ev = threading.Event()
        thread = threading.Thread(
            target=worker_fn,
            args=(Path(db_path), int(job_id), kind, params, stop_ev),
            daemon=True,
            name=f"leadgen-job-{job_id}-{kind}",
        )
        with self._lock:
            self._stop_events[key] = stop_ev
            self._threads[key] = thread
        thread.start()

    def _cleanup(self, db_path: Path, job_id: int) -> None:
        key = self._key(db_path, job_id)
        with self._lock:
            self._stop_events.pop(key, None)
            self._threads.pop(key, None)

    def _run_scrape(
        self,
        db_path: Path,
        job_id: int,
        source: str,
        params: dict[str, Any],
        stop_event: threading.Event,
    ) -> None:
        db = LeadgenDB(db_path)

        def log_cb(msg: str) -> None:
            db.update_job(job_id, progress_message=msg, append_log=msg)

        try:
            db.update_job(
                job_id,
                status="running",
                started=True,
                progress_message=f"Starting {source}...",
                append_log=f"Job #{job_id} started ({source})",
            )
            settings = db.get_internal_settings()
            brand_name = settings["brand_name"]

            if source == "google_maps":
                items = scrape_google_maps(
                    params,
                    api_key=settings["google_places_api_key"],
                    stop_event=stop_event,
                    log_cb=log_cb,
                )
            elif source == "realtors_ua":
                items = scrape_realtors_ua(
                    params,
                    stop_event=stop_event,
                    log_cb=log_cb,
                )
            elif source == "ua_region_kved":
                items = scrape_ua_region_kved(
                    params,
                    stop_event=stop_event,
                    log_cb=log_cb,
                )
            elif source == "hotfrog":
                items = scrape_hotfrog(
                    params,
                    stop_event=stop_event,
                    log_cb=log_cb,
                )
            else:
                items = []

            scanned = 0
            created = 0
            duplicates = 0
            dnc_skipped = 0
            errors = 0

            for raw_item, audit_res in items:
                if stop_event.is_set():
                    break
                scanned += 1
                try:
                    _, outcome = db.add_prospect(
                        raw_item, brand_name=brand_name, audit_result=audit_res
                    )
                    if outcome == "created":
                        created += 1
                    elif outcome == "duplicate":
                        duplicates += 1
                    elif outcome == "dnc":
                        dnc_skipped += 1
                    else:
                        errors += 1
                except Exception:  # noqa: BLE001
                    errors += 1

                if scanned % 5 == 0 or scanned == len(items):
                    db.update_job(
                        job_id,
                        scanned=scanned,
                        created=created,
                        duplicates=duplicates,
                        dnc_skipped=dnc_skipped,
                        errors=errors,
                        progress_message=f"Saved {created} new ({duplicates} dup, {dnc_skipped} DNC)",
                    )

            final_status = "cancelled" if stop_event.is_set() else "completed"
            summary_msg = (
                f"Done: scanned={scanned}, created={created}, dup={duplicates}, dnc={dnc_skipped}, errors={errors}"
            )
            db.update_job(
                job_id,
                status=final_status,
                scanned=scanned,
                created=created,
                duplicates=duplicates,
                dnc_skipped=dnc_skipped,
                errors=errors,
                progress_message=summary_msg,
                append_log=summary_msg,
                result={
                    "scanned": scanned,
                    "created": created,
                    "duplicates": duplicates,
                    "dnc_skipped": dnc_skipped,
                    "errors": errors,
                },
                finished=True,
            )
        except Exception as exc:  # noqa: BLE001
            db.update_job(
                job_id,
                status="failed",
                error=str(exc),
                progress_message=f"Failed: {exc}",
                append_log=f"ERROR: {exc}",
                finished=True,
            )
        finally:
            self._cleanup(db_path, job_id)

    def _run_batch(
        self,
        db_path: Path,
        job_id: int,
        action: str,
        params: dict[str, Any],
        stop_event: threading.Event,
    ) -> None:
        db = LeadgenDB(db_path)

        def log_cb(msg: str) -> None:
            db.update_job(job_id, progress_message=msg, append_log=msg)

        try:
            db.update_job(
                job_id,
                status="running",
                started=True,
                progress_message=f"Starting batch {action}...",
                append_log=f"Batch #{job_id} started ({action})",
            )

            if action == "email_campaign":
                def prog_cb(st: dict[str, int]) -> None:
                    db.update_job(
                        job_id,
                        scanned=st["scanned"],
                        created=st["created"],
                        duplicates=st["duplicates"],
                        dnc_skipped=st["dnc_skipped"],
                        errors=st["errors"],
                    )

                res = run_email_campaign(
                    db,
                    params,
                    stop_event=stop_event,
                    log_cb=log_cb,
                    progress_cb=prog_cb,
                )
                final_status = "cancelled" if stop_event.is_set() else "completed"
                db.update_job(
                    job_id,
                    status=final_status,
                    scanned=res.get("scanned", 0),
                    created=res.get("created", 0),
                    duplicates=res.get("duplicates", 0),
                    dnc_skipped=res.get("dnc_skipped", 0),
                    errors=res.get("errors", 0),
                    progress_message=f"Email campaign done (processed={res.get('created', 0)}, dry_run={res.get('dry_run')})",
                    result=res,
                    finished=True,
                )
                return

            limit = max(1, min(int(params.get("limit") or 100), 1000))
            prospects, _ = db.list_prospects(
                market=str(params.get("market") or ""),
                source=str(params.get("source") or ""),
                status=str(params.get("status") or ""),
                offer_track=str(params.get("offer_track") or ""),
                limit=limit,
            )

            scanned = 0
            updated = 0
            errors = 0
            mx_cache: dict[str, dict[str, Any]] = {}

            for p in prospects:
                if stop_event.is_set():
                    break
                if p["status"] == "dnc":
                    continue
                scanned += 1
                try:
                    if action == "audit_sites":
                        if not p["website"]:
                            continue
                        audit_res = audit_website(p["website"], timeout=6.0)
                        db.update_prospect(p["id"], {}, audit_result=audit_res)
                        updated += 1
                    elif action == "validate_mx":
                        email = (p.get("email") or "").strip().lower()
                        if not email:
                            continue
                        if not params.get("recheck") and p.get("email_mx_status") in ("valid", "invalid"):
                            continue
                        dom = email.split("@", 1)[1] if "@" in email else ""
                        if dom and dom in mx_cache:
                            mx_res = mx_cache[dom]
                        else:
                            mx_res = validate_email_mx(email)
                            if dom:
                                mx_cache[dom] = mx_res
                        db.update_prospect(
                            p["id"],
                            {
                                "email_mx_status": mx_res["status"],
                                "email_mx_detail": mx_res["detail"],
                            },
                        )
                        updated += 1
                    elif action == "rescore_all":
                        db.update_prospect(p["id"], {"recompute_signals": True})
                        updated += 1
                except Exception as exc:  # noqa: BLE001
                    errors += 1
                    log_cb(f"Error on prospect #{p['id']}: {exc}")

                if scanned % 10 == 0 or scanned == len(prospects):
                    db.update_job(
                        job_id,
                        scanned=scanned,
                        created=updated,
                        errors=errors,
                        progress_message=f"{action}: scanned={scanned}, updated={updated}, errors={errors}",
                    )

            final_status = "cancelled" if stop_event.is_set() else "completed"
            msg = f"{action} finished: scanned={scanned}, updated={updated}, errors={errors}"
            db.update_job(
                job_id,
                status=final_status,
                scanned=scanned,
                created=updated,
                errors=errors,
                progress_message=msg,
                append_log=msg,
                result={"scanned": scanned, "updated": updated, "errors": errors},
                finished=True,
            )
        except Exception as exc:  # noqa: BLE001
            db.update_job(
                job_id,
                status="failed",
                error=str(exc),
                progress_message=f"Batch failed: {exc}",
                append_log=f"ERROR: {exc}",
                finished=True,
            )
        finally:
            self._cleanup(db_path, job_id)


DEFAULT_JOB_RUNNER = JobRunner()
