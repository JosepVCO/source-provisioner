"""Errors raised while turning the declared state into concrete sources.

They all happen before anything is sent to the API, so a failure here never
leaves the platform half changed.
"""


class ProvisioningError(ValueError):
    """The desired state cannot be built (bad template, name, or schedule)."""
