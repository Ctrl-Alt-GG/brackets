from collections.abc import Iterable
from functools import cache

from anyio import CapacityLimiter, to_thread
from email_validator import EmailNotValidError, validate_email
from pwdlib import PasswordHash
from pwdlib.hashers.argon2 import Argon2Hasher
from pwdlib.hashers.bcrypt import BcryptHasher
from zxcvbn_rs_py import zxcvbn

from bracket.utils.i18n import gettext

PASSWORD_MIN_LENGTH = 12
PASSWORD_MAX_LENGTH = 72
PASSWORD_INPUT_MAX_LENGTH = 1024

# New passwords are hashed with Argon2. Older bcrypt hashes still verify, and are replaced by an
# Argon2 hash on the next login.
password_hash = PasswordHash((Argon2Hasher(), BcryptHasher()))


# Argon2 takes about a tenth of a second and 64 MiB of memory per hash, both on purpose. Requests
# hash in worker threads, so that the server keeps answering everyone else meanwhile. Only a few
# at a time, so that many logins arriving together can't exhaust the memory: the others wait.
PASSWORD_HASHING = CapacityLimiter(2)


def hash_password(password: str) -> str:
    return password_hash.hash(password)


@cache
def get_dummy_password_hash() -> str:
    """
    Checked against when the email is unknown or an input exceeds the allowed password length, so
    response timing does not reveal which emails have an account or which hash algorithm is stored.
    """
    return hash_password("password of an account that does not exist")


def verify_password(plain_password: str, hashed_password: str) -> tuple[bool, str | None]:
    """Whether the password is correct, and its new hash if the stored one is outdated."""
    if len(plain_password) > PASSWORD_MAX_LENGTH:
        password_hash.verify(plain_password[:PASSWORD_MAX_LENGTH], get_dummy_password_hash())
        return False, None

    try:
        return password_hash.verify_and_update(plain_password, hashed_password)
    except ValueError:
        # Multi-byte UTF-8 inputs <= 72 chars can exceed bcrypt's 72-byte limit on legacy hashes.
        password_hash.verify(plain_password, get_dummy_password_hash())
        return False, None


async def hash_password_in_thread(password: str) -> str:
    """`hash_password` for request handlers."""
    return await to_thread.run_sync(hash_password, password, limiter=PASSWORD_HASHING)


async def verify_password_in_thread(
    plain_password: str, hashed_password: str
) -> tuple[bool, str | None]:
    """`verify_password` for request handlers."""
    return await to_thread.run_sync(
        verify_password, plain_password, hashed_password, limiter=PASSWORD_HASHING
    )


def normalize_email(email: str) -> str:
    try:
        validated_email = validate_email(email.strip(), check_deliverability=False)
    except EmailNotValidError as exc:
        # The library explains what is wrong in English only.
        raise ValueError(gettext("Enter a valid email address")) from exc

    return validated_email.normalized.lower()


def validate_password_strength(password: str, disallowed_values: Iterable[str] = ()) -> str:
    if password.strip() != password:
        raise ValueError(gettext("Password must not start or end with whitespace"))

    if len(password) < PASSWORD_MIN_LENGTH:
        raise ValueError(
            gettext(
                "Password must be at least {minimum} characters long", minimum=PASSWORD_MIN_LENGTH
            )
        )

    if len(password) > PASSWORD_MAX_LENGTH:
        raise ValueError(
            gettext(
                "Password must be at most {maximum} characters long", maximum=PASSWORD_MAX_LENGTH
            )
        )

    # zxcvbn estimates how guessable the password is, also when it contains the user's details.
    user_inputs = [value for value in disallowed_values if value.strip()]
    strength = zxcvbn(password, user_inputs=user_inputs)
    if int(strength.score) < 3:
        feedback_items: list[str] = []
        if strength.feedback is not None:
            if strength.feedback.warning is not None:
                feedback_items.append(str(strength.feedback.warning))
            feedback_items.extend(str(item) for item in strength.feedback.suggestions)
        raise ValueError(
            " ".join(gettext(advice) for advice in feedback_items if advice)
            or gettext("Password is too easy to guess")
        )

    return password
