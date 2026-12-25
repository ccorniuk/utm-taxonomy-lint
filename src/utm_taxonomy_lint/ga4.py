"""Deterministic Google Analytics 4 (GA4) Default Channel Grouping classifier."""

from __future__ import annotations

import re
from dataclasses import dataclass

PAID_MEDIUM_RE = re.compile(r"^(?:.*cp.*|ppc|retargeting|paid.*)$", re.IGNORECASE)
SOCIAL_MEDIUM_RE = re.compile(r"^(?:social|social-network|social-media|sm|social network|social media)$", re.IGNORECASE)
VIDEO_MEDIUM_RE = re.compile(r"^(?:.*video.*)$", re.IGNORECASE)
DISPLAY_MEDIUM_RE = re.compile(r"^(?:display|banner|expandable|interstitial|cpm)$", re.IGNORECASE)
EMAIL_RE = re.compile(r"^(?:email|e-mail|e_mail|e mail)$", re.IGNORECASE)
# Google's published GA4 Default Channel Grouping regex for shopping campaigns.
SHOPPING_CAMPAIGN_RE = re.compile(r"^(.*(([^a-df-z]|^)shop|shopping).*)$", re.IGNORECASE)

KNOWN_SUBDOMAIN_PREFIXES = ("www.", "m.", "l.", "lm.", "mobile.", "business.")

# Longest-first so multi-part country TLDs (e.g. .co.uk) strip cleanly before .uk/.co.
KNOWN_TLDS = (
    ".co.uk",
    ".org.uk",
    ".ac.uk",
    ".gov.uk",
    ".com.au",
    ".net.au",
    ".org.au",
    ".com.br",
    ".com.mx",
    ".com.ar",
    ".com.cn",
    ".com.sg",
    ".com.hk",
    ".com.tw",
    ".com.tr",
    ".com.my",
    ".com.ph",
    ".com.vn",
    ".com.ua",
    ".com.pl",
    ".co.jp",
    ".co.in",
    ".co.kr",
    ".co.nz",
    ".co.za",
    ".co.id",
    ".co.il",
    ".co.th",
    ".com",
    ".org",
    ".net",
    ".edu",
    ".gov",
    ".io",
    ".co",
    ".me",
    ".tv",
    ".gg",
    ".app",
    ".ai",
    ".in",
    ".de",
    ".fr",
    ".jp",
    ".ca",
    ".au",
    ".uk",
    ".br",
    ".es",
    ".it",
    ".nl",
    ".se",
    ".no",
    ".dk",
    ".fi",
    ".pl",
    ".ru",
    ".cn",
    ".kr",
    ".sg",
    ".mx",
    ".ar",
    ".ch",
    ".at",
    ".be",
    ".pt",
    ".cz",
    ".hu",
    ".ro",
    ".ie",
    ".nz",
    ".za",
    ".hk",
    ".tw",
    ".th",
    ".id",
    ".vn",
    ".ph",
    ".my",
    ".tr",
    ".ua",
    ".il",
    ".cl",
    ".pe",
    ".gr",
    ".bg",
    ".sk",
    ".hr",
    ".lt",
    ".lv",
    ".ee",
    ".is",
    ".biz",
    ".info",
    ".shop",
    ".store",
)

GA4_SEARCH_SOURCES = {
    "google",
    "news.google.com",
    "scholar.google.com",
    "images.google.com",
    "lens.google.com",
    "search.google.com",
    "bing",
    "cn.bing.com",
    "yahoo",
    "search.yahoo.com",
    "r.search.yahoo.com",
    "duckduckgo",
    "baidu",
    "yandex",
    "ya.ru",
    "ecosia",
    "brave",
    "search.brave.com",
    "naver",
    "search.naver.com",
    "qwant",
    "ask",
    "aol",
    "search.aol.com",
    "seznam",
    "sogou",
    "startpage",
    "kagi",
    "daum",
    "nate",
    "mojeek",
    "rambler",
    "shenma",
    "haosou",
    "360.cn",
    "msn",
    "live",
    "biglobe",
    "goo",
    "centrum",
    "eniro",
    "onet",
    "ukr",
    "virgilio",
    "pchome",
    "lycos",
    "excite",
    "dogpile",
    "altavista",
    "alltheweb",
    "kvasir",
    "najdi",
    "startsiden",
    "terra",
    "wp",
    "yam",
    "szukacz",
    "alice",
    "avg",
    "babylon",
    "conduit",
    "incredimail",
    "infospace",
    "netscape",
    "search-results",
    "tut",
    "voila",
    "zhongsou",
}

GA4_SOCIAL_SOURCES = {
    "linkedin",
    "lnkd.in",
    "facebook",
    "fb",
    "fb.me",
    "instagram",
    "ig",
    "twitter",
    "x",
    "t.co",
    "tiktok",
    "reddit",
    "old.reddit.com",
    "new.reddit.com",
    "np.reddit.com",
    "out.reddit.com",
    "amp.reddit.com",
    "pinterest",
    "pin.it",
    "snapchat",
    "threads",
    "quora",
    "whatsapp",
    "wa.me",
    "telegram",
    "t.me",
    "discord",
    "discord.gg",
    "meetup",
    "tumblr",
    "vk",
    "vkontakte",
    "mastodon",
    "bluesky",
    "bsky.app",
    "line",
    "wechat",
    "weixin",
    "weibo",
    "zhihu",
    "douban",
    "nextdoor",
    "pocket",
    "getpocket",
    "flipboard",
    "medium",
    "hackernews",
    "ycombinator",
    "news.ycombinator.com",
    "producthunt",
    "glassdoor",
    "yelp",
    "tripadvisor",
    "flickr",
    "deviantart",
    "behance",
    "dribbble",
    "zalo",
    "slack",
    "skype",
    "messenger",
    "m.me",
    "fbmessenger",
    "signal",
    "viber",
    "kakaotalk",
    "kakao",
    "naver.me",
    "digg",
    "stumbleupon",
    "foursquare",
    "swarmapp",
    "xing",
    "viadeo",
    "odnoklassniki",
    "ok.ru",
    "livejournal",
    "wordpress",
    "blogger",
    "blogspot",
    "substack",
    "patreon",
    "strava",
    "goodreads",
    "letterboxd",
    "imdb",
    "last.fm",
    "soundcloud",
    "bandcamp",
    "clubhouse",
    "lemon8",
    "xiaohongshu",
    "rednote",
    "tieba",
}

GA4_VIDEO_SOURCES = {
    "youtube",
    "youtu.be",
    "music.youtube.com",
    "studio.youtube.com",
    "vimeo",
    "twitch",
    "dailymotion",
    "wistia",
    "netflix",
    "hulu",
    "rumble",
    "bilibili",
    "youku",
    "iqiyi",
    "ted",
    "disneyplus",
    "peacocktv",
    "primevideo",
    "vidyard",
    "loom",
    "veoh",
    "metacafe",
    "viddler",
    "rutube",
    "coub",
    "odysee",
    "bitchute",
    "peertube",
    "crackle",
    "tubi",
    "pluto",
    "plex",
}

GA4_SHOPPING_SOURCES = {
    "amazon",
    "amzn.to",
    "ebay",
    "etsy",
    "walmart",
    "shopify",
    "shop.app",
    "myshopify",
    "google shopping",
    "igshopping",
    "alibaba",
    "aliexpress",
    "mercari",
    "poshmark",
    "rakuten",
    "target",
    "bestbuy",
    "wayfair",
    "zalando",
    "asos",
    "shein",
    "temu",
    "instacart",
    "doordash",
    "ubereats",
    "grubhub",
    "newegg",
    "homedepot",
    "lowes",
    "costco",
    "macys",
    "nordstrom",
    "sephora",
    "ulta",
    "nike",
    "adidas",
    "zappos",
    "overstock",
    "wish",
    "depop",
    "vinted",
    "grailed",
    "stockx",
    "goat",
    "reverb",
    "discogs",
    "gumtree",
    "offerup",
    "craigslist",
    "flipkart",
    "myntra",
    "lazada",
    "shopee",
    "mercadolibre",
    "mercadolivre",
    "otto",
    "bol",
    "cdiscount",
    "fnac",
    "argos",
    "currys",
    "johnlewis",
    "boohoo",
    "farfetch",
    "ssense",
    "net-a-porter",
    "bigcommerce",
    "woocommerce",
    "squarespace",
}

_ALL_EXACT_GA4_SOURCES = (
    GA4_SEARCH_SOURCES | GA4_SOCIAL_SOURCES | GA4_VIDEO_SOURCES | GA4_SHOPPING_SOURCES
)


@dataclass(frozen=True)
class GA4Classification:
    """Predicted GA4 Default Channel Group and reasoning."""

    channel: str
    reason: str


def _clean_source(source: str) -> str:
    s = source.strip().lower().rstrip(".")
    if not s:
        return s
    # Keep exact special entries (e.g. t.co, lnkd.in, youtu.be, shop.app, bsky.app, google shopping).
    if s in _ALL_EXACT_GA4_SOURCES:
        return s
    for prefix in KNOWN_SUBDOMAIN_PREFIXES:
        if s.startswith(prefix) and len(s) > len(prefix):
            candidate = s[len(prefix) :]
            if candidate in _ALL_EXACT_GA4_SOURCES:
                return candidate
            s = candidate
            break
    # Strip a single known TLD only when the remaining stem has no dots,
    # preventing unrelated subdomains like google.example.com from collapsing to google.
    for tld in KNOWN_TLDS:
        if s.endswith(tld):
            stem = s[: -len(tld)]
            if stem and "." not in stem:
                return stem
            break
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

    # 1. Direct (literal 'direct / none' is Unassigned in GA4)
    if (src in {"", "(direct)"}) and (med in {"", "(none)", "(not set)"}):
        return GA4Classification("Direct", "Source is (direct) or empty and medium is (none), (not set), or empty.")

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
    if med.endswith("push") or "mobile" in med or "notification" in med or src == "firebase":
        return GA4Classification("Mobile Push Notifications", f"Source/medium '{src}/{med}' matches GA4 Mobile Push.")

    # 19. Unassigned
    return GA4Classification(
        "Unassigned",
        f"GA4 has no default channel rule matching '{src or '(empty)'} / {med or '(empty)'}'.",
    )
