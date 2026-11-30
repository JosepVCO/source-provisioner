"""Fictional source accounts under a parent account.

Nothing is stored: the list is a pure function of (seed, parent account, count),
so the same settings always give the same accounts. Each account only carries the
*id* of an authorization that was already granted; no secret exists anywhere.
"""

import hashlib
from functools import lru_cache

from faker import Faker

from .models import SourceAccountOut


@lru_cache(maxsize=32)
def accounts_for(parent_id: str, seed: int, count: int) -> tuple[SourceAccountOut, ...]:
    # hashlib, not hash(): Python randomises hash() of strings between processes.
    digest = hashlib.sha256(f"{seed}:{parent_id}".encode()).digest()
    fake = Faker("en_US")
    fake.seed_instance(int.from_bytes(digest[:8], "big"))
    return tuple(
        SourceAccountOut(
            account_id=f"acct{1001 + i}",
            display_name=fake.company(),
            authorization_id="auth-" + fake.hexify("^^^^^^^^^^", upper=False),
        )
        for i in range(count)
    )


def impersonation_authorization(parent_id: str, seed: int) -> str:
    """The authorization id handed out when acting as a parent account (fictional)."""
    digest = hashlib.sha256(f"{seed}:{parent_id}:impersonation".encode()).hexdigest()
    return f"auth-{digest[:10]}"


def granted_authorizations(parent_id: str, seed: int, count: int) -> frozenset[str]:
    """Every authorization id that is in scope when acting as this parent account."""
    own = {a.authorization_id for a in accounts_for(parent_id, seed, count)}
    return frozenset(own | {impersonation_authorization(parent_id, seed)})
