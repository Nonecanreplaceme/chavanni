"""Inbox review queue routes (issue #212)."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import JSONResponse

from chavanni.core.change_sets import ChangeSetValidationError
from chavanni.core.ingest.models import IngestionError
from chavanni.core.ingest.pipeline.common import (
    pan_confirmation_required,
    pan_required_message,
)
from chavanni.core.ledger.corporate_actions import (
    CorporateActionConflict,
    CorporateActionError,
    CorporateActionNotFound,
)
from chavanni.core.log_redaction import redact_text
from chavanni.core.review_queue import (
    ReviewConflictError,
    ReviewItemNotFoundError,
    ReviewQueueError,
    approve_review_item,
    get_review_item,
    list_review_items,
    preview_review_item,
    reject_review_item,
    reopen_review_item,
    undo_review_item,
)
from chavanni.core.secrets import mask_pran
from chavanni.web.auth import require_full_session
from chavanni.web.presenters import _s
from chavanni.web.routes.common import (
    DataContextDep,
    DbDep,
    get_config,
    schedule_price_refresh_if_needed,
)
from chavanni.web.schemas import (
    ReviewApproveRequest,
    ReviewChangeSetPreviewDto,
    ReviewItemDetailDto,
    ReviewItemListResponse,
    ReviewPreviewRequest,
    ReviewPreviewResponse,
    ReviewRejectRequest,
    ReviewStatementDiffEventDto,
    ReviewStatementPreviewDto,
    ReviewStatementUnconfirmedAccountDto,
)

router = APIRouter()


def _data_mode_gen(ctx: DataContextDep) -> str:
    return f"{ctx.mode}:{ctx.generation}"


@router.get("/api/review-items", response_model=ReviewItemListResponse, tags=["review"])
def api_list_review_items(
    request: Request,
    conn: DbDep,
    state: str = Query(default="all"),
) -> ReviewItemListResponse:
    cfg = get_config(request)
    require_full_session(request, conn, cfg)
    try:
        data = list_review_items(conn, state=state)
    except ReviewQueueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return ReviewItemListResponse(**data)


@router.get("/api/review-items/{item_id}", response_model=ReviewItemDetailDto, tags=["review"])
def api_get_review_item(
    item_id: int,
    request: Request,
    conn: DbDep,
) -> ReviewItemDetailDto:
    cfg = get_config(request)
    require_full_session(request, conn, cfg)
    try:
        data = get_review_item(conn, item_id)
    except ReviewItemNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return ReviewItemDetailDto(**data)


@router.post(
    "/api/review-items/{item_id}/preview",
    response_model=ReviewPreviewResponse,
    tags=["review"],
)
def api_preview_review_item(
    item_id: int,
    body: ReviewPreviewRequest,
    request: Request,
    conn: DbDep,
    ctx: DataContextDep,
) -> ReviewPreviewResponse:
    cfg = get_config(request)
    require_full_session(request, conn, cfg)
    try:
        res = preview_review_item(
            conn,
            cfg,
            item_id,
            owner_choices=body.owner_choices,
            data_mode_generation=_data_mode_gen(ctx),
        )
    except ReviewItemNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except (ReviewQueueError, IngestionError, ChangeSetValidationError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    stmt_dto: ReviewStatementPreviewDto | None = None
    cs_dto: ReviewChangeSetPreviewDto | None = None
    if res["kind"] == "statement" and res.get("statement_preview") is not None:
        prev = res["statement_preview"]
        stmt_dto = ReviewStatementPreviewDto(
            file_sha256=prev.file_sha256,
            filename=prev.filename,
            source_kind=prev.source_kind,
            parser_version=prev.parser_version,
            already_imported=prev.already_imported,
            existing_import_id=prev.existing_import_id,
            transcribed_by_agent=bool(res.get("transcribed_by_agent", True)),
            out_of_scope_pan=bool(res.get("out_of_scope_pan", False)),
            new_count=prev.new_count,
            duplicate_count=prev.duplicate_count,
            conflict_count=prev.conflict_count,
            skipped_before_count=prev.skipped_before_count,
            snapshot_count=len(prev.snapshots),
            unconfirmed_accounts=[
                ReviewStatementUnconfirmedAccountDto(
                    account_key=u.account_key,
                    institution=u.institution,
                    external_id=mask_pran(u.external_id) if u.kind == "nps" else u.external_id,
                    kind=u.kind,
                    detected_pan=u.detected_pan,
                    existing_pan=u.existing_pan,
                    holding_pattern=u.holding_pattern,
                    needs_confirmation=u.needs_confirmation,
                    is_secondary_joint_copy=u.is_secondary_joint_copy,
                    pan_required=pan_confirmation_required(u),
                    pan_required_message=(
                        pan_required_message(u) if pan_confirmation_required(u) else None
                    ),
                    confirmed_pan=u.confirmed_pan,
                    owner_conflict=u.owner_conflict is not None,
                    owner_choice_required=u.owner_choice_required,
                )
                for u in prev.unconfirmed_accounts
            ],
            diff_events=[
                ReviewStatementDiffEventDto(
                    row_index=d.row_index,
                    conflicting_event_id=d.conflicting_event_id,
                    skipped_before=d.skipped_before,
                    status=d.status,
                    reason=redact_text(d.reason),
                    account_key=d.account_key,
                    account_label=d.account_label,
                    instrument_name=d.instrument_name,
                    isin=d.isin,
                    event_type=d.event_type,
                    trade_date=d.trade_date.isoformat(),
                    quantity=f"{d.quantity:.4f}",
                    price=_s(d.price) or "0.00",
                    amount=_s(d.amount) or "0.00",
                    fees=_s(d.fees) or "0.00",
                )
                for d in prev.diff_events
            ],
            warnings=list(prev.warnings),
        )
    elif res.get("change_set_preview") is not None:
        cs_dto = ReviewChangeSetPreviewDto(**res["change_set_preview"])

    return ReviewPreviewResponse(
        item_id=item_id,
        kind=res["kind"],
        state=res["state"],
        preview_revision=res["preview_revision"],
        owner_choices=res["owner_choices"],
        selected_option_id=res.get("selected_option_id"),
        statement_preview=stmt_dto,
        change_set_preview=cs_dto,
    )


@router.post(
    "/api/review-items/{item_id}/approve",
    response_model=ReviewItemDetailDto,
    tags=["review"],
)
def api_approve_review_item(
    item_id: int,
    body: ReviewApproveRequest,
    request: Request,
    conn: DbDep,
    ctx: DataContextDep,
):
    cfg = get_config(request)
    require_full_session(request, conn, cfg)
    try:
        data = approve_review_item(
            conn,
            cfg,
            item_id,
            preview_revision=body.preview_revision,
            owner_choices=body.owner_choices,
            data_mode_generation=_data_mode_gen(ctx),
        )
    except ReviewItemNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ReviewConflictError as exc:
        return JSONResponse(
            status_code=409,
            content={"detail": str(exc), "code": exc.code},
        )
    except (
        ReviewQueueError,
        IngestionError,
        ChangeSetValidationError,
        CorporateActionError,
        CorporateActionNotFound,
        CorporateActionConflict,
    ) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    schedule_price_refresh_if_needed(cfg, conn)
    return ReviewItemDetailDto(**data)


@router.post(
    "/api/review-items/{item_id}/reject",
    response_model=ReviewItemDetailDto,
    tags=["review"],
)
def api_reject_review_item(
    item_id: int,
    body: ReviewRejectRequest,
    request: Request,
    conn: DbDep,
) -> ReviewItemDetailDto:
    cfg = get_config(request)
    require_full_session(request, conn, cfg)
    try:
        data = reject_review_item(conn, item_id, reason=body.reason)
    except ReviewItemNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ReviewConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return ReviewItemDetailDto(**data)


@router.post(
    "/api/review-items/{item_id}/reopen",
    response_model=ReviewItemDetailDto,
    tags=["review"],
)
def api_reopen_review_item(
    item_id: int,
    request: Request,
    conn: DbDep,
) -> ReviewItemDetailDto:
    cfg = get_config(request)
    require_full_session(request, conn, cfg)
    try:
        data = reopen_review_item(conn, item_id)
    except ReviewItemNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ReviewConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return ReviewItemDetailDto(**data)


@router.post(
    "/api/review-items/{item_id}/undo",
    response_model=ReviewItemDetailDto,
    tags=["review"],
)
def api_undo_review_item(
    item_id: int,
    request: Request,
    conn: DbDep,
) -> ReviewItemDetailDto:
    cfg = get_config(request)
    require_full_session(request, conn, cfg)
    try:
        data = undo_review_item(conn, item_id)
    except ReviewItemNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ReviewConflictError as exc:
        return JSONResponse(
            status_code=409,
            content={"detail": str(exc), "code": exc.code},
        )
    schedule_price_refresh_if_needed(cfg, conn)
    return ReviewItemDetailDto(**data)
