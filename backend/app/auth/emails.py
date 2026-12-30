"""Email address normalisation for sign-in identity (transition record §6.1, §10; N4).

Parsing uses the maintained ``email-validator`` library, never a home-grown parser, with no
DNS lookups (``check_deliverability=False``): validity must not depend on the network, and a
lookup would add timing that differs between addresses.

Policy (approved 2026-12-09, T3 preflight and B1 review):

* **NFC is the only transformation.** The submitted address is normalised to Unicode NFC
  and otherwise stored exactly as submitted: nothing is trimmed, lower-cased, IDNA-encoded
  or rewritten. Dots, ``+tags`` and other mailbox aliases are kept, because they may name
  different mailboxes.
* **Refused, never repaired:** leading or trailing whitespace, any control or format
  character (Unicode categories ``Cc`` and ``Cf``), an empty value, and anything
  ``email-validator`` rejects: display names, quoted local parts, domain literals,
  internationalised (SMTPUTF8) local parts, special-use domains, more than 254 characters.
  The local part must be ASCII because not every provider can deliver to an SMTPUTF8
  address; internationalised domains are accepted as written.
* **Case-insensitive uniqueness** comes from the ``citext`` column (``accounts_email_key``);
  queries compare with ``CAST(:email AS public.citext)``. ``rate_limit_email`` is the
  lower-cased form from which the rate-limit subject is derived, so case variants share one
  limit.
"""

from __future__ import annotations

import unicodedata
from typing import Final

from email_validator import EmailNotValidError, validate_email

MAX_EMAIL_LENGTH: Final = 254
_REFUSED_CATEGORIES: Final = frozenset({"Cc", "Cf"})


class InvalidEmailError(ValueError):
    """The address is not acceptable. The message never contains the address."""


def _invalid() -> InvalidEmailError:
    return InvalidEmailError("the email address is not valid")


def canonical_email(raw: str) -> str:
    """The NFC form of a valid address, otherwise unchanged; ``InvalidEmailError`` if not."""
    if not raw or len(raw) > MAX_EMAIL_LENGTH * 4:
        raise _invalid()
    candidate = unicodedata.normalize("NFC", raw)
    if candidate != candidate.strip():
        raise _invalid()
    if any(unicodedata.category(character) in _REFUSED_CATEGORIES for character in candidate):
        raise _invalid()
    if len(candidate) > MAX_EMAIL_LENGTH:
        raise _invalid()
    try:
        validate_email(
            candidate,
            check_deliverability=False,
            allow_smtputf8=False,
            allow_display_name=False,
            allow_quoted_local=False,
            allow_domain_literal=False,
        )
    except EmailNotValidError:
        raise _invalid() from None
    return candidate


def rate_limit_email(canonical: str) -> str:
    """The case-insensitive form of a canonical email, for rate-limit subjects."""
    return canonical.lower()
