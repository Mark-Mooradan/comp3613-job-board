import logging

from sqlmodel import Session, func, select, update

from app.models.user import User, UserBase
from app.schemas.user import UserUpdate
from app.utilities.pagination import Pagination

logger = logging.getLogger(__name__)


class UserRepository:
    def __init__(self, db: Session):
        self.db = db

    def create(self, user_data: UserBase) -> User | None:
        try:
            user_db = User.model_validate(user_data)
            self.db.add(user_db)
            self.db.commit()
            self.db.refresh(user_db)
            return user_db
        except Exception as e:
            logger.error(f"An error occurred while saving user: {e}")
            self.db.rollback()
            raise

    def search_users(
        self, query: str, page: int = 1, limit: int = 10
    ) -> tuple[list[User], Pagination]:
        offset = (page - 1) * limit
        db_qry = select(User)
        if query:
            db_qry = db_qry.where(
                User.username.ilike(f"%{query}%") | User.email.ilike(f"%{query}%")
            )
        count_qry = select(func.count()).select_from(db_qry.subquery())
        count_todos = self.db.exec(count_qry).one()

        users = self.db.exec(db_qry.offset(offset).limit(limit)).all()
        pagination = Pagination(total_count=count_todos, current_page=page, limit=limit)

        return users, pagination

    def get_by_username(self, username: str) -> User | None:
        return self.db.exec(select(User).where(User.username == username)).one_or_none()

    def get_by_email(self, email: str) -> User | None:
        return self.db.exec(select(User).where(User.email == email)).one_or_none()

    def get_by_id(self, user_id: int) -> User | None:
        return self.db.get(User, user_id)

    def get_all_users(self) -> list[User]:
        return self.db.exec(select(User)).all()

    def assign_initial_role(
        self, user_id: int, role: str, programme: str | None
    ) -> bool:
        # The condition also prevents concurrent approvals from reassigning a role.
        result = self.db.exec(
            update(User)
            .where(User.id == user_id, User.role == "regular_user")
            .values(role=role, programme=programme)
        )
        self.db.commit()
        return result.rowcount == 1

    def update_user(self, user_id: int, user_data: UserUpdate) -> User:
        user = self.db.get(User, user_id)
        if not user:
            raise LookupError("Invalid user id given")
        if user_data.username:
            user.username = user_data.username
        if user_data.email:
            user.email = user_data.email

        try:
            self.db.add(user)
            self.db.commit()
            self.db.refresh(user)
            return user
        except Exception as e:
            logger.error(f"An error occurred while updating user: {e}")
            self.db.rollback()
            raise

    def delete_user(self, user_id: int):
        user = self.db.get(User, user_id)
        if not user:
            raise LookupError("User doesn't exist")
        try:
            self.db.delete(user)
            self.db.commit()
        except Exception as e:
            logger.error(f"An error occurred while deleting user: {e}")
            self.db.rollback()
            raise
