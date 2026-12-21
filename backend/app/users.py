"""Creates a user together with a profile."""

from sqlalchemy.orm import Session

from app.models import Profile, User
from app.security import hash_token, new_token

DEFAULT_CITY = "Bengaluru"  # signup does not ask for a city
DEFAULT_DIET = "nonveg"
DEFAULT_BUDGET = 500


def create_user(
    session: Session,
    *,
    city: str = DEFAULT_CITY,
    email: str | None = None,
    password_hash: str | None = None,
    is_eval: bool = False,
    diet: str = DEFAULT_DIET,
    allergens: list[str] | None = None,
    budget: int = DEFAULT_BUDGET,
) -> str:
    """Add the user and profile to the session and return the token. The caller commits."""
    token = new_token()
    user = User(email=email, password_hash=password_hash, token_hash=hash_token(token), is_eval=is_eval, city=city)
    session.add(user)
    session.flush()  # gives user.id
    session.add(Profile(user_id=user.id, diet=diet, allergens=allergens or [], default_budget=budget))
    return token
