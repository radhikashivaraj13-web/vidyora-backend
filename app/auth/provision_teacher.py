import getpass

from app.auth.store import AccountAlreadyExistsError, AuthStore
from app.config import get_settings
from app.auth.models import EMAIL_PATTERN


def main() -> None:
    settings = get_settings(require_gemini_api_key=False)
    full_name = input("Teacher full name: ").strip()
    if not 2 <= len(full_name) <= 120:
        raise SystemExit("Teacher name must contain 2 to 120 characters.")
    email = input("Teacher email: ").strip().lower()
    if not EMAIL_PATTERN.fullmatch(email):
        raise SystemExit("Enter a valid email address.")
    password = getpass.getpass("Teacher password (at least 12 characters): ")
    confirmation = getpass.getpass("Confirm teacher password: ")
    if not 12 <= len(password) <= 128:
        raise SystemExit("Password must contain 12 to 128 characters.")
    if password != confirmation:
        raise SystemExit("Passwords do not match.")
    try:
        user = AuthStore(settings.auth_database_path).provision_teacher(
            full_name=full_name,
            email=email,
            password=password,
        )
    except AccountAlreadyExistsError:
        raise SystemExit("An account with this email already exists.") from None
    print(f"Teacher account provisioned for {user.email}.")


if __name__ == "__main__":
    main()
