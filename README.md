<p align="center"><img src="packaging/panoptes.svg" width="96" alt="Panoptes eye"></p>

<h1 align="center">Panoptes</h1>

<p align="center"><b>One search. Every source. Merged, verified, followed.</b><br>
A free and open source OSINT tool for Windows, macOS and Linux.</p>

<p align="center">
<a href="https://panoptes.terrint.com">Website</a> ·
<a href="https://github.com/Terrint-Creations/Panoptes/releases/latest">Download</a> ·
<a href="#install">Install</a> ·
<a href="CONTRIBUTING.md">Contribute</a> ·
<a href="https://panoptes.terrint.com/#join">Join the project</a>
</p>

---

In Greek myth, Argus Panoptes was a giant covered in eyes who used them to watch and see
everything. His name means all-seeing. This tool is built the same way: many eyes, each one an
OSINT technique, all looking at the same subject at once.

Panoptes combines original code with the ideas and data behind well known open source OSINT tools
(Sherlock, WhatsMyName, Maigret, Holehe, user-scanner, PhoneInfoga, theHarvester, SpiderFoot and many more). It
doesn't just run them side by side. It re-implements and merges what they do so they cover each
other's blind spots: one search fans out to every relevant capability, duplicate results are merged,
findings are cross-checked, each one gets a confidence score, and new leads are followed
automatically. Everything ends up in one case you can explore, graph and export, and in one **profile** of the
subject that builds itself live while the search runs.

Use it as a desktop app or from the terminal.

## Free forever

Panoptes is free and open source software, released under the
[GNU General Public License v3.0](LICENSE). It will never have a paid tier, a premium edition or a
locked feature. Anyone can use it, study it, change it and share it, and anyone can fork it and take
it in their own direction. The GPL keeps every published version of Panoptes and its derivatives
open for everyone who comes after.

## Install

**Ready-to-run apps** (no Python or anything else needed). Download from
[panoptes.terrint.com](https://www.panoptes.terrint.com/#download) or the
[latest release](https://github.com/Terrint-Creations/Panoptes/releases/latest):

| | Download | Run |
|---|---|---|
| **Windows 10/11** (x64 / ARM) | `Panoptes-Setup-windows-x64.exe` / `-arm64.exe` | Run the installer (per user, no admin), then open Panoptes from the Start Menu. Tick the PATH option for `panoptes-cli` in a terminal. No-install option: `Panoptes-windows-x64.zip` / `-arm64.zip`. |
| **macOS 11+** (Apple Silicon / Intel) | `Panoptes-macos-arm64.dmg` / `Panoptes-macos-x64.dmg` | Drag Panoptes into Applications. Terminal: `Panoptes.app/Contents/MacOS/panoptes-cli`. |
| **Linux** (x86-64 / ARM64) | `Panoptes-linux-x64.AppImage` / `-arm64.AppImage` | `chmod +x` it, then double-click it (desktop) or run `./Panoptes-linux-x64.AppImage search jdoe42`. `--install` adds a menu entry and `panoptes` on your PATH. Folder version: `Panoptes-linux-x64.tar.gz` / `-arm64.tar.gz`. |

Each download contains only the app and a private Python runtime. Windows may show a SmartScreen
warning the first time because Panoptes isn't code-signed: choose *More info*, then *Run anyway*.
Every download is scanned with Microsoft Defender and ClamAV before it is published (a detection stops the
release), and `SHA256SUMS.txt` in each release lists its checksums: compare with
`Get-FileHash Panoptes-Setup-windows-x64.exe` or `sha256sum`. Only download Panoptes from this repository's releases or
panoptes.terrint.com. See [SECURITY.md](SECURITY.md) if your antivirus flags it.
Panoptes isn't notarized by Apple yet: the first time, Control-click it in Applications and choose *Open*.
For the dark-web sources, install the Tor component (Windows: Settings > Components), install Tor with your
package manager (`sudo apt install tor`, `brew install tor`), or keep Tor Browser running.

**From source.** Needs Python 3.11 or newer. Clone this repository, then:

- Windows: double-click `install.bat`. It installs Panoptes into your Python, builds a small
  `Panoptes.exe` launcher and adds Desktop and Start Menu shortcuts.
- Linux and macOS: run `./install.sh` (or `./install.sh --minimal` for the terminal only). It uses its own
  virtual environment in `~/.local/share/panoptes` and adds an applications-menu entry (on macOS, a
  `Panoptes.app` in `~/Applications`).

**Any platform, by hand**

```bash
python -m pip install ".[all]"      # or ".[gui]" for just the desktop app, or "." for the terminal only
panoptes update                     # download and merge the site databases (refreshed weekly)
```

Optional extras: `gui`, `email` (Holehe), `scan` (user-scanner), `phone` (Ignorant), `faces`, `ocr`, `ai`, `all`.

## Capabilities

| Capability | Merged from / inspired by |
|---|---|
| **Username → accounts** | Sherlock + WhatsMyName + Maigret + social-analyzer databases → ~11.4k-site catalog. Every database's rule votes on each site, and a random-username check removes false positives |
| **Site discovery** (deep search) | Links on found profiles that contain the username become new site templates. They're validated, checked for every username in the case, and **saved so future searches check them too** |
| **Alt-account finder** | Variations of the handle (and name-based handles) on the same platforms. Reported only with evidence: same picture, an explicit @mention, the same bio link |
| **Profile deep-parse** | Blackbird/Maigret-style page metadata; Keybase proofs, Mastodon, HN, GitLab, Dev.to, Chess.com APIs; Linktree-style link pages |
| **X / Twitter** | twint forks / birdwatcher: profile, recent tweets, who they mention, shared links, posting-hour timezone (no login; cookies optional) |
| **Profiles behind a username** | user-scanner: some 2,300 checks that read name, place, age, links and join date, each hit re-checked with a made-up name |
| **Profiles in Asia and Eastern Europe** (original) | Qiita, note, Zenn, Hatena, Ameba, Velog, Naver Blog, Tistory, Brunch, V2EX, Bangumi, Luogu, PIXNET, Plurk, CodeChef, GeeksforGeeks, HackerEarth, Habr, Pikabu, DOU and more |
| **Links** | Unfurl-style: when a post was made, read from its ID (also when deleted), who posted it, where short links lead, Discord inviters, page authors and dates |
| **Tracking IDs & ad accounts** | Other sites with the same Analytics, Tag Manager or AdSense ID, and the legal name Google pays for a site's ads |
| **ID numbers & IBANs** | ID numbers of 45 countries (birth date, sex, place of issue) and bank accounts, read on this computer only |
| **Instagram** | Toutatis + Instaloader: profile, business contacts, post locations/mentions/tags; with a session, hidden contact fields + obfuscated recovery email/phone |
| **TikTok, Telegram, Reddit** | Public profile parsing; Reddit (app keys) adds top communities and an activity-hour timezone |
| **Email → accounts** | Holehe (121 modules) + user-scanner (about 60 more sites) + Blackbird email checks; Gravatar, GitHub, PGP keyservers, public Google Calendar (GHunt-style) |
| **Descriptions** | Type what you know in your own words; exact identifiers are searched, loose clues (first name, town, school, hobby, age, partial email) are searched together and every candidate is ranked against them |
| **Competitions & hobbies** | Chess (FIDE, US Chess), Go, World Cube Association, trail running (UTMB), powerlifting, speed skating, Olympians, professional athletes (TheSportsDB), iNaturalist, plus searches by field: sport, competitions, school and research, hobbies, work |
| **Phone** | PhoneInfoga + Moriarty: numbering-plan analysis, **Ignorant** (Instagram / Snapchat / Amazon registration), numverify, search leads |
| **Breaches & leaks** | HIBP + XposedOrNot + LeakCheck + Hudson Rock infostealer logs + COMB (presence only, passwords never stored) |
| **Reverse image search** | Yandex (URL or uploaded file - **local photos are sent to Yandex**; turn off with `--no-reverse-image`), Google Lens via SerpAPI, plus TinEye / Bing / PimEyes / FaceCheck.ID / Search4faces / Lenso links |
| **Facial recognition** | Local OpenCV YuNet + SFace: faces in target photos matched against every collected profile picture |
| **Avatar matching** | Perceptual hashes link accounts that use the same picture, even under different usernames |
| **File & image metadata** | ExifTool-style EXIF/GPS, PDF/Office authors, hashes; full `exiftool` dump if installed |
| **GEOINT** | GEOINT toolkits / Geo-Sleuth / SunCalc: geocoding, nearby landmarks, time zone, elevation, sun position & shadows, historical weather at a photo's capture time, satellite/street-level links, WiGLE Wi-Fi geolocation |
| **Companies & power networks** | OpenCorporates, GLEIF, SEC EDGAR, UK Companies House (officers + appointments), OpenSanctions, LittleSis (the data behind **Oligrapher**) |
| **National company registers** (original) | Iceland, Norway, Denmark, Finland, France, Czech Republic, Slovakia, Estonia and Latvia, free: address, founding date, website, board, managers and beneficial owners (birth month, share). The subject's own roles are picked out; France and Latvia also list every company a person runs |
| **US homes by owner** (original) | Land registers of 12 whole states and 9 large counties or cities by owner's name: address, where the owner's post goes, co-owner, value, year built |
| **US city and state records** (original) | 60 open tables by name: payrolls, pensions, businesses and their officers, notaries and other licences, donors, permits, jail bookings, births, marriages, deaths |
| **Registers worldwide** (original) | Israel, Australia, New Zealand, Singapore, Hong Kong, Taiwan, India, Japan, Brazil, Colombia, Canada and Ireland: licences, company directors, charity officers, candidates, public pay, burials |
| **Education** (original) | Degrees and jobs (ORCID, Wikidata), theses worldwide (OpenAIRE, Germany, France, Sweden, Japan), Polish academics, US doctors' medical schools, research grants, 70,000 school yearbooks |
| **Broadcasts, print & family trees** (original) | TV news subtitles, radio transcripts, books, magazines and directories (Internet Archive), Dutch and German newspapers, WikiTree |
| **Certificates & licences** (original) | Credly and freeCodeCamp by username; trade and professional licences, exams and apprenticeships in eight US states, Canberra and Iceland by name |
| **Courts, prisons & sanctions** (original) | US arrests, jails, Texas prisons, disciplinary decisions and Justice Department announcements, US and UN sanctions, health programme exclusions, disqualified UK directors; each marked as arrest, charge, conviction or decision |
| **Names in every alphabet** (original) | Cyrillic, Greek, Hebrew, Arabic, Chinese, Japanese, Korean, Georgian and Armenian names are compared as written and searched in Latin letters too |
| **Icelandic licences** | Current and cancelled travel agency and day tour licences, trade names, air operator certificates, flight training organisations and driving schools |
| **Icelandic land and city records** | HMS addresses, land numbers and parcel areas. Reykjavík building districts, conservation records, institutions, sports facilities, parks, named buildings, heritage sites and public art |
| **Icelandic races, trademarks and patents** | Race results since 2013 by name, with birth year and club; marks, patents and designs by owner or inventor |
| **Address registers abroad** | Norwegian and Dutch parcel references, French address identifiers, UK postcode districts and US Census street ranges |
| **UK fishing fleet** | Both monthly vessel lists, searchable by exact vessel name, port number or registry number |
| **Reykjavík Marathon** | Provisional marathon, half marathon and 10 km result listings. A name match remains a lead |
| **US open records** (original) | By name: company officers and agents (New York, Colorado, Oregon, Connecticut), health licences with birth year (Washington State), Chicago business owners, Chicago and New York City employees |
| **Directories** (original) | Iceland, Sweden, Norway, Denmark, Finland, Switzerland, Germany and Canada, by name or number: listed numbers, street address, title, email. In Sweden also the birth date, household and every vehicle the person owns |
| **Who is at an address** (original) | Residents (Iceland, Sweden, Norway, Switzerland), companies registered there (Iceland, Norway, Britain, France, Czechia), home sales (Iceland, England and Wales) and owners in US open data. A person's found addresses are checked the same way |
| **US people search** | Reverse email and phone lookups, and names of US subjects: aliases, birth month, addresses, relatives (ThatsThem, in the local browser) |
| **Code search** | Where an email or uncommon handle appears in public code (grep.app); `Name <email>` lines become name leads |
| **Domains** | Amass/Subfinder (9 passive datasets + brute force + AXFR + resolution), theHarvester/Photon/Metagoofil crawling + document metadata, gau historical URLs, dnstwist lookalikes, TLS, tracking IDs, Shodan favicon hash |
| **IPs** | 3-provider geolocation vote, RDAP, Shodan InternetDB, reverse DNS, Tor / GreyNoise / DNSBL / RIPEstat, Stop Forum Spam, SANS ISC |
| **Dark web** | OnionScan-style .onion audits through Tor (status pages, open dirs, clearnet leaks, tracking IDs, wallets) + Ahmia index search |
| **Namechk** | Registered domains named after the username |
| **Crypto** | Wallet activity on Bitcoin, Ethereum and other chains, OFAC sanctions check, ENS / Farcaster / Lens identities |
| **Domain & company exposure** | Breaches of the site itself, ransomware leak-site claims, infostealer exposure, OTX and urlscan reports, mail and web security posture |
| **Community profiles** (original) | 20 more platforms and archives through their public APIs: Reddit archive, Wikimedia, OpenStreetMap, Stack Overflow, Hugging Face, Kick, PyPI (with package authors), Scratch, Hypothesis and others |
| **Interest profiles** (original) | Kaggle, CodeChef, DMOJ, Manifold, Monkeytype, TETR.IO, Online-Go, Bandcamp, Mixcloud, Audius, ListenBrainz, Untappd, PeerTube and Fandom: name, town, employer, bio and linked handles |
| **Software authors & call signs** (original) | Hex.pm, MetaCPAN, RubyGems, NuGet, AUR, Puppet Forge, Bitbucket, and US amateur radio licences |
| **Boats, homes, owners** | From a name alone: boats and ships (Iceland's whole ship register by owner, Norwegian fishing vessels), aircraft (Iceland, Canada, Australia, Sweden), US lorry owners, home owners, licences and campaign donors, with addresses where the register gives them |
| **History** | Every search of the same subject united in one entry, combinations as their own entries, and what links two subjects |
| **Cars, aircraft, flights** | Number plates and VINs in open registers (Iceland, Denmark, Netherlands, Israel, New York; Norway and Britain with a free key), where a car was inspected or ticketed, aircraft owners, live positions and latest flights, flight routes, people named as aboard well-known flights |
| **Hashes, CVEs, networks, vehicles** | Which known file a hash is, exploited vulnerabilities (KEV, EPSS), AS numbers, VIN decoding and recalls, MAC vendors |
| **Facebook, LinkedIn, Instagram without login** (original) | Public profile pages read like a browser would: real name, Facebook user ID, LinkedIn city / job / employer / school / About, Instagram name and counts. Full names are tried as the usual vanity URLs and kept only on an exact name match |
| **Steam & gaming** (original) | Steam community search by persona or real name (real name, location); FACEIT (country, time zone, linked Steam), speedrun.com, Epic Games via Fortnite-API key |
| **Panoptes browser & Browser tab** (original) | An optional Chromium that only Panoptes uses: searches, bot walls and captchas, shown inside the app (clicks and typing pass through). Links open there, or right-click for your own browser |
| **Components** (original) | Download, compress and remove add-ons (the Panoptes browser, GeoCLIP offline photo geolocation, Tor, ExifTool) from Settings or `panoptes components`. Nothing is downloaded until you ask; each download comes over HTTPS from its publisher, is checked against the publisher's checksum where one is published, and is scanned with Microsoft Defender before it is installed |
| **Local search** (original) | Searches the web through the Chrome / Edge / Brave already on your computer: no API key, no monthly limit, several engines in parallel tabs. Uses some CPU and memory instead of quota |
| **Social discovery** (original) | Search engines restricted to social networks find the profiles that show a name, handle or email: one query per platform with local search or a key, three grouped queries otherwise |
| **People search with a burner login** | Facebook and LinkedIn people search (in the local browser) and Instagram user search find a person by name, with city, employer, school and headline |
| **Through bot walls** (original) | Account checks and profile pages behind Cloudflare-style walls are opened in the local browser (kept minimized) instead of being given up |
| **Fediverse & Proton** | The handle on 18 big Mastodon servers; whether an email is a Proton Mail account and when it was made |
| **Leaked records** | Breaches, pastes and infostealer logs, other addresses that use the same handle, and (with a key) DeHashed / Snusbase / LeakCheck Pro / Intelligence X records. Passwords are never shown or stored |
| **Correlated search** (original) | After the accounts are in, searches the handle with the real name and the name with the home town, which finds pages about this person rather than namesakes |
| **Email → identity** | Duolingo resolves an email to its username, name and join date |
| **Name → accounts** (original) | Searches the user directories that can be searched by *display name* (GitHub, Bluesky, Mastodon) for exact name matches. Low-trust leads until something else ties them to the subject |
| **Wikidata** (original) | Birth date and place, citizenship, occupation, employers, education, family, official website and the verified handles a notable person or organisation uses |
| **Profile history** (original) | The Wayback Machine's oldest snapshot of every found account: when it existed by, and former names, bios and emails since removed |
| **Commit time zone** (original) | Git keeps the author's own clock: the UTC offset and local hours of a person's commits |
| **Developer registries** | crates.io, Codeberg and Gitea profiles (name, location, website, bio, public email, creation date) |
| **Reverse IP** | Other domains on the same server (HackerTarget), skipped for shared hosting |
| **Correlation** | SpiderFoot-style rules: identity summary, severity-rated insights, exposure score; time-zone fusion of every clock signal (commits, calendar, posting hours, phone, places); associates seen on 2+ platforms |
| **Profile** (original) | Every finding across every searched entity merged into one sorted dossier: identity, contact, places, accounts, associates, work, photos, exposure, habits and a timeline. Each item shows how many sources confirm it |
| **Breach explanations** (original) | Each breach says what leaked, where, when, how passwords were stored and how certain that is, from the Have I Been Pwned and XposedOrNot catalogues (no key needed). Passwords are never shown or stored |
| **Cases & export** | Recon-ng-style saved cases; compare two cases or recheck one to see what changed; HTML (with relationship graph), Markdown, JSON, CSV, GraphML for Gephi/yEd, STIX 2.1 for OpenCTI/MISP |

Not included: **Snoop's** site database is deliberately encrypted, so its coverage comes from the
other four open databases instead.

### Cooperative mode (sources helping each other)

Sources publish what they learn to a shared knowledge base, and other sources use it, but only
under strict rules:
- A fact is usable only if **you supplied it**, a source is ≥85% sure of it, or **two independent
  sources** agree on it.
- Facts never create findings. They only raise the confidence of a finding that *independently* contains
  them (e.g. a profile whose bio names the confirmed email). They can also flag a profile whose name
  contradicts the confirmed one, and that profile's leads aren't followed.
- A fact can't corroborate the finding it came from. Every adjustment is recorded on the finding
  (`corroborated_by` / `conflicts_with`).
- Hints flow to sources too: the confirmed name feeds the alt finder, and the subject's country feeds phone parsing.

Turn it off with `--no-coop` or in **Capabilities ▾**.

### Reliability

- Every request has a hard wall-clock deadline, and each site gets a per-host concurrency limit.
- A source that goes quiet for 3 minutes is stopped, and its results so far are kept.
- The GUI shows each running source's elapsed time.
- Everything is logged to `~/.panoptes/logs/panoptes.log` (**Tools ▸ Open log folder**).

## Desktop app

- **Profile**: the first branch of the results list. Every finding across everything searched, merged into one
  sorted profile (identity, contact, places, accounts, associates, work, photos, exposure, habits, timeline,
  unverified leads). It builds live while the search runs, then re-checks itself when the search finishes:
  re-ranks, and moves anything that turned out to be a different person into *Unverified leads*. Click it for
  the dossier view; click an item to see every finding behind it.
- **Graph**: grows live as results arrive. Nodes already on screen stay where they are, and your zoom and
  pan are kept. *Re-layout* starts fresh.
- **Resources**: Feather (lighter than light, idle priority), Light, Balanced, Heavy, Ultra (heavier than
  heavy, raised priority, for the fastest results). Every level runs the same checks and finds the same things.
- **Full investigation…**: fill in everything you know (name, usernames, emails, phones, domains,
  IPs, companies, places, wallets, .onion sites, files and notes), choose capabilities, and launch.
- **Capabilities ▾**: toggle cooperative mode, face recognition, reverse image search, the alt finder,
  site learning and the dark web for quick searches.
- **Overview / Details / Graph**: identity summary and insights, per-finding evidence (incl. what
  corroborated it), and a relationship graph.
- **Tools ▸ Settings** has three scrollable tabs: API keys, **Logins & sessions** (Instagram, X, Reddit + a cookie for any other site) and Network (proxy, Tor). Type in the search box to find a setting; each one shows whether it's set.

## Terminal

```bash
panoptes search johndoe                         # type auto-detected
panoptes search jane@x.com -d 2 -o report.html
panoptes search "40.6892, -74.0445"             # GEOINT for coordinates
panoptes search "Acme Holdings Ltd"             # company
panoptes search "Jane Doe" --exact              # that name only, not Jane Ann Doe (quotation marks in the app)
panoptes search "Jane Doe" -L jdoe_other         # leave out what names jdoe_other (-"jdoe_other" in the app)
panoptes search "山田太郎" "Сергей Петров"        # names in any alphabet
panoptes search "Anna, climbs, around Bergen, born about 1992"   # a description: clues searched together, candidates ranked
panoptes cases brief 3                          # who it most likely is, how sure, who else, what's missing
panoptes search photo.jpg                       # metadata, GPS → GEOINT, faces, reverse search
panoptes investigate                            # interactive full-investigation form
panoptes investigate --name "Jane Doe" -u jdoe -e jane@x.com --company "Acme Ltd" --location "Oslo" -f photo.jpg
panoptes config show / set instagram_sessionid XXXX
panoptes login add linkedin.com "li_at=…"     # any site that needs a login
panoptes search jdoe --profile feather          # barely noticeable (feather | light | balanced | heavy | ultra)
panoptes search jdoe --profile ultra            # as fast as possible
panoptes cases profile 3                        # the merged profile of a saved case (--all, --json)
panoptes cases list | show 3 | export 3 case.stix.json
panoptes history                               # earlier searches, united by what was searched for
panoptes history "Jane Doe" --linked-to "John Roe"   # what ties two subjects together
panoptes cases breaches 3                       # what leaked, where and when
panoptes cases diff 3 7 -o changes.md           # compare findings, confidence and independent sources
panoptes cases recheck 3                        # search a case again, show only what changed (exit code 3 if anything)
panoptes breach jdoe42                          # breaches of an email, username or domain, or one breach by name
panoptes password                               # is a password in known breaches? (it never leaves the computer)
panoptes search jdoe42 --time 10                # plan the search to fit 10 minutes (2-35)
panoptes cases resume 3                         # continue a stopped search
panoptes cases evidence 3 -o pages.zip          # the pages findings were read from, with hashes
panoptes memory find jdoe42                     # which of your cases it appears in
panoptes cases people 3                         # whose pages these are, and why; --answer 2=no
panoptes cases ask 3 "where do they work?"      # answered from the findings, with sources
panoptes cases replay 3                         # how the case unfolded, step by step
panoptes cases verdict 3 "Jane Doe" right       # say whether a finding is right
panoptes calibration                            # how right Panoptes was, by your verdicts
panoptes benchmark                              # test the reasoning on invented people (offline)
panoptes benchmark --vague                      # how often a description finds the right person
panoptes sources --check                        # ask every source about a public test target
panoptes search --file targets.txt              # many targets, one per line
```

### Checking a public record

The same prefixes work in the desktop search field. Separate desktop targets with a semicolon.
Use the official spelling of an Icelandic street and include a postcode where possible.

```sh
panoptes search "Laugavegur 40, 101 Reykjavík"                  # residents, companies, home sales, parcel
panoptes search "address:Austurstræti 16, 101 Reykjavík" --only is-land,reykjavik-records
panoptes search "parcel:100861"
panoptes search "licence:IS-001" "licence:2019-047"
panoptes search "company:Blue Lagoon" --only is-tourism
panoptes search "place:Austurvöllur" --only reykjavik-records
panoptes search "address:Dam 1, Amsterdam, Netherlands" --only address-registers
panoptes search "ship:GB:FR54" --only uk-fleet
```

The [HMS registers](https://gis.fasteignaskra.is/geoserver/web/) connect addresses to land numbers.
[Reykjavík municipal data](https://reykjavik.is/borgarvefsja) can add a construction year, conservation details
and local districts. A parcel can have several buildings. A district boundary establishes neither school
attendance nor residence. Registered and measured areas can differ.

The [Tourist Board](https://www.ferdamalastofa.is/en/licences-legislation/valid-licences/list-of-travel-agencies-1)
publishes separate lists for current and cancelled licences. Check the number, licence type and date together.
A business may have switched categories. The [aviation register](https://island.is/handhafar-flugrekendaskirteina)
also lists trading names. The [UK fleet lists](https://www.gov.uk/government/statistical-data-sets/uk-fishing-vessel-lists)
identify vessels and licence categories. A producer organisation is not necessarily the owner.

For Norway, France, the Netherlands and the USA, end the address with the country name in English.
For the UK, enter a full postcode. The international reader matches the candidates returned by each service.
US Census results locate a street range and cannot confirm a building. The [race results](https://results.marathon.is/)
are provisional and do not state the event year.

Toggles: `--no-coop --no-faces --no-reverse-image --no-alts --no-discovery --no-darkweb --passive`.

In **Saved cases**, select two searches and compare them, or run `panoptes cases diff`. The comparison
lists changes in independent sources even when the reported value stays the same. Two readers of the same
profile count once. A confidence change of at least 20 percentage points gets a separate entry.
Rechecks return exit code 3 for these changes too. An earlier finding listed under **Not checked again in full**
doesn't trigger that code on its own. A missing source may simply have been unavailable.

For common Nordic and English street formats, the explanation distinguishes a building match from a town
match. A building can have several households. Check the original listings for unit numbers and dates.

## Adding a source

Subclass `panoptes.sources.base.Source`, set `name`, `kinds` and `stage` (`primary`, `enrich` or
`late`), and implement `async def search(entity, ctx)` so it yields `Finding`s (add pivots to feed the deep
search). Optionally implement `finalize(ctx, report)` for global passes. Then register it in
`panoptes/sources/__init__.py`. See [CONTRIBUTING.md](CONTRIBUTING.md) for the full guide.

## Responsible use

Panoptes only collects information that is already publicly available, but how you use it is your
responsibility. Only investigate people and organisations you have a legitimate reason and the legal
right to look into, for example yourself, your own organisation, an authorised engagement or
research with an ethical basis. Never use it to stalk, harass, dox or intimidate anyone. Use burner
accounts for site logins, and respect the terms and laws that apply to you.

## The project

Panoptes is a [Terrint Creations](https://www.terrint.com) project, maintained in the open.

- **Contribute:** open an issue or a pull request. Read [CONTRIBUTING.md](CONTRIBUTING.md) first.
- **Join:** people who want to help steer Panoptes can ask to become project members through the
  form on [panoptes.terrint.com](https://panoptes.terrint.com/#join). See
  [GOVERNANCE.md](GOVERNANCE.md) for what membership means. Joining the Panoptes project does not make
  you part of Terrint Creations.
- **Fork:** you never need permission. Fork it and build whatever you like under the GPL.
- **Security issues:** see [SECURITY.md](SECURITY.md).

Town names come from [GeoNames](https://www.geonames.org) (CC BY 4.0).

## License

Copyright (C) 2026 Panoptes contributors.

Panoptes is free software: you can redistribute it and/or modify it under the terms of the GNU
General Public License as published by the Free Software Foundation, either version 3 of the
License, or (at your option) any later version. It is distributed in the hope that it will be
useful, but WITHOUT ANY WARRANTY. See [LICENSE](LICENSE) for details.

Panoptes downloads third-party site databases (Sherlock, WhatsMyName, Maigret, social-analyzer) at
runtime. They are not part of this repository and stay under their own licenses.
