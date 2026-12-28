from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends

from app.modules.canonical.application.use_cases.get_interface_catalog import (
    GetCanonicalInterfaceQuery,
    GetCanonicalInterfacesQuery,
    GetCanonicalInterfacesUseCase,
    GetCanonicalInterfaceUseCase,
)
from app.modules.canonical.di.dependencies import (
    get_canonical_interface_use_case,
    get_canonical_interfaces_use_case,
)
from app.modules.canonical.http.schemas import CanonicalInterfaceResponse

router = APIRouter(prefix="/snapshots/{snapshot_id}")


@router.get("/interfaces", summary="List snapshot interfaces")
async def get_snapshot_interfaces(
    snapshot_id: UUID,
    use_case: Annotated[
        GetCanonicalInterfacesUseCase, Depends(get_canonical_interfaces_use_case)
    ],
) -> list[CanonicalInterfaceResponse]:
    rows = await use_case.execute(GetCanonicalInterfacesQuery(snapshot_id))
    return [CanonicalInterfaceResponse.model_validate(row) for row in rows]


@router.get("/interfaces/{interface_id}", summary="Get a snapshot interface")
async def get_snapshot_interface(
    snapshot_id: UUID,
    interface_id: UUID,
    use_case: Annotated[
        GetCanonicalInterfaceUseCase, Depends(get_canonical_interface_use_case)
    ],
) -> CanonicalInterfaceResponse:
    return CanonicalInterfaceResponse.model_validate(
        await use_case.execute(GetCanonicalInterfaceQuery(snapshot_id, interface_id))
    )
