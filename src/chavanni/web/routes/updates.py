"""Whether a newer Chavanni is out, and how this copy is updated."""

from __future__ import annotations

from fastapi import APIRouter, Request

from chavanni import __version__
from chavanni.core.install_kind import (
    update_commands,
    update_download_url,
    update_guide_url,
    update_kind,
)
from chavanni.core.updates import BackgroundUpdateCheck, release_url_for_tag
from chavanni.web.auth import require_full_session
from chavanni.web.routes.common import RealDbDep, get_real_config
from chavanni.web.schemas import UpdateDto, UpdateStatusResponse

router = APIRouter()


@router.get("/api/update", response_model=UpdateStatusResponse, tags=["settings"])
def get_update_status(request: Request, conn: RealDbDep) -> UpdateStatusResponse:
    cfg = get_real_config(request)
    require_full_session(request, conn, cfg)
    checker: BackgroundUpdateCheck = request.app.state.update_check
    version, checking = checker.latest_known(cfg)
    if version is None:
        return UpdateStatusResponse(current_version=__version__, checking=checking)
    return UpdateStatusResponse(
        current_version=__version__,
        checking=checking,
        update=UpdateDto(
            version=version,
            kind=update_kind(),
            download_url=update_download_url(version),
            commands=update_commands(version),
            release_url=release_url_for_tag(version) or update_guide_url(),
            guide_url=update_guide_url(),
        ),
    )
