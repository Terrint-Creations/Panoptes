"""User configuration: API keys, account logins/sessions, and network settings.

Stored in ~/.panoptes/config.toml. Every key can be overridden with an environment variable
named PANOPTES_<KEY> (uppercased). Everything is optional: sources that need a missing key are
skipped, and login-based sources simply don't run until a session is provided.
"""
from __future__ import annotations

import os
import tomllib
from pathlib import Path

DATA_DIR = Path(os.environ.get("PANOPTES_HOME", Path.home() / ".panoptes"))
CACHE_DIR = DATA_DIR / "cache"
CONFIG_FILE = DATA_DIR / "config.toml"

# group -> key -> (description, how to get it)
KEY_GROUPS: dict[str, dict[str, tuple[str, str]]] = {
    "API keys": {
        "hibp_api_key": ("Have I Been Pwned - breach lookups for emails", "haveibeenpwned.com/API/Key"),
        "github_token": ("GitHub token - higher API rate limits", "github.com/settings/tokens (no scopes needed)"),
        "anthropic_api_key": ("Claude API - AI image analysis & visual geolocation of photos/screenshots",
                              "platform.claude.com > API keys (billed per use)"),
        "brave_api_key": ("Brave Search API - RECOMMENDED: keyless search engines block automated queries, so web, "
                          "news and Facebook/LinkedIn/Instagram discovery by name need this (free 2,000/month)",
                          "api-dashboard.search.brave.com > Subscriptions > Free"),
        "google_cse_key": ("Google Programmable Search API key (100 free searches/day)",
                           "developers.google.com/custom-search/v1/overview"),
        "google_cse_cx": ("Google Programmable Search engine ID (cx) - set to search the whole web",
                          "programmablesearchengine.google.com"),
        "serpapi_key": ("SerpAPI - Google results + Google Lens reverse image search", "serpapi.com (free tier)"),
        "fortnite_api_key": ("Fortnite-API - finds Epic Games (and linked PlayStation/Xbox) accounts by name",
                             "dash.fortnite-api.com (free)"),
        "spotify_client_id": ("Spotify app client id - reads Spotify profiles (name, picture)",
                              "developer.spotify.com/dashboard > Create app (free)"),
        "spotify_client_secret": ("Spotify app client secret", "Same app's settings page"),
        "dehashed_api_key": ("DeHashed - leaked records (names, usernames, phones, addresses, IPs) by email, username, "
                             "phone, name, IP or domain", "dehashed.com > API (paid credits)"),
        "snusbase_api_key": ("Snusbase - leaked records by email, username, name, IP or domain", "snusbase.com (paid)"),
        "leaklookup_api_key": ("Leak-Lookup - which breaches hold an email, username, phone, IP or domain", "leak-lookup.com > Account > API (free)"),
        "breachdirectory_api_key": ("BreachDirectory - which breaches hold an email, username or phone",
                                    "rapidapi.com/rohan-patra/api/breachdirectory (free tier)"),
        "leakcheck_api_key": ("LeakCheck Pro - full leaked records per breach (the public check needs no key)",
                              "leakcheck.io > API (paid plans)"),
        "intelx_api_key": ("Intelligence X - leaks, pastes and dark-web documents mentioning a target",
                           "intelx.io > Account > Developer (free key: 'free.intelx.io' tier)"),
        "opencorporates_api_token": ("OpenCorporates - company registries worldwide", "opencorporates.com/api_accounts/new"),
        "companies_house_api_key": ("UK Companies House - companies and officers (people)", "developer.company-information.service.gov.uk"),
        "dvla_api_key": ("DVLA - British vehicles by number plate", "developer-portal.driver-vehicle-licensing.api.gov.uk (free)"),
        "vegvesen_api_key": ("Statens vegvesen - Norwegian vehicles by number plate", "vegvesen.no > API for kjøretøyopplysninger (free)"),
        "opensky_client_id": ("OpenSky client id - an aircraft's flights over the last month", "opensky-network.org > Account > API client (free)"),
        "opensky_client_secret": ("OpenSky client secret", "Same page as the client id"),
        "picarta_api_key": ("Picarta - online AI photo geolocation (where was this picture taken?)",
                            "picarta.ai > API (free trial on request)"),
        "courtlistener_token": ("CourtListener token - US court opinions & dockets naming a person",
                                "courtlistener.com > sign up (free) > Profile > API"),
        "opensanctions_api_key": ("OpenSanctions - sanctions / PEP screening", "opensanctions.org/api"),
        "otx_api_key": ("AlienVault OTX - passive-DNS subdomains", "otx.alienvault.com (free account)"),
        "ipinfo_token": ("ipinfo.io - more IP geolocation detail", "ipinfo.io/signup"),
        "numverify_api_key": ("numverify / APILayer - live phone carrier lookups", "numverify.com"),
        "wigle_api_name": ("WiGLE API name - Wi-Fi network (BSSID/SSID) geolocation", "wigle.net/account"),
        "wigle_api_token": ("WiGLE API token", "wigle.net/account"),
    },
    "Logins & sessions": {
        "facebook_c_user": ("Facebook 'c_user' cookie - people search by name, full profiles (work, school, city)",
                            "Log in on facebook.com > DevTools (F12) > Application > Cookies > c_user"),
        "facebook_xs": ("Facebook 'xs' cookie (pairs with c_user)", "Same place as c_user"),
        "linkedin_li_at": ("LinkedIn 'li_at' cookie - people search by name, full profiles without the authwall",
                           "Log in on linkedin.com > DevTools (F12) > Application > Cookies > li_at"),
        "instagram_sessionid": ("Instagram 'sessionid' cookie - user search, full profiles, hidden contact info "
                                "(Toutatis), posts",
                                "Log in on instagram.com > DevTools (F12) > Application > Cookies > sessionid"),
        "x_auth_token": ("X/Twitter 'auth_token' cookie - more reliable profile/tweet access",
                         "Log in on x.com > DevTools (F12) > Application > Cookies > auth_token"),
        "x_ct0": ("X/Twitter 'ct0' cookie (pairs with auth_token)", "Same place as auth_token"),
        "reddit_client_id": ("Reddit app client id - profile, subreddits, activity-hour timezone",
                             "reddit.com/prefs/apps > create 'script' app"),
        "reddit_client_secret": ("Reddit app secret", "Shown on the same app page"),
    },
    "Local search": {
        "browser_engine": ("Which browser Panoptes drives for searches, bot walls, captchas and the Browser tab",
                           "auto (default): the Panoptes browser when installed (Settings > Components), otherwise "
                           "Chrome, Edge or Brave on this computer; panoptes: always the Panoptes browser; system: "
                           "always your own browser program (Panoptes still uses its own separate profile)"),
        "open_links": ("Where links Panoptes found open when you click them",
                       "panoptes (default): the app's Browser tab; system: your default browser. Right-click any "
                       "link for the other one"),
        "local_search": ("Search through a browser on this computer - no API key, no monthly limit; uses this "
                         "computer's CPU and memory instead",
                         "auto = when no search key is set or the API runs out; first = before any API (saves "
                         "quota); off = never"),
        "browser_window": ("How the local browser runs",
                           "hidden (default): a real browser window that starts minimized on the taskbar - search "
                           "engines treat it like any browser, so far fewer captchas; visible: on screen; headless: "
                           "no window at all (lightest, but engines spot it and ask for captchas more often)"),
        "captcha_help": ("When a search engine asks for a captcha",
                         "ask (default): the browser window comes on screen and waits up to 2 minutes for you to "
                         "solve it, then minimizes again - the browser remembers it; skip: rest that engine and use the "
                         "others"),
        "browser_extensions": ("Extensions to load into the local browser, e.g. a captcha solver you trust",
                               "Folders of unpacked extensions, separated by ; (chrome://extensions > Developer mode "
                               "shows where an installed one lives). Loaded only into the Panoptes browser (Settings > "
                               "Components) - never into Chrome, Edge or Brave installed on this computer"),
        "browser_path": ("Browser to use for local search (default: the first Chrome, Edge, Brave, Chromium or "
                         "Vivaldi found)", "Full path to the browser's program file"),
    },
    "Memory": {
        "web_cache": ("Reuse pages fetched in the last day",
                      "on (default): the same page isn't asked for again, so repeats are faster and hit fewer rate limits; "
                      "off: always fetch. Pages fetched with a login or an API key are never stored"),
        "evidence_vault": ("Keep a copy of the page each finding was read from",
                           "on (default): with its time and SHA-256, so a report holds up when the page is gone; off: no "
                           "copies"),
        "memory_links": ("Point out identifiers that also appear in your other cases",
                         "off (default) or on. `panoptes memory find` looks one up either way"),
    },
    "Network": {
        "proxy": ("HTTP/SOCKS proxy for all requests", "e.g. http://127.0.0.1:8080"),
        "tor_proxy": ("Tor SOCKS proxy - enables .onion scanning (OnionScan-style)",
                      "Run Tor Browser (socks5://127.0.0.1:9150) or tor service (socks5://127.0.0.1:9050)"),
        "default_region": ("Default country for phone numbers without +prefix", "e.g. US, GB, DE"),
    },
}
KNOWN_KEYS: dict[str, str] = {k: v[0] for group in KEY_GROUPS.values() for k, v in group.items()}
# Fields with a fixed set of values (shown as a drop-down; the first value is the default).
CHOICES: dict[str, tuple[str, ...]] = {"browser_engine": ("auto", "panoptes", "system"),
                                       "open_links": ("panoptes", "system"),
                                       "local_search": ("auto", "first", "off"),
                                       "browser_window": ("hidden", "visible", "headless"),
                                       "captcha_help": ("ask", "skip"),
                                       "web_cache": ("on", "off"), "evidence_vault": ("on", "off"),
                                       "memory_links": ("off", "on"), "bell": ("on", "off")}
# Logins where a separate throwaway account is strongly recommended: automated lookups can get an account
# rate-limited, checkpointed or banned, and the account is visible to the site as the one doing the looking.
BURNER_KEYS = {"facebook_c_user", "facebook_xs", "linkedin_li_at", "instagram_sessionid", "x_auth_token", "x_ct0"}
# Dedicated login fields -> (site, cookie names). Sent only to that site, like every saved login.
SITE_COOKIES = {"facebook.com": (("c_user", "facebook_c_user"), ("xs", "facebook_xs")),
                "linkedin.com": (("li_at", "linkedin_li_at"),)}
SECRET_KEYS = {k for g in ("API keys", "Logins & sessions") for k in KEY_GROUPS[g]}


class Config:
    def __init__(self, values: dict[str, str] | None = None):
        self._values: dict[str, str] = dict(values or {})

    @classmethod
    def load(cls) -> "Config":
        values: dict[str, str] = {}
        if CONFIG_FILE.exists():
            try:
                with CONFIG_FILE.open("rb") as fh:
                    values = {k: str(v) for k, v in tomllib.load(fh).items()}
            except (OSError, tomllib.TOMLDecodeError):
                values = {}
        return cls(values)

    def get(self, key: str, default: str | None = None) -> str | None:
        env = os.environ.get(f"PANOPTES_{key.upper()}")
        if env:
            return env
        value = self._values.get(key)
        return value if value else default

    def set(self, key: str, value: str | None) -> None:
        if value:
            self._values[key] = value
        else:
            self._values.pop(key, None)

    def items(self) -> dict[str, str]:
        return dict(self._values)

    def save(self) -> None:
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        lines = ["# Panoptes configuration\n"]
        for key, value in sorted(self._values.items()):
            escaped = value.replace("\\", "\\\\").replace('"', '\\"')
            lines.append(f'{key} = "{escaped}"\n')
        CONFIG_FILE.write_text("".join(lines), encoding="utf-8")
