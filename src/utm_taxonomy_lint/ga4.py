"""Deterministic Google Analytics 4 (GA4) Default Channel Grouping classifier."""

from __future__ import annotations

import re
from dataclasses import dataclass

PAID_MEDIUM_RE = re.compile(r"^(?:.*cp.*|ppc|retargeting|paid.*)$", re.IGNORECASE)
SOCIAL_MEDIUM_RE = re.compile(r"^(?:social|social-network|social-media|sm|social network|social media)$", re.IGNORECASE)
VIDEO_MEDIUM_RE = re.compile(r"^(?:.*video.*)$", re.IGNORECASE)
DISPLAY_MEDIUM_RE = re.compile(r"^(?:display|banner|expandable|interstitial|cpm)$", re.IGNORECASE)
EMAIL_RE = re.compile(r"^(?:email|e-mail|e_mail|e mail)$", re.IGNORECASE)
PUSH_RE = re.compile(r"^(?:.*push.*|mobile|notification)$", re.IGNORECASE)
SHOPPING_CAMPAIGN_RE = re.compile(r"(?:shop|shopping)", re.IGNORECASE)

GA4_SEARCH_SOURCES = {
    "google",
    "bing",
    "yahoo",
    "duckduckgo",
    "baidu",
    "yandex",
    "ecosia",
    "ask",
    "aol",
    "naver",
    "seznam",
    "sogou",
    "qwant",
    "brave",
}

GA4_SOCIAL_SOURCES = {
    "linkedin",
    "facebook",
    "fb",
    "instagram",
    "ig",
    "meta",
    "twitter",
    "x",
    "t.co",
    "tiktok",
    "reddit",
    "pinterest",
    "snapchat",
    "threads",
    "quora",
    "whatsapp",
    "telegram",
    "discord",
    "zalo",
    "meetup",
    "tumblr",
    "vk",
}

GA4_VIDEO_SOURCES = {
    "youtube",
    "vimeo",
    "twitch",
    "dailymotion",
    "wistia",
    "netflix",
    "hulu",
}

GA4_SHOPPING_SOURCES = {
    "amazon",
    "ebay",
    "etsy",
    "walmart",
    "shopify",
    "google shopping",
    "igshopping",
    "stripe",
}


@dataclass(frozen=True)
class GA4Classification:
    """Predicted GA4 Default Channel Group and reasoning."""

    channel: str
    reason: str


def _clean_source(source: str) -> str:
    s = source.strip().lower()
    if s.startswith("www."):
        s = s[4:]
    return s


def classify_ga4_channel(
    source: str,
    medium: str,
    campaign: str = "",
) -> GA4Classification:
    """Predict the GA4 Default Channel Grouping for a source/medium/campaign tuple.

    Follows Google's published GA4 Default Channel Grouping evaluation order.
    """
    src = _clean_source(source)
    med = medium.strip().lower()
    camp = campaign.strip().lower()

    # 1. Direct
    if (src in {"", "(direct)", "direct"}) and (med in {"", "(none)", "(not set)", "none"}):
        return GA4Classification("Direct", "Source is direct and medium is empty or (none).")

    is_paid = bool(PAID_MEDIUM_RE.match(med))
    is_social_src = src in GA4_SOCIAL_SOURCES
    is_search_src = src in GA4_SEARCH_SOURCES
    is_video_src = src in GA4_VIDEO_SOURCES
    is_shopping_src = src in GA4_SHOPPING_SOURCES or bool(SHOPPING_CAMPAIGN_RE.search(camp))

    # 2. Cross-network
    if "cross-network" in camp:
        return GA4Classification("Cross-network", "Campaign name contains 'cross-network'.")

    # 3. Paid Shopping
    if is_shopping_src and is_paid:
        return GA4Classification("Paid Shopping", f"Shopping source/campaign with paid medium '{med}'.")

    # 4. Paid Search
    if is_search_src and is_paid:
        return GA4Classification("Paid Search", f"GA4 search source '{src}' with paid medium '{med}'.")

    # 5. Paid Social (evaluated before Display in GA4)
    if is_social_src and is_paid:
        return GA4Classification("Paid Social", f"GA4 social source '{src}' with paid medium '{med}'.")

    # 6. Paid Video
    if is_video_src and is_paid:
        return GA4Classification("Paid Video", f"GA4 video source '{src}' with paid medium '{med}'.")

    # 7. Display
    if DISPLAY_MEDIUM_RE.match(med):
        return GA4Classification("Display", f"Medium '{med}' matches GA4 Display rules.")

    # 8. Paid Other
    if is_paid:
        return GA4Classification(
            "Paid Other",
            f"Paid medium '{med}' with source '{src or '(empty)'}' not on GA4's Search/Social/Video/Shopping lists.",
        )

    # 9. Organic Shopping
    if is_shopping_src:
        return GA4Classification("Organic Shopping", f"Shopping source/campaign '{src}' with non-paid medium.")

    # 10. Organic Social
    if is_social_src or SOCIAL_MEDIUM_RE.match(med):
        return GA4Classification("Organic Social", f"Social source '{src}' or social medium '{med}'.")

    # 11. Organic Video
    if is_video_src or VIDEO_MEDIUM_RE.match(med):
        return GA4Classification("Organic Video", f"Video source '{src}' or video medium '{med}'.")

    # 12. Organic Search
    if is_search_src or med == "organic":
        return GA4Classification("Organic Search", f"Search source '{src}' or medium 'organic'.")

    # 13. Referral
    if med in {"referral", "app", "link"}:
        return GA4Classification("Referral", f"Medium '{med}' matches GA4 Referral rules.")

    # 14. Email
    if EMAIL_RE.match(src) or EMAIL_RE.match(med):
        return GA4Classification("Email", f"Source/medium '{src}/{med}' matches GA4 Email rules.")

    # 15. Affiliates
    if med == "affiliate":
        return GA4Classification("Affiliates", "Medium 'affiliate' matches GA4 Affiliates.")

    # 16. Audio
    if med == "audio":
        return GA4Classification("Audio", "Medium 'audio' matches GA4 Audio.")

    # 17. SMS
    if src == "sms" or med == "sms":
        return GA4Classification("SMS", "Source/medium matches GA4 SMS.")

    # 18. Mobile Push Notifications
    if PUSH_RE.match(med) or src.endswith("firebase"):
        return GA4Classification("Mobile Push Notifications", f"Medium '{med}' matches GA4 Mobile Push.")

    # 19. Unassigned
    return GA4Classification(
        "Unassigned",
        f"GA4 has no default channel rule matching '{src or '(empty)'} / {med or '(empty)'}'.",
    )
