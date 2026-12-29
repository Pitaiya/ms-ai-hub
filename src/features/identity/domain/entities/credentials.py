"""Dataclasses representing provider-issued and locally stored credentials."""

from dataclasses import dataclass
from datetime import datetime


@dataclass(frozen=True)
class IssuedCredentials:
    certificate_pem: str
    chain_pem: str
    api_key: str
    expires_at: datetime
    renew_after: datetime


@dataclass(frozen=True)
class StoredCredentials:
    private_key_pem: str
    certificate_pem: str
    chain_pem: str
    api_key: str
    expires_at: datetime
    renew_after: datetime
