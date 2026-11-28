from fastapi import HTTPException

from app.dependencies import AdminDep, SessionDep
from app.repositories.user import UserRepository
from app.schemas.user import AssignedUserResponse, RoleAssignment, UserResponse
from app.services.user_service import UserService

from . import api_router


@api_router.get("/users", response_model=list[UserResponse])
async def list_users(admin: AdminDep, db: SessionDep, unassigned_only: bool = False):
    return UserService(UserRepository(db)).get_all_users(
        unassigned_only=unassigned_only
    )


@api_router.patch("/users/{user_id}/role", response_model=AssignedUserResponse)
def assign_role(user_id: int, body: RoleAssignment, admin: AdminDep, db: SessionDep):
    service = UserService(UserRepository(db))
    try:
        return service.assign_role(user_id, body)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from None
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from None
