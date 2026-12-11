"""Version provenance for a named executable or package."""

from typing import Optional

from packaging.version import InvalidVersion, Version
from pydantic import BaseModel, ConfigDict, field_validator


class Code_Version(BaseModel):
    """Keep the producer's identifier verbatim and expose its PEP 440 parts."""

    model_config = ConfigDict(extra="forbid")

    code: str
    reported_version: str

    @field_validator("reported_version")
    @classmethod
    def _require_reported_version(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("reported_version must be a non-empty string")
        return value

    @property
    def package_version(self) -> Optional[Version]:
        """The parsed PEP 440 version, or None for an opaque identifier."""
        try:
            return Version(self.reported_version)
        except InvalidVersion:
            return None

    @property
    def version(self) -> Optional[str]:
        """The normalized public version."""
        parsed = self.package_version
        return parsed.public if parsed is not None else None

    @property
    def local_label(self) -> Optional[str]:
        """The full normalized PEP 440 local label, when present."""
        parsed = self.package_version
        return parsed.local if parsed is not None else None
