"""
basicfit — an unofficial async Python client for the Basic-Fit app API.

Exposes the member data endpoints (membership, visit history, body
measurements, badges, invoices) and the public content library (workouts, recipes,
clubs, club busyness), plus the one-time PKCE browser login used to obtain a
refresh token. The content library needs no account: use
:class:`BasicFitContentClient` on its own.
"""

from .auth import AuthManager, TokenUpdatedCallback
from .client import BasicFitClient
from .constants import (
    API_BASE,
    AUTH_URL,
    CLIENT_ID,
    CONTENTFUL_LOCALES,
    DEFAULT_LOCALE,
    LOGIN_URL,
    REDIRECT_URI,
)
from .content import BasicFitContentClient
from .exceptions import (
    BasicFitAPIError,
    BasicFitAuthError,
    BasicFitError,
    BasicFitNetworkError,
    BasicFitValidationError,
)
from .models import (
    Activity,
    Badge,
    BodyMeasurement,
    Club,
    ClubBusyness,
    ClubPage,
    Invoice,
    InvoiceLine,
    Member,
    Recipe,
    Streak,
    TokenSet,
    Workout,
)
from .pkce import (
    PkceChallenge,
    build_authorize_url,
    code_challenge_for,
    generate_code_verifier,
    parse_redirect,
    random_state,
    start_login,
)

__version__ = "1.3.0"

__all__ = [
    # Main client
    "BasicFitClient",
    "BasicFitContentClient",
    # Auth
    "AuthManager",
    "TokenUpdatedCallback",
    "TokenSet",
    # PKCE login
    "PkceChallenge",
    "start_login",
    "build_authorize_url",
    "generate_code_verifier",
    "code_challenge_for",
    "random_state",
    "parse_redirect",
    # Exceptions
    "BasicFitError",
    "BasicFitAPIError",
    "BasicFitAuthError",
    "BasicFitNetworkError",
    "BasicFitValidationError",
    # Models
    "Member",
    "Activity",
    "BodyMeasurement",
    "Invoice",
    "InvoiceLine",
    "Badge",
    "Streak",
    "Workout",
    "Recipe",
    "Club",
    "ClubBusyness",
    "ClubPage",
    # Constants
    "AUTH_URL",
    "LOGIN_URL",
    "API_BASE",
    "CLIENT_ID",
    "REDIRECT_URI",
    "CONTENTFUL_LOCALES",
    "DEFAULT_LOCALE",
]
