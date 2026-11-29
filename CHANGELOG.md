# Changelog

## 1.1.0

- **A browser that stays out of the way.** On Windows the local browser has no taskbar button or Alt-Tab entry
  and sits off-screen. It closes cleanly, so no "Restore pages?" bubble appears. In the app, a captcha is a
  small "Solve now / Skip" prompt in the status bar, and the browser only comes on screen if you click Solve
  (it skips after 60 seconds). The terminal shows the browser straight away.
- **Through bot walls.** Account checks that hit Cloudflare, DDoS-Guard, Incapsula or PerimeterX instead of the
  site are re-checked in the local browser by the new `walled-accounts` source (up to 12 sites per handle). It
  runs alongside profile reading. Reading a found profile's page uses the browser the same way, and a walled
  site is no longer mistaken for a dead one.
- **New sources:** `fediverse` (the handle on 18 of the biggest Mastodon servers: name, bio, profile links,
  join date, followers) and `proton` (whether an email is a Proton Mail account, and when it was created).
- **"What Panoptes checked."** Every search ends with a plain-language summary among the insights: sources and
  checks run, web queries and the engines used, captchas and bot walls met, sources that failed, and what
  would find more.
- **Captchas.** The local browser now runs as a real browser window parked off-screen instead of headless, which
  search engines challenge far less often. When an engine does ask, the window comes on screen, waits up to two
  minutes for you to solve it, then hides again; the solved state stays in Panoptes' browser profile. If nobody
  answers, Panoptes stops asking for the rest of that search and uses the other engines. Queries are paced with
  a human-like rhythm. Settings > Local search: `browser_window` (hidden / visible / headless), `captcha_help`
  (ask / skip) and `browser_extensions`, which loads extension folders you choose (such as a captcha solver).
- **Web search no longer dies on big searches.** Queries waiting for a free browser tab count as activity, so the
  watchdog no longer stops web search after four quiet minutes. Identical queries from several sources run once,
  and accent variants of a name share one answer. With only the local browser, social discovery sends 11 queries
  per target instead of 23.
- **Confidence that matches the evidence.** An exact handle found on a site that rejects a random name is 90%
  (95% from two databases). An exact full name of three or more parts is 75%, partial or crowded matches 50%.
  A Steam persona exactly matching the handle, with few others using it, is 75%.
- **A fuller, cleaner profile.** Facts that sources kept inside a finding's data (display name, location,
  employer, school, headline, bio, join date, website) are now profile items. Each account shows what its own
  page says beneath it (user ID, name, place, picture, join date...), in the tree and in the details pane.
  Guessed handles that nothing has tied to the subject go to Unverified leads instead of the main sections. A
  handle counts as shared by different people only when the names on it differ beyond the handle's own words
  and beyond the subject's name.
- **Breaches.** New `dehashed`, `snusbase`, `leakcheck-pro` and `intelx` sources (each with its own key) read
  leaked *records*: the name, username, phone, address and IP stored next to an email, handle, name, phone, IP
  or domain. Each becomes a finding, and identifiers become pivots. `comb-username` finds email addresses in
  breach compilations whose user part is the exact handle. Have I Been Pwned also lists pastes. Hudson Rock
  reports infostealer exposure for domains. Passwords and hashes are never shown or stored.
- **Graph.** Pans freely at any zoom, with no walls. Clicking a dot shows what it is (title, value, link,
  confidence, sources and details) in a card over the graph.
- Targets that differ only in accents are searched once.
- **Local search: no API key, no monthly limit.** Panoptes can search the web through a Chrome, Edge, Brave,
  Chromium or Vivaldi browser already on the computer, using its own profile in `~/.panoptes/browser`. It
  speaks the DevTools protocol itself, so there's nothing extra to install. Queries spread over Brave Search,
  DuckDuckGo, Startpage, Bing and Google in parallel tabs (1 tab on Feather/Light up to 8 on Ultra). Images,
  fonts and trackers are blocked to keep it light. Each engine is rested if it shows a captcha, and an engine's
  own footer links are never passed off as results. Settings > Local search: `auto` (default: used when no search
  key is set, or when the API fails or runs out), `first` (before any API, to save quota) or `off`;
  `browser_window = visible` lets you solve a captcha once.
- **People search with a burner login.** `facebook-search` and `linkedin-search` run the sites' own people
  search in the local browser with a saved login: every matching profile with city, employer, school and
  headline. `instagram-search` uses Instagram's user search with a sessionid. With a login, `facebook` and
  `linkedin` also read profiles past the login wall (Facebook intro, LinkedIn top card and About). All results
  are name matches at low trust until the place, face and picture cross-checks tie them to the subject.
- **Settings: Facebook and LinkedIn have their own login fields** (`facebook_c_user` + `facebook_xs`,
  `linkedin_li_at`), like Instagram and X. "Any other site" stays for everything else. Every field where a
  throwaway account is strongly recommended is marked "use a burner account".
- **Faster.** Pivots start the moment their parent's search finishes, instead of waiting for the slowest
  entity at the same depth. A host that refuses connections three times in a row is skipped for three minutes
  instead of costing a connect timeout per request. Account discovery learns which sites never answer: within a
  search they get no slow second pass for the next username, and across searches a site unreachable three times
  running is rested (re-tried every sixth search; never rested in the `full` scope). Web-search queries for an
  entity run in parallel.
- **Deeper search.** With a search key or the local browser, social discovery runs a query per platform
  (22 networks) instead of three grouped ones, and web search adds handle, gaming, document, CV and
  contact-detail queries. The new `web-correlate` source runs after the accounts are in and combines what's
  established: handle + real name, name + handle, name + home town, email + name. That finds pages about this
  person rather than namesakes. Social discovery keeps only profile-shaped URLs, not posts, videos or pins.
- **Profile.** A new first branch in the results list merges every finding across every searched entity into
  one sorted profile: identity, insights, contact, places, accounts, profile details, associates, work, photos,
  exposure, activity, a timeline, web mentions, infrastructure, files, leads and unverified leads. The same fact
  found through different entities or sources becomes one item with all of its sources. Also in the Overview
  (as a dossier), the HTML and JSON exports, the terminal summary and `panoptes cases profile <id>`.
- **Live profile and graph.** Both build while the search runs and settle when it finishes. The graph keeps
  existing nodes in place and your zoom, so it grows instead of jumping.
- **Resource profiles Feather and Ultra.** Feather runs a trickle of requests at idle priority; Ultra runs up
  to 400 parallel requests at raised priority. Same checks and results at every level.
- **macOS support.** Ready-to-run `Panoptes-macos-arm64.dmg` and `Panoptes-macos-x64.dmg`, `install.sh` for
  source installs (adds `~/Applications/Panoptes.app`), Homebrew Tor and exiftool are found automatically.
- **No-login social lookups.** `facebook` (a username's public page: real name, user ID, photo; for a full name
  the usual vanity URLs, kept only when the page shows that exact name), `linkedin` (public profiles: name, city,
  job titles, employers, schools, photo, About), `steam` (community search by persona *or* real name, with real
  name and location), Instagram falls back to the public profile page when its API is throttled.
- **Gaming:** `gaming` reads FACEIT (country, time zone, linked Steam account, in-game names), speedrun.com
  (location, linked Twitch/YouTube/X) and Epic Games / PlayStation / Xbox names through Fortnite-API (free
  `fortnite_api_key`). Supercell, Xbox Live and PlayStation Network have no public lookup without a login.
- **Email → identity:** `email-identity` turns an email into its Duolingo username, name and join date.
- **Social discovery:** `social-discovery` searches engines restricted to social networks, so a name, handle or
  email finds the Facebook / Instagram / LinkedIn / TikTok / X / YouTube / Reddit / Steam profiles showing it.
- **Search that works without a key.** Bing's free RSS feed (the only keyless engine before) stopped returning
  results. A new search layer tries DuckDuckGo, Mojeek, Startpage, Yahoo and Bing in turn, rests any engine that
  blocks automated queries, caches results, and records an insight when search was limited. A free Brave Search
  key is now the recommended setting.
- **Smarter matching.** A name-match account whose location agrees with the subject's is corroborated; the same
  name with and without accents is one entity; site boilerplate ("Check out x's GIFs on Tenor") is recognised by
  comparing with the site's page for a random username; a site's own name ("Twitch") is never taken as an alias.
- **Profile:** accounts are grouped into Social, Gaming, Developer & tech and Other, and merged by platform +
  handle (one GitHub account however many URLs and sources found it). Email registrations show the service
  instead of its API host name. Wikidata follows Wikimedia's API etiquette (no more rate-limit crashes).
- An insight lists sources that were skipped for a missing key.
- **New sources:** `name-directory` (accounts whose display name matches a full name: GitHub, Bluesky,
  Mastodon), `wikidata` (structured facts and verified handles), `profile-history` (Wayback history of every
  found account), `dev-registries` (crates.io, Codeberg, Gitea), `reverse-ip` (co-hosted domains).
- **GitHub commit time zone** and local commit hours, read from the author's own git clock.
- **Correlation:** a single time-zone estimate fused from every clock signal (with a mismatch warning), and
  close associates seen on two or more platforms.
- **Windows taskbar** shows the Panoptes icon instead of Python's (per-window AppUserModel identity).
- **Settings** scroll, fit the screen, can be searched, and show which keys are set.
- Unit tests (`tests/`) run in CI on Windows, macOS and Linux.

## 1.0.1

- Ready-to-run downloads: `Panoptes-windows-x64.zip` and `Panoptes-linux-x64.tar.gz` contain the
  desktop app, the terminal tool and a private Python runtime. Nothing else to install.
- Windows: `Panoptes.exe` (desktop) and `panoptes-cli.exe` (terminal), plus `Add shortcuts.cmd`.
- Linux: `panoptes-gui` and `panoptes` launchers, plus `install.sh` for a menu entry and PATH links.
- The desktop app now depends on PySide6-Essentials instead of the full PySide6, which makes every
  install much smaller.

## 1.0.0 - first public release

- Panoptes is now public, open source under the GPL-3.0, and free forever.
- Linux support: `install.sh` installs into its own virtual environment, adds the `panoptes` and
  `panoptes-gui` commands and an applications-menu entry.
- Built-in Tor now uses the system `tor` binary on Linux and macOS (private instance, private torrc).
- The Light resource profile lowers process priority on Linux too (`nice`).
- CI checks every change on Windows and Linux.

## 0.5

- **Trust model.** Every lead carries a trust score inherited from the evidence that produced it. Guesses
  (generated usernames, single-token aliases, unverified emails) are listed but not followed unless something
  independent ties them to the subject, so a common first name or nickname can't drag in strangers.
- **Site logins for anything.** Sites that hide profiles behind a login (Facebook, LinkedIn, …) are listed after
  each search. Paste a burner account's browser cookie per site in *Settings > Logins & sessions* (or
  `panoptes login add facebook.com "<cookie>"`). Each cookie is only ever sent to its own site.
- **Built-in Tor.** Dark-web search (Torch, Haystak, Ahmia's onion service) and OnionScan work immediately.
  Panoptes uses a running Tor Browser / tor service, or downloads the official Tor Expert Bundle once and
  runs it privately.
- **Public records:** US sex-offender registries (NSOPW + state registries), Federal Bureau of Prisons inmates,
  NPI healthcare providers (with practice addresses), FINRA BrokerCheck / SEC advisers, CourtListener court
  records (free token), ICIJ Offshore Leaks, USAspending, plus pre-filled US people-search lookups. US-only
  registries are skipped automatically when the subject is clearly elsewhere. Name matches stay low-confidence
  unless they line up with a place already tied to the subject.
- **Addresses.** Street addresses found in registrations, registries, profiles or photos appear in the
  overview. Network-operator, registrar and privacy-proxy addresses are excluded.
- **Resource profiles:** Light / Balanced / Heavy (`--profile`, or the *Resources* box). Light caps workers
  and image analysis and lowers process priority so you can keep working. It runs slower but checks the same
  sites, so it finds the same results.
- **Stopping keeps the results:** *Stop* still builds the full overview from everything found so far.
- **Images:** where-was-this-taken verdict for every image (GPS > written coordinates > OCR'd addresses >
  landmarks > AI estimates). Online visual geolocation via Picarta (`picarta_api_key`) or Claude vision;
  GeoCLIP is used only if you install it yourself (`pip install geoclip`, ~2 GB, offline). Image-match details
  show the matched image.
- **Service joins:** "email registered on Spotify/X/…" plus a matching handle → the likely profile URL.
- **More sites:** LinkedIn, Facebook, Quora, VK, OK.ru, Etsy, … and 45+ more adult/creator/link-in-bio
  platforms (1,645 standard / 11,640 full sites with `--nsfw`). Graph nodes can no longer be dragged.

## 0.4

- **Faster first results.** Sites are checked most-likely-first (learned from past searches). A quick
  7-second pass streams hits within seconds, then a thorough pass re-checks the slow and blocked sites.
  Sites that "find" any username are remembered and skipped from then on.
- **No more starvation.** Every source gets its own connection budget, and bulk scans share a ceiling, so
  GitHub and breach lookups can't be squeezed out by an 11,000-site scan.
- **Shared-handle awareness.** If a username belongs to several different people (conflicting real
  names), Panoptes only follows leads from accounts that are corroborated as the subject's.
- **Platform intel:** Duolingo, Codewars, LeetCode, Codeforces, Lichess, Twitch, Docker Hub, Minecraft,
  Roblox, Bluesky, YouTube, Steam, npm, Gravatar and GitHub GPG/SSH keys contribute real names,
  locations, emails, avatars and links.
- **Email from a username:** guesses likely addresses and verifies them via Gravatar, Spotify and Duolingo.
  A guess is only followed when something ties it to the person (e.g. Duolingo returns this exact username).
- **Aliases & likely location:** display names that differ from the handle are tracked and followed when
  repeated. A "Likely country / city" is built from every location signal on the subject's own accounts.
- **Names, news & public records:** search-engine dorks (Brave / Google / SerpAPI with a key, Bing
  otherwise), Google News + GDELT, Wikipedia, ORCID, OpenAlex, Interpol, FBI wanted, US FEC donations.
  When a real name is established (≥90% or corroborated) it is searched too.
- **Images:** OCR (coordinates from Google Earth screenshots, signs, addresses, handles), automatic ExifTool,
  reverse image search that geolocates recognised landmarks, and optional **Claude vision** geolocation
  (`anthropic_api_key`). Selected findings show their images in the Details tab.
- **Maltego-style graph:** category clusters, drag/zoom, click to inspect, right-click transforms that
  extend the open case.
- **Target type `all`** tries every plausible reading of the input. Mixed-case usernames are re-checked in lowercase.
- **More sites:** +curated adult/creator, payment, gaming and dev-registry platforms (11,560 unique sites,
  180+ NSFW with `--nsfw`).
