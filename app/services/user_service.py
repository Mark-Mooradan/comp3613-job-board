from app.repositories.user import UserRepository
from app.schemas.user import RoleAssignment


class UserService:
    def __init__(self, user_repo: UserRepository):
        self.user_repo = user_repo

    def get_all_users(self, *, unassigned_only: bool = False):
        users = self.user_repo.get_all_users()
        if unassigned_only:
            return [user for user in users if user.role == "regular_user"]
        return users

    def assign_role(self, user_id: int, assignment: RoleAssignment):
        if self.user_repo.get_by_id(user_id) is None:
            raise LookupError("User not found")
        if not self.user_repo.assign_initial_role(
            user_id, assignment.role, assignment.programme
        ):
            raise ValueError("Only accounts awaiting role assignment can be assigned")
        return self.user_repo.get_by_id(user_id)
