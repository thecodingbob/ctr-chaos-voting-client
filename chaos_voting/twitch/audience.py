"""Twitch voting eligibility based on the badges attached to each message."""

from enum import Enum


class VoteAudience(Enum):
    EVERYONE = "Everyone"
    SUBSCRIBERS = "Subscribers only"
    VIPS = "VIPs only"
    SUBSCRIBERS_OR_VIPS = "Subscribers or VIPs"

    def allows(self, badges: object) -> bool:
        if self is VoteAudience.EVERYONE:
            return True
        if not isinstance(badges, list):
            return False
        for badge in badges:
            if not isinstance(badge, dict):
                continue
            category = badge.get("set_id")
            if category in ("subscriber", "founder") and self in (
                VoteAudience.SUBSCRIBERS, VoteAudience.SUBSCRIBERS_OR_VIPS
            ):
                return True
            if category == "vip" and self in (VoteAudience.VIPS, VoteAudience.SUBSCRIBERS_OR_VIPS):
                return True
        return False
