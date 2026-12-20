# Changelog

## 1.8.0

Number plates, aircraft, flights, boats and ships are new kinds of target, and a name alone now leads to what someone owns
and where they live. Reddit is found every time and says far more, Fiverr sellers are found, and earlier searches have a
History menu. Searches now reach registers and sites on every continent.

- **Family and marital status**, shown only when all but certain: said by the person on their own page, recorded in an entry already tied to
  them, or stated by separate sites that are clearly about them. Contradictions, shared surnames, shared addresses and data-broker
  "relatives" never count. Statements that fall short stay in the list of findings, and the profile says how many were left out. Family
  members are shown by name as the pages give it, so you can see everything about yourself that is public.
- **Work, past and present.** Panoptes now reads the pages it finds for what they say: employers, former employers, offices held, boards,
  clubs and associations. A job that has ended is listed as past, and one employer named by several sources is one entry.
- **Second round of searches.** The schools, employers, clubs and contests found with a person are searched together with the name.
- **Travel history.** Where somebody has been, newest first, with the countries counted at the top: towns where contests were held,
  speedcubing competitions (World Cube Association) and powerlifting meets, places they recorded wildlife on iNaturalist, earlier homes
  with dates, dated photos with coordinates, and what pages say: visited, lived in, studied in, competed in, travelled to. A list such as
  "Japan, Korea and China" is three places. None of it is used to say where somebody lives.
- **Offices.** "Mayor of Testville" in a profile's location field is listed as an office, and a practice or business address as an office
  address. Neither is treated as a home.
- **More competitions.** Chemistry, linguistics, Baltic informatics, the European girls' olympiads in mathematics and informatics, WorldSkills
  and the international science fair (ISEF), with the host town. Hackathon sites and large championships have searches of their own.
- **School headings.** In award lists and class lists, the school a person is listed under is read from the way the list is laid out.
- **Whose page it is.** Findings and exports show two numbers: how sure it is that the page shows this, and how likely the page is theirs.
  An account that gives another country than the records do is rated lower.
- **15 minutes** is a new preset.
- **A name in quotation marks is that name only.** `"Jane Doe"` leaves out Jane Ann Doe, Jane A. Doe and everyone else with a name in
  between. The search says how many results it left out. In the terminal, use `--exact`.
- **Leave out what you have ruled out.** A term with a minus before it, `-"jdoe_other"` or `-"Jane Ann Doe"`, is left out: nothing that
  names it is searched, followed or shown, and search engines are asked to leave it out too. Check what a search found, then run it again
  without what belongs to somebody else. Running a saved case again with a minus term removes what names it. The investigation form has a
  Leave out field, and the terminal has `--leave-out`.
- **More places to look.** Quora, Medium, Substack and Stack Exchange answers; talks and podcasts; race results and events; fundraisers,
  reviews and petitions; patents and books. Disqus, Pastebin, Untappd and Hackaday accounts, and Semantic Scholar for papers in every field.
- **Pages that name somebody far down are found.** When a search engine gives a page for a name but its preview doesn't show the name, the
  page (or PDF) is opened and read: result lists, school news, award lists. Titles and previews that several engines' results lost are
  kept, and a name typed with a misspelled patronymic is searched in the right spelling everywhere.
- **School named beside the person** in a result list or article is listed under education.
- **Kattis rankings** by country, with university, and Reykjavík University's news.
- **Usernames with a dot.** Sites that cut 'first.last' at the dot and show the page of 'first' no longer count as an account.
- **Misspelled patronymics.** One letter too many or too few ('Bragasson' for 'Bragason', 'Sigurðson' for 'Sigurðsson') is the same person,
  also inside quotation marks. Both spellings are looked for.
- **Usernames several people use.** What is found under one is no longer marked down or left unfollowed as a whole; each page is judged by
  itself. A site that shows a page for every username guessed from a name is marked as proving little.
- **Names in every alphabet.** Names in Cyrillic, Greek, Hebrew, Arabic, Chinese, Japanese and Korean used to match nothing. They are
  now compared as written, recognised across alphabets (Сергей Петров is Sergei Petrov), and searched in Latin letters as well. Japanese names are read as
  Japanese (佐藤健一 is Kenichi Sato, not a Chinese name), Ukrainian ones as in Ukrainian passports, and where Wikidata knows how
  somebody's name is written at home or abroad, both are searched.
- **US homes by owner.** The land registers of twelve states (Florida, North Carolina, Massachusetts, Wisconsin, Tennessee and others) and of
  Phoenix, Houston, Fort Worth, Atlanta, Columbus, Denver, Philadelphia and Detroit, by name: address, where the owner's post goes,
  co-owner, value and year built.
- **35 more US tables.** Payrolls, pensions, business owners and officers, notaries, estate agents, doctors, donors, landlords, jail
  bookings, births, marriages, deaths and naturalisations.
- **Registers worldwide.** Israel (accountants, notaries, vets, estate agents, companies), Australia (financial advisers, auditors, banned
  persons, companies), New Zealand (charity officers), Singapore (estate agents), Taiwan (company directors), Hong Kong (companies), India (election candidates and
  their declared cases), Japan and Brazil (parliament), Colombia (state suppliers with phone and email, contracts, sanctions), Ireland, Canada (public pay in Ontario and
  British Columbia among others) and Queensland (building licences, also suspended ones, and the state archive's indexes of
  prisoners, ship passengers, gold miners and farmers), liquor licences in New South Wales, marriage officiants in Ontario, and fuel
  and betting licences in Ireland. Archive records from before somebody was born are marked as being about another person.
- **Schools, degrees and research.** A section of its own for education: degrees and jobs from ORCID, theses from universities worldwide,
  Polish academics with each degree and year, the medical school and graduation year of US doctors, American research grants, degree and
  subject from Wikidata, and the full text of 70,000 school yearbooks. A yearbook ranks higher when the person was of school age that year.
- **Certificates and licences.** Credly and freeCodeCamp certificates by username with issuer and expiry date. By name: over a million
  Texan trade licences, trades in New York, Oregon, Washington and Delaware, estate agents in Connecticut, civil service exams, police
  officers in New York and lobbyists.
- **Courts, prisons and sanctions.** Also a section of its own: everybody in prison in Texas with offence and sentence, jail in Atlanta, deaths in
  custody, disciplined doctors and licence holders, Justice Department announcements, the sanctions lists of the US Treasury and the UN,
  people barred from American health programmes, and disqualified British directors. Each says whether it is an arrest, a charge, a
  conviction or a board's decision, and gives the date of birth where the register has one.
- **Said on air and in print.** Television news subtitles since 2009, radio transcripts, the full text of the Internet Archive's books,
  magazines and directories, Dutch newspapers from 1618 to 1995, German newspapers, and family trees on WikiTree with parents, spouse
  and children. What was printed before somebody was born is marked as being about another person.
- **Iceland's health staff.** The official register of doctors, nurses, midwives, psychologists and some thirty other professions, with
  date of birth and the day the licence was granted.
- **25 more profile sites,** read in detail: Qiita, note, Zenn, Hatena, Ameba, Velog, Naver Blog, Tistory, V2EX, Bangumi, Plurk, CodeChef,
  GeeksforGeeks, Habr, Pikabu, DOU, WakaTime and others.
- **One record counts once.** An address found under several spellings of a name, or repeated inside the record it came from, no longer
  looks like several sources agreeing. A former home or employer ranks below the present one, with the years where they are known.
- **Timed searches stay thorough.** Panoptes learns which sources are worth their time. It counted every guessed name like the person
  searched for, so after a few dozen searches it left out news, phone directories and others that do find things. It now judges them by
  the person, asks every source about them unless the search is under three minutes, and starts learning afresh.
- **One person in two alphabets.** Accounts under "Fumio Kishida" and under 岸田文雄, or "Heung Min Son" and 손흥민, are now put together, and no
  longer reported as different people. All accounts in one Wikidata entry count as the same person's.
- **Titles are not names.** "Sen. Jane Doe", "Jane Doe, PhD" and "Jane Doe GIFs" counted as other people than Jane Doe, which pulled down
  the confidence of all her accounts. Titles in front, degrees behind and what a site adds are now left aside.
- **Links that aren't a person's own.** A WhatsApp group, a short link or a Wikipedia page is no longer followed as their website, an article
  about somebody is no longer taken for their account, and example addresses and DMARC report mailboxes are no longer their email.
- **Nothing dropped from Wikidata.** Relatives, schools and employers whose name Wikidata keeps once for all languages were left out
  silently, and so was everything after the sixth award or child. Both are fixed.
- **"Everywhere" is not a place.** Locations such as "Planet Earth" or "Везде" are shown as written and no longer taken for where somebody lives.
- **Whose email it is.** The address in the licence note of a font or script on a website was shown as the site owner's. It is now
  listed as what it is.
- **Large results are quicker.** A search with 13,000 findings takes a quarter of the time to put together, and the summary of where
  somebody lives no longer gives up when time is short.
- **ID numbers of 45 countries,** among them China, India, Indonesia, South Korea, Brazil, Mexico, South Africa, Egypt, Italy, France, Spain and
  the United States: birth date, sex and place of issue where the number carries them. A Brazilian company number gives the company.
- **One more tool: user-scanner.** About 60 more sites are asked whether an email address has an account, and some 2,300 checks read
  the profile behind a username: name, place, age, links and join date. Every hit is checked again with a made-up name, and
  sites that say yes to anything are dropped. Checks that would send the owner a message, try a password or start a sign-up are left out.
- **Links are a target.** Paste a link to a post, video, invite or article. Panoptes reads the time from the ID inside it (X, Instagram,
  TikTok, LinkedIn, Discord, Bluesky, Mastodon), also for deleted posts, says who posted it, follows short links, names who made a
  Discord invite, shows what the link carries about its sharer, and gives a page's author, dates, contacts and first archived copy.
- **Who is paid for a website's ads.** Google publishes the legal name behind 279,000 ad accounts. Search it by website, by account
  number (`ca-pub-…`), or by a person's or company's name to find the websites they run.
- **Tracking IDs are a target.** `UA-…`, `G-…`, `GTM-…` and `ca-pub-…` lead to other websites using the same one, and every website
  found in a search is followed this way.
- **Icelandic race results.** Most running, cycling and skiing races since 2013 by name (264,000 results): birth year, club, where and when.
  The results are read onto the computer during the first such search, which takes a few minutes.
- **Icelandic trademarks, patents and designs,** by owner or inventor, with the owner's birth date where the register has it.
- **ID numbers and bank accounts.** A kennitala, Swedish, Norwegian, Danish, Finnish, Baltic or Polish ID number gives birth date and sex;
  an IBAN gives country and bank. They are read on the computer and never sent anywhere. A company's kennitala gives the company.
- **X answers again.** X had been turning the timeline request away, which looked the same as "no such account". A second way in is used.
- **Say what it is.** `name: Jane Doe`, `username: jdoe`, `email: …`, `phone: …` and `website: …` are understood; before, the prefix became part
  of the name.
- **Checking the sources.** `panoptes sources --check` says "busy" when a site turns it away, and asks more sources about something they know.
- **"Too many requests" is no longer silence.** When a site turns Panoptes away for asking too often, the log says which one, and it
  is asked again at the end. The same warning is given once.

- **Directories that answer again, with far more in them.** The directories of Sweden, Norway, Denmark and Finland had changed
  their pages and returned nothing. They are read in a new way, and Switzerland is added. A Swedish listing now also gives
  the birth date, marital status and the people in the household. Namesakes are all listed, one line each, and a birth
  date, phone or town that is already known picks the right one.
- **A person's own car, from the name.** Sweden's vehicle register is public: every car, motorcycle and trailer someone owns,
  with the plate, model, year, colour and when the newest was bought.
- **Who is at an address.** Type an address to get the people listed there (Iceland, Sweden, Norway, Switzerland), the
  companies registered there (Iceland, Norway, Britain, France, Czechia), what homes there were sold for (every sale in
  Iceland since 2006, England and Wales since 1995) and the owner in American open data. In a search for a person, every
  address found is turned around the same way, which brings up housemates, co-owners and companies run from home.
- **Towns have countries.** "Based in Stockholm" or "201 Kópavogi" now tells Panoptes which country's registers to ask. A
  person tied to two countries, such as an Icelander in Copenhagen, is looked up in both.
- **Addresses without a prefix.** `Laugavegur 40, 101 Reykjavík` typed on its own is searched as an address.
- **Faster searches.** The person you asked about gets the browser first, then relatives, then organisations, and computers
  with memory to spare open twice as many pages at once. A long search that took 18 minutes now takes 11 to 13.
- **What belongs to whom.** A link to a Twitter or Facebook account no longer makes the whole platform the person's own
  website. An employer's or school's address, phone and accounts are listed under Work with its name, not as the person's.
- **Steam.** Steam is asked one question at a time. When it refuses, Panoptes says so and asks again at the end.
- **Unknown country.** When nothing says where a person lives, the Nordic and Swiss directories are all asked, as weaker leads.
- **Icelandic street names.** Addresses in the dative, as directories write them (`Laugavegi 40`), are found in the land register.
- **Directory checks.** `panoptes sources --check` tests each country's directory on its own.

- **Icelandic parcels.** Search by address or land number. HMS supplies address points and registered and measured areas.
- **Reykjavík buildings.** Join building districts and conservation records to the same land number.
- **Reykjavík directories.** Find institutions, sports facilities, named buildings, parks, public art and heritage records.
- **Tourism licences.** Search valid and cancelled agency and day tour licences by holder, trade name or number.
  A website can also identify a current listing.
- **Transport.** Check air operator certificates, approved and declared flight training organisations and driving schools.
- **Race results.** Provisional Reykjavík Marathon, half marathon and 10 km results show as name-only leads.
- **UK fishing vessels.** Search both monthly fleet lists by name, port number or registration. Keep each licence category.
- **International addresses.** Check national address records in Norway, France and the Netherlands, UK postcode
  districts and US Census street ranges.
- **Search and summaries.** New parcel and licence fields in the desktop and terminal. Explicit address, place and
  company prefixes keep multiword targets together. Registry searches open with the requested records.
- **Performance.** Share catalogue downloads and local indexes across a search. Fetch Reykjavík records in pages of
  up to 2,000 rows and reuse parcel lookups.
- **Windows logging.** Keep appending when a second process prevents log rotation and retry after 30 seconds.

- **Street addresses.** Matching now distinguishes a shared building from a shared town for common Nordic and English
  street formats. A street and house number without a town carry less weight.
- **History links.** Keep listings for the same street and number in different towns and show both sides of a conflict.
- **Evidence changes.** Saved case comparisons show gains and losses of independent sources, even when the value stays
  the same, and flag confidence drops of 20 percentage points or more.
- **Incomplete checks.** Comparisons list earlier findings that could not be checked in full, use the completion journal
  for interrupted searches and show every row by default. Multiple new values no longer imply one arbitrary replacement.
- **Faster profiles and timelines.** Reuse evidence already counted during a build while retaining every listing.
- **Less repeated work.** Reuse identifier keys and country ordering, avoid duplicate evidence processing when merging
  and exporting findings, and calculate each recheck comparison once.

- **History.** A menu next to Help. Every search of the same person, phone or address is united in one entry, however it was
  spelled, and opens as one report. A search with several targets is also an entry of its own, and each part of it still
  counts toward its individual entry. Entries can be filtered, searched again and compared. Also `panoptes history`.
- **What links them.** Select two entries in the History and Panoptes lists what ties the two together: an address, phone,
  email, account or company they share, one named in the other's findings, or names that suggest kinship.
- **Boats and ships.** Iceland's ship register names every owner but can only be asked about a ship. Panoptes reads it onto
  your computer once (about two minutes) and can then find every boat from its owner's name. Also owners of Norwegian fishing
  vessels, New York charter captains, and the yachts, aircraft and cars of notable people. `ship:Name` looks up a vessel.
- **Aircraft and lorries by owner.** The aircraft registers of Canada, Australia and Sweden, with the owner's address, and the
  US carrier census with address, phone and email for everyone who runs a commercial vehicle.
- **Homes and licences.** In the US: owners of homes and land, professional licences, campaign donors and Connecticut's
  marriages, most with an address. In Iceland: craft certificates, professional rights, homestays with their address, event
  licences, forced sales and the courts' diary.
- **Icelandic names with a family name.** Someone called `Jakob Bragason Nowak` is recognised as Icelandic, and is also looked
  for under the two shorter forms such people use. Those hits are labelled, as they may be namesakes.
- **Relatives and the family home.** Where a family name is rare, the directory's other people with that name are listed with
  their addresses. If somebody at one of those addresses has the first name the patronymic points to, they are reported as a
  likely parent and the address as a likely family home.
- **Science olympiads.** Contestants of the international olympiads in mathematics, informatics and physics are found by name.
  As contestants must be under 20, this also gives the earliest year someone can have been born, and older records under the
  same name are marked as a namesake's.
- **Leads in the overview.** When little is certain, the overview lists the best unconfirmed addresses, phones, relatives and
  records, strongest first.
- **More breach checks.** Phone numbers and IP addresses are checked, a second watcher of ransomware sites is read, and a name
  alone finds leaked email addresses made of it. Leak-Lookup and BreachDirectory work with a free key. Passwords are never shown.
- **Less noise.** An address found in one listing is no longer rated higher than the listing itself. A shortened name in an email address is no longer taken for another person, guessed addresses that merely
  exist are marked as weak, and one forum is no longer enough to name a country.
- **Number plates and VINs.** Type a plate (`AB12345`, or `DK:AB12345` with the country) and Panoptes asks every open
  register whose plates have that shape. Iceland, Denmark, the Netherlands and Israel give the make, model, colour and
  dates, and all but the Netherlands the VIN. Norway and Britain work with a free key (Settings). The registers don't
  publish who owns a private car.
- **Where a car has been.** Denmark lists every inspection with the date, the address and the mileage. New York City lists
  parking and camera tickets with the hour and often the street. The US lists roadside inspections of lorries with the
  place and the haulage company. These go on the timeline, newest first in the list of vehicles.
- **Aircraft.** A registration (`TF-FIR`, `N628TS`) gives the type, the registered owner and operator, a picture, where
  the aircraft is now and its latest flight from airport to airport. Iceland's register adds the owners' addresses. With a
  free OpenSky login, the flights of the last month are listed.
- **Flights.** A flight number (`FI615`) gives the airline, the route, the aircraft flying it and its position. A flight
  that has been written about (`US Airways Flight 1549`) gives what happened and the people named as aboard, kept
  apart from people who are only mentioned. Airlines' passenger lists are not public, so they can't be searched.
- **What someone owns.** Names and companies are looked up in Iceland's aircraft register (co-owners too) and in New
  York's taxi and for-hire licences.
- **Plates in pictures.** A number plate or aircraft registration read in a picture is offered as a lead.
- **Reddit every time.** The public archive Panoptes reads sometimes answers "slow down" or not at all, and that was
  taken for "no account". It is now asked again, a second archive stands in for it, and anything still unanswered is
  asked once more at the end of the search.
- **More from Reddit.** First and last activity, karma, communities, posting hours and time zone, and what the person
  wrote about themselves: where they live or come from, age (as a birth year), work, employer, school, car, email. Each
  comes with the quote and a link to the comment.
- **First archived dates every time.** The same was true of the Wayback Machine: when its index is down its second
  service is asked, and a search no longer skips it for hours after one refusal.
- **Fiverr and other walled sites.** Fiverr, Etsy, Patreon, Behance, Dribbble, Kickstarter and others turn automated
  visitors away. Their accounts are now found through the Wayback Machine's stored copies. For Fiverr, the services
  someone sells are listed as well.
- **An overview that fits.** A search for a car, an aircraft or a flight opens on what it is and where it was, instead of
  on an unknown person.
- **Model years.** The year read from a VIN is marked as doubtful for cars not sold in America, whose makers often don't
  write it there.

## 1.7.0

Searches can be given a set time and make the most of it, the people living at the person's address are found, birth
years from every source become one answer, Icelandic theses and research are searched, directory addresses are right,
pictures open large, and searches are faster.

- **Time presets.** Quick (2 minutes), Short (5), Standard (10), Long (20), Thorough (35) or Unlimited. With a limit, the
  sources that find the most per second run first, and slow sources that seldom find anything are left out of the
  short presets; the summary lists what was left, and the case can be continued. Panoptes learns how long each source
  takes, and how often it finds something, from every search on your computer. A 2-minute search of a well-known
  person ends in under two minutes with several hundred results.
- **Addresses from phone directories.** The directory's own office address, printed at the foot of every page, was
  sometimes taken for the person's. The lines a directory shows on every page are now learned and ignored, and the
  address shown beside the name in the results is used first.
- **Pictures open large.** Click any picture in the Overview or the details to see it over the window; click beside it
  or press Esc to close it, double-click it to open the original.
- **The browser closes.** When a search ends, the Browser tab's Chrome window (used for captchas) closes too, unless you
  are reading a page in it yourself.
- **Who lives with them.** When a phone directory gives the person's address, everyone else it lists at that address
  is shown under People & associates. Names alone are read for what they suggest, always as a "possibly": an Icelandic
  patronymic names a parent (Jakob ... at the address of Anna Jakobsdóttir), a child, or a sibling (the same parent's
  name); elsewhere a shared surname. A house with a few people listed counts for more than a block of flats.
- **One birth year.** Every source that states a birth year or an age (theses, sport federations, company registers,
  parliaments, directories, leaked records) is voted into one "Born" line with the sources that agree, and any source
  that points far elsewhere is named, since it may be about someone else of the same name.
- **University theses and research in Iceland.** Skemman lists every Icelandic university thesis with its author's
  birth year, school and date; Opin vísindi lists research with its authors. Both are searched by name.
- **More of Iceland.** Nútíminn and Fréttin are searched by name in every declined form.
- **Sooner second looks.** When only slow sources are still running (search engines, the dark web, sites behind a
  bot wall), what was learned meanwhile is asked about straight away instead of after them. They still finish.
- **Steam fixed.** Every copy of Panoptes searched Steam under one shared session, so Steam counted all of them as
  one visitor and often refused; each search now has its own. A busy "null" answer stopped the search with an error;
  it now waits and asks once more.
- **Faster.** The test search that took 431 seconds in 1.6.0 now takes 319.

## 1.6.0

Usernames the subject really uses are searched as thoroughly as the name, Iceland is covered much more closely,
Britain and Germany are new, text in pictures can be read on the graphics card, and the Overview shows the person.

- **A confirmed username is searched in full.** When an account found by name shows the subject's whole name, middle
  name included, or their own email or phone, its username is treated as theirs: it gets the same full search as the
  name, on every site, and its own leads are followed. A guessed handle that turns out to be theirs is searched again in
  full. A first name and surname alone are shared by too many people and don't count.
- **Confidence fixed for accounts found by name.** An account found by name was doubted twice, once for being found by
  name and again for possibly being someone else's, so a GitHub account showing the full name could end at 36%. It is now
  judged once, on whose it is. GitHub accounts found by name are opened, so the name, place and bio on them are read.
- **Fewer false accounts.** Sites that answer "found" for any name of a certain shape are now tested with a made-up name
  of the same shape (same dots, underscores and length), so they no longer pass as accounts.
- **Faster.** Searches no longer wait for the search engines and the dark web before reading what other sources already
  found, and the next steps start right away. A test search that took 534 seconds now takes 431, with more results.
- **Graphics card.** Text in pictures can be read on the graphics card, about eight times faster: 0.5 seconds a picture
  instead of 4 on a laptop with an RTX 4070. Install "Graphics card acceleration" in Settings > Components (DirectML on
  Windows, which works with NVIDIA, AMD and Intel; CUDA on Linux; macOS needs nothing). Face detection takes 12 ms either
  way and stays on the processor. GeoCLIP uses an NVIDIA card when its PyTorch supports one.
- **Iceland in depth.** Icelandic names are searched in all their declined forms ("Helga Páli Árnasyni"), and with the
  middle name shortened. New: local papers (Akureyri.net, Feykir, Sunnlenska, Kópavogsblaðið, Fjarðarfréttir, Trölli,
  Útvarp Saga, Lifðu núna), Heimildin, the athletics, golf, basketball and chess sites, music history, grave records,
  and the public registers of lawyers, estate agents, securities brokers and driving instructors. Search engines are
  also asked about Icelandic news, sport results, schools and local papers.
- **Britain and Germany.** Britain: company officers with birth month, address and companies (no key needed), members of
  both Houses of Parliament, and court judgments. Germany: politicians and candidates at every level. Search engines are
  asked about each Nordic country's, Britain's and Germany's news and sport.
- **Search engines asked together.** The most important query for a name goes to every search engine that answers, and
  the results are combined. Engines know different pages.
- **The browser closes when the search ends.** A stopped search could leave the hidden browser running, and so could
  Panoptes itself if it crashed. Now it always closes, and the Browser tab's browser closes too when a search ends and
  the tab isn't open.
- **A new Overview.** The subject's picture at the top, every picture found in a gallery, one card per account with its
  picture and what the profile says, and every section in full when you click "Show all". The People tab is gone: whose
  pages were found, and "Is this them?", are now at the end of the Overview.
- **Given in purple.** What you entered is marked purple, so it is no longer confused with grey, unverified items.
- **Graph cards can be clicked.** Clicking the card of a dot in the graph takes you to that item in the results with its
  details open; links on the card open.
- **Tab arrows at both ends.** When the tabs don't fit, the left arrow is on the left and the right arrow on the right.
- **Error-reporting keys aren't email addresses.** Keys such as `...@o418887.ingest.sentry.io` in a page's scripts are no
  longer followed as emails.
- **A bell.** The bell button at the top right turns sound on or off, and Panoptes remembers the choice. When it is on,
  the bell rings once a search has finished. It stays quiet after Stop and while follow-up searches are still queued.
- **Enter adds the next target.** Pressing Enter in the search box now does the same as typing `;`: it closes the
  target and lets you type the next one. Start the search with the Search button or Ctrl+Enter.
- **More profiles by username.** Kaggle, CodeChef, DMOJ, Manifold, Monkeytype, TETR.IO, Online-Go, Bandcamp, Mixcloud,
  Audius, ListenBrainz, Untappd, PeerTube and Fandom: name, town, employer, bio, and the other handles the profile links.
- **Software authors and radio amateurs.** Hex.pm, MetaCPAN, RubyGems, NuGet, Arch Linux AUR, Puppet Forge and
  Bitbucket, often with a public email address, and the licence behind a US amateur radio call sign.
- **More by name.** US Chess, the European Go Database, UTMB trail running, OpenPowerlifting, speed skating and
  Olympedia; Open Science Framework profiles (jobs, degrees, websites, linked handles), DataCite, HAL and Apple Podcasts.
- **US open records by name.** Company officers and agents in New York, Colorado, Oregon and Connecticut, health
  licences with birth year in Washington State, Chicago business owners, and Chicago and New York City employees.
- **Four more national company registers.** Czech Republic, Slovakia, Estonia and Latvia: address, founding date, and
  directors and owners, with birth dates everywhere but Slovakia. Latvia also lists every company a person is an officer of.
- **More about emails, IPs and domains.** Stop Forum Spam, SANS Internet Storm Center, Tranco traffic rank, AnubisDB
  subdomains and Mailvelope PGP keys.
- **Iceland, the Nordic countries and the EU by name.** For Iceland: court judgments from every court level, members of
  Alþingi with their life history, newspapers on Tímarit.is, Morgunblaðið's archive with obituaries, and the national
  library catalogue. Icelandic names are recognised in all their declined forms. For the other Nordic countries:
  company roles in Norway, Denmark and Sweden with birth dates and addresses, the national parliaments, Norwegian
  researchers, and the Swedish and Norwegian national libraries. For the EU: members of the European Parliament, the
  German authority file, French theses and EU research projects.
- **36 forums, and where an email address is printed.** Handles are looked up on 36 public discussion forums. Email
  addresses are looked up in scientific papers, npm, Debian, IETF, Red Hat and KDE bug reports, and Hacker News.
  Observable, Trello, HackerRank, Misskey, Pixelfed and FIS skiing are new too.
- **Faster searches.** Panoptes used to spend much of a large search managing its own connections. In a test with 6,000
  requests to 1,500 hosts the time fell from 120 to 9 seconds, with identical answers. If a server drops a connection,
  the page is asked for once more.
- **Opens faster.** With text recognition installed, the window took over four seconds to open. It now takes a tenth of a
  second.
- **A faster graph.** The graph is arranged in the background, so the window keeps responding. A graph of 1,000 items
  used to freeze it for over ten seconds. Large graphs are also easier to read, in the app and in exported
  reports, where the whole graph now fits the view when it opens.
- **Birth dates are compared by what they say.** "1980-03-05", "5 March 1980" and "1980" now count as agreeing, in many
  languages, which joins more pages about one person and keeps people of the same name apart.
- **Relatives stay relatives.** Facts from the page of a parent, sibling or child who was followed as a lead no longer
  appear as facts about the subject.
- **Busy services are asked again.** When several names were looked up at once, Crossref and similar services could answer
  "too many requests", and those results were missing. Panoptes now waits as long as the service asks and tries again.
- **Fewer false accounts.** The language versions of one site no longer count as separate sites, and an account number
  from one platform is no longer checked as a username on all the others.
- **Fits smaller screens.** The window used to need 1,500 pixels of width. On a narrow screen the filter controls now
  move to a second line.

## 1.5.0

Panoptes works out who the pages belong to, takes descriptions as well as identifiers, and answers with a one-page
brief. Confidence means something, and everything found is shown.

- **Tell me what you know.** Type a description instead of an identifier: "Anna, climbs, around Bergen, went to NTNU,
  maybe annak_92, born about 1992". Panoptes reads it into clues. Emails, numbers, handles, links and full names in it
  are searched as usual. The loose clues (first name, town, school or workplace, job, hobbies, age, a half-remembered
  `j***@g***.com`) are searched together, and everyone found is scored against all of them. What comes back is a ranked
  list of candidates, never one forced answer. In the app, type it in the search box; on the command line, `panoptes search
  "..."` or the guided form's new last question.
- **Cases open on the answer.** A brief at the top of the Overview, of exported reports and of command-line results
  says who it most likely is and how sure, how we know, who else it could be, what is still missing, and the question
  whose answer settles the most. `panoptes cases brief` prints it for a saved case.
- **Candidate board.** The People tab shows each candidate as a card, grouped into probably the subject, could be the
  subject, and other people with this name or handle. Every page and every reason is still shown.
- **Fewer wrong people.** Two names now have to agree on both the first name and the surname: sharing only "Helgi" or
  only a surname no longer joins two people, and different middle names ("Hlynur Örn" / "Hlynur Ingi") keep them apart.
  Pages found by searching a handle made from the name itself ("janedoe", and especially "jdoe") prove little, so a
  pile of them no longer adds up to a confident match. Pages that only share a name are listed with the person, marked
  as possibly someone else. A shared country counts for little, and "university" or "Ltd" in two workplaces counts for
  nothing. A phone number you give tells Panoptes which country to expect.
- **Phone numbers are phone numbers.** Product codes, order and invoice numbers, barcodes, ISBNs, dates, prices and
  IDs in links are no longer read as phone numbers. A search for a number only counts pages showing it on its own. A
  number without a country code is placed in a country where it exists, never assumed to be American.
- **Looks in more places.** By name: FIDE chess ratings, World Cube Association competitors, professional athletes
  (TheSportsDB) and iNaturalist observers, each with its country and birth year where shown. Searches by field
  (sport and results, competitions, school and research, hobbies, work, people around them) for names, handles, emails
  and numbers you searched for or that are tied to the subject.
- **Fewer captchas.** Each search engine learns how many queries it takes in a quarter of an hour before asking for a
  captcha, and Panoptes keeps below that, spreading the rest across other engines. What the engines taught is kept
  between runs, so a restart doesn't go straight back to an engine that just refused.
- **Middle names you give are binding.** Search "Helgi Páll Árnason" and a "Helgi Jón Árnason" is someone else:
  listed under other people near 0% with the reason, never offered as the subject, and his pages never lend support
  to the person who fits your name. A middle name left out ("Helgi Árnason") or added ("Helgi Páll Jón
  Árnason") still fits.
- **Þ, Ð, Æ, Ø and friends are converted, not dropped.** "Ægir Guðmundsson" used to become the handle guess
  `girgumundsson`; it is now `aegirgudmundsson`, and "Þór" matches "Thor" everywhere names are compared, guessed or
  searched.
- **Nicknames:** "Bill Smith" and "William Smith", "Siggi" and "Sigurður" are matched as one name (a little less
  surely than an exact match).
- **Paste an email's headers** into the search box (or save them to a file for `--file`): the sender's name and
  address, the reply and bounce addresses, the public IP addresses the mail servers recorded (nearest the sender
  first) and the sending domain are each searched. The To and Cc lines are left out, since they are usually you.
- **Ask a case a question.** The new Ask tab (and `panoptes cases ask <id> "where do they work?"`) answers from
  the case's findings: the ones that fit, most certain first, each with how sure it is and where it came from. A
  year narrows it ("accounts in 2019"). Nothing new is looked up and no AI is involved.
- **Descriptions read the pages, not just the snippets.** The leading candidates' result pages are opened and
  every clue found beside the candidate's name (the town, the club, a birth year in range) is quoted and counts for
  them. Pages behind logins aren't tried; a site that refuses is left alone.
- **Screenshots of a bio:** text read from an image that describes a person (a name or first name plus places,
  schools, work, hobbies or a birth year) is offered as a description lead to search with one click.
- **Replay:** the new Replay tab (and `panoptes cases replay <id>`) shows how a case unfolded - each identifier in
  the order it was reached, what led there, and the strongest findings with the time they arrived.
- `panoptes benchmark --vague` measures descriptions on invented people (six people per first name): with a first name
  and one clue the subject is among the top three candidates 73% of the time, with two 92%, with three 100%.
  `--lookalike` makes the strangers share the subject's first name or surname.
- **Source health check.** `panoptes sources --check` asks every source about a public test target and lists which
  work, find nothing, are slow or fail, problems first.
- AtCoder profiles: country, birth year, school or employer, rating and linked handles.
- Guessed handles from a name now start with the telling ones (full name, middle names) and leave initials for last.

- **Downloads that run straight away.** Windows gets a proper installer (`Panoptes-Setup-windows-*.exe`): it installs
  for your account without an administrator prompt, adds Start Menu and Desktop shortcuts, can put `panoptes-cli` on
  your PATH, and uninstalls from Settings > Apps. Linux gets a single-file AppImage (`Panoptes-linux-*.AppImage`):
  double-click it for the desktop app, run it with arguments as the terminal tool, or use `--install` to add it to the
  app menu. Your cases and settings stay in `~/.panoptes` as before.
- **ARM support.** Windows on ARM (Snapdragon laptops and similar) and 64-bit ARM Linux (Raspberry Pi 4/5, ARM
  servers, Asahi) now have native downloads. Face matching and OCR are included wherever their libraries publish
  builds for that platform.
- The folder downloads (`.zip` for Windows, `.tar.gz` for Linux) are still published with every release.
- **Max time.** A slider beside Search (and `--time`) gives a search 5 to 35 minutes, or no limit. With a limit, sources no
  longer wait for the slowest one before them, long account checks take turns, and the search ends on time with a finished
  summary that says what was left. Press Search again to continue it. Without a limit nothing is cut or skipped.
- **Asking again.** Panoptes notes which facts each source used. When one of them becomes known later, only those sources
  are asked again.
- Pressing Search on an unfinished case offers to continue it, and extending an unfinished case no longer marks it finished.
- **Memory.** Cases moved to `memory.db`, with an index of every identifier: `panoptes memory find` says which of your
  cases one appears in, and Settings > Memory can point such links out after a search (off unless you turn it on).
  `cases.db` is imported and kept as it is.
- **Nothing lost, nothing asked twice.** Searches are saved while they run, and a stopped one can be continued
  (`panoptes cases resume`, or open it in the app). Pages fetched in the last day are reused; never ones fetched with a
  login or an API key. Hosts that refused every connection are skipped for six hours. `cases recheck` always fetches again, and `--no-save` searches leave nothing behind.
- **Evidence vault.** The page a finding was read from is kept with its time and SHA-256.
  `panoptes cases evidence` lists, verifies and exports the copies.
- **Whose page is it?** Pages are grouped into people by what they say about their owner, and each group is weighed
  against what you supplied. Confidence is now how sure it is that something exists *and* that it is the subject's.
  Other people's pages stay listed, with the reason. New People tab, report section and `panoptes cases people`.
- **Is this them?** One question, about the person whose answer settles the most; it re-scores the whole case.
- Leads from pages that are probably somebody else's are searched as unverified leads.

- **Evidence has a lineage.** Four site databases that checked one page, or two readers of one profile, count as one
  piece of evidence. Confidence rises and an item becomes *confirmed* only on independent evidence. Following a lead
  no longer counts as a second source for it, and a page no longer votes twice for the name it shows. Exports list
  every piece of evidence and how many are independent.
- **More leads, better labelled.** Names that one page vouches for, and names and emails on a handle several people use,
  are now searched too, as unverified leads.
- **Places to check are told apart.** A ready-made search link is listed as "to check", without a made-up percentage.
- **Nothing found is cut off.** Profile sections and reports have no item limit and don't shorten values, report
  sections start open, the terminal's breach table includes unverified leads (labelled), and adult sites are searched
  by default (`--no-nsfw` turns that off).
- **Your verdict.** Right-click a finding: *This is right* / *This is wrong*, or `panoptes cases verdict`. Rejected items
  stay listed. `panoptes calibration` shows how right Panoptes was on your own searches; it stays on your computer.
- **`panoptes benchmark`** tests the reasoning offline on invented people with known answers.

## 1.4.0

- **Breaches say what leaked, where and when.** Every breach now names the data that leaked or likely leaked, the site,
  the date, how passwords were stored, how many accounts were hit and how certain that is: *confirmed* (the leaked
  record was seen), *likely* (listed in a breach documented to hold those fields), *possible* (only an account on a
  breached service is known) or *not documented*. Details come from the Have I Been Pwned and XposedOrNot catalogues,
  which need no key. New Breaches tab, report section, CLI table and insights. Saved cases keep the explanations.
- **Possible exposure**: accounts found on services that were breached are pointed out, unless the account is newer
  than the breach or the breach database already answered no.
- **Domains and companies**: breaches of the site itself, ransomware leak-site claims (and what was claimed stolen),
  infostealer exposure with the affected logins, threat reports (OTX, urlscan), mail and web security.
- **New things to search**: file hashes, CVEs (known exploitation, EPSS), AS numbers, VINs, MAC vendors, and wallets on
  more chains with sanctions checks and ENS/Farcaster/Lens identities.
- **More places**: 20 community sites and archives (Reddit archive, Wikimedia, OpenStreetMap, Stack Overflow, Hugging
  Face, Kick, iNaturalist, Launchpad, Lemmy, Scratch, PyPI with the names and emails on its packages, and others), publications, nonprofit and research
  organisation records, and email footprints.
- **Compare and recheck cases**, `panoptes breach`, `panoptes password`, `search --file`, Markdown and GraphML export.

## 1.3.0

Safety release: Panoptes must never look like, or be, malware.

- **No downloads behind your back.** Panoptes used to fetch and start Tor (dark-web lookups) and ExifTool (file
  metadata) on its own the first time a search needed them. Both are now components that you install yourself in
  Settings > Components or with `panoptes components install tor|exiftool`. A search that would use one says how
  to add it and carries on without it. Copies downloaded by older versions keep working.
- **Every component download is verified.** Downloads only come over HTTPS from the publisher's own servers. Tor
  and ExifTool are checked against the SHA-256 checksums the Tor Project and exiftool.org publish. On Windows
  each download is then scanned with Microsoft Defender before it is installed. A mismatch or a detection
  deletes the download, and nothing is installed or run. Archives are unpacked with path checks, so a damaged or
  malicious archive can't write outside its own folder.
- **The local browser is no longer concealed.** In the default "hidden" mode the Panoptes browser used to be a
  fully transparent, click-through window with no taskbar button. It is now an ordinary minimized window that
  you can see on the taskbar. Searches, the Browser tab and captcha solving work as before.
- **Extensions go only into the Panoptes browser.** Panoptes no longer re-enables Chrome's `--load-extension`
  switch, which Google removed because malware used it to plant extensions. It never loads extensions into a
  Chrome, Edge or Brave you installed yourself.
- **Releases are virus-scanned and checksummed.** The release build scans the Windows app with Microsoft Defender
  and every download with ClamAV before publishing, and a detection stops the release. Each release now includes
  `SHA256SUMS.txt`.
- **Launchers can't be hijacked by files in the current folder.** `Panoptes.exe`, `panoptes-cli.exe` and the
  macOS/Linux launchers start Python with `-P`, so a stray or planted `.py` file in the folder you run them from
  is never imported. `Panoptes.exe` only starts a Python found at a full path or on PATH, never one in the current
  folder. Both launchers now carry full version and publisher information.
- **The PyInstaller build is gone.** `build_exe.bat portable` produced a self-extracting executable, the kind
  Microsoft Defender quarantined as `Trojan:Win32/Bearfoos.A!ml` (a machine-learning false positive). Only the
  small launchers remain.
- **Docs:** SECURITY.md explains what to do if an antivirus flags Panoptes: delete the file, download it again and
  check its checksum, and report the detection instead of restoring the file.

## 1.2.0

- **National company registers (`is-registry`, `no-registry`, `dk-registry`, `fi-registry`, `fr-registry`).**
  Iceland (Skatturinn), Norway (Brønnøysund), Denmark (CVR), Finland (PRH) and France (recherche-entreprises), all
  free. Each gives a company's registered and legal address, founding date, website and the people behind it:
  board, managers and beneficial owners, often with birth month and ownership share. When one of them is the
  subject, that is reported as the subject's own role, and the birth date goes on the profile. France also answers
  the other way round: every French company a person runs. A register is only asked about companies that carry
  its country's legal form ('ehf', 'AS', 'ApS', 'Oy', 'SARL'...) or when the subject is known to live there, and
  names must match exactly, so a similarly named company abroad isn't taken for the subject's.
  A company found next to the subject's name is now followed even as a weaker lead when its legal form has a
  register to ask, because the register settles it: a company that lists the subject is tied to them, one that
  doesn't stays unverified.
- **US people-search records (`us-people`).** Reverse email and reverse phone lookups, and name lookups for
  subjects known to be in the US: aliases, birth month and age, current and past addresses, relatives. Opened in
  the local browser. An email or number shown in full on a single record is strong evidence; a name alone is a
  lead. Most US people-search sites refuse visitors from outside the US, so this uses one that doesn't.
- **Public code search (`code-search`).** Where an email address or an uncommon handle appears in about a million
  public repositories (grep.app). A name written next to the address (`Jane Doe <jane@...>`, as in commit and
  copyright lines) becomes a name lead.
- **More phone directories.** Germany (Das Örtliche) and Canada (Canada411) join the Nordic ones, each searched by
  name or by number, with the number typed the way the country dials it. Business listings that only mention a
  person's name are skipped. A results page's own links are no longer mistaken for a person's entry.
- **Input is read the way it was meant.** Copied forms (`mailto:`, `<angle brackets>`, `name [at] site [dot] com`,
  spaces around the @) are cleaned. An address that can't be one (two @ signs, no .com/.is ending) is never
  searched as a username: the app says what's wrong and offers what was probably meant as one-click fixes. The
  "all" reading of an address on a personal domain uses the domain's handle, not the mailbox name.
- **An app window left open is told when Panoptes was updated** and offers to restart, rather than quietly
  running the older version.
- **Directory and cross-check timing.** The phone directory waits up to two minutes for the subject's country when
  it isn't known yet, instead of skipping. Cross-checks also run during a long search, so a fuller name on the
  subject's account becomes a lead straight away. Listings found by a shorter name are judged again once the fuller
  name is known; a different person's listing moves to Unverified leads.
- **Strong leads start at once.** A lead at 85% or more (the name, handle and domain an email reveals) is
  searched while the source that found it is still running. Before, an entity's leads waited until all its
  sources finished, so one source stuck on a captcha could hold up the whole investigation.
- **`social-pages`.** Opens the Facebook profiles and business Pages a search turned up (in web results, social
  discovery, linked profiles) and reads what a logged-out visitor sees: the Intro's phone, email, website, city,
  category and followers. Plain requests only get a page title, and a mention of a Page was never opened before.
  Pages that show nothing public are skipped.
- **Fewer captchas by asking less.** Search results are kept on disk for three days, so searching someone again
  doesn't ask the engines the same questions. Images load in the browser again (a browser that never loads an
  image is a bot signal); video, fonts and trackers stay off.
- **Phone directories (`white-pages`).** Each country's public directory, opened in the local browser: Iceland
  (ja.is), Norway (1881), Sweden (hitta.se, Eniro), Denmark (Krak) and Finland (Fonecta). From a name it gets the
  listed numbers (in international form, so they can be followed), the street address, title and email. From a
  number it gets who it's listed to. Confidence depends on how many listings share the name. The country comes from
  what's known about the subject or from the name's origin, which now tells Icelandic patronymics ("-son" with
  Icelandic letters, "-dóttir") from Swedish "-sson" surnames.
- **First accounts in seconds, not minutes.** Account discovery now checks sites with a fixed pool of workers, most
  likely first, verifying each hit straight away. Before, every site was queued at once and each hit's
  false-positive check waited behind thousands of other checks, so on the full scope the first account came after
  5½ minutes. Handles take turns: two of the subject's real handles at a time, guessed ones one at a time, and
  guessed handles are capped in the full scope too.
- **Captchas and consent dialogs.**
  - Panoptes ticks ALTCHA proof-of-work checks and plain "I'm not a robot" boxes itself; Mojeek's check now passes
    in about 7 seconds.
  - Cookie/consent dialogs are accepted automatically, in a dozen languages and inside other sites' frames.
  - Three more engines (Mojeek, Yahoo, Qwant) share the load, and each engine's front page is visited first.
  - An engine that keeps asking for captchas is rested longer each time (5, 15, 45 minutes) and asked less
    often, calming down again as it answers.
- **Browser tab.** Typing words instead of an address searches the web, links that would open a new window open in
  the tab, and the tab shows the page title and when a page is loading.
- **Infrastructure stays apart from people.** A server's reverse-DNS or Shodan hostname on another domain belongs
  to the hosting company and is no longer followed. Registration contacts that are the registrar, the host or a
  privacy service (their email is on the domain's nameserver domain, or the organisation is a hosting or domain
  business) are shown as proxies, not as the owner.
- **Addresses read like a person would.** On a personal domain (`jane@janedoe.com`) the mailbox name isn't
  treated as a handle. The domain gives the handle (`janedoe`) and the name (Jane Doe), and `jane.doe@...` gives
  "Jane Doe".
- **`site-reader`.** Reads a domain's website like a visitor: the bare domain or www, rendering JavaScript-only
  sites in the browser, following About, Contact, Team, Staff and Impressum pages (in several languages). It
  extracts the owner's own words (occupation, where they're based, the companies they run or founded), phones,
  emails, footer addresses, social profiles, schema.org data and the copyright holder.
- **Names that belong together.** "Jane Mary Doe", "Jane Doe Smith" (a further surname or patronymic) and "Jane Doe
  S." are the same person as "Jane Doe", not conflicts. A fuller name on the subject's own account is followed as a
  sharper lead. Display names that aren't names ("Jane Doe Photographer", initials, names a platform cut short)
  aren't searched as people. Derived names the engine trusts show in the profile's Identity.
- **Companies and ventures.** Companies the subject runs, from their own site, are followed. A company search
  adds the subject's place, and results that don't match it count as probable namesakes. The company's own
  website is recognised and read. When no search result is the company's own site, Panoptes tries the domains a
  company of that name would have (its name on the subject's country domain, then .com). It keeps one only if
  that page names the company. Name searches use the company forms of the subject's country ("ehf", "AS",
  "AB", "GmbH", "Ltd"…), and the result pages are read for companies named with the person. A national registry
  (US spending, SEC, FINRA, UK Companies House) counts for little when the subject is known to be elsewhere.
- **Searches nobody is watching don't wait on captchas.** A run with no app and no one at a terminal (a script, a
  scheduled job) skips a captcha instead of holding the search for two minutes.
- **Strong links.** Another site that lists the subject's own email or phone (their company's website, say) is
  tied to the subject. Searched identifiers carry their real trust into the knowledge base, and the subject's
  country can come from where they say they're based.
- **The Panoptes browser.** A Chromium build (Google's "Chrome for Testing") that Panoptes downloads on request
  and drives entirely by itself: web searches, sites behind bot walls, captchas and the new Browser tab. It never
  touches your own browsers or profiles. Settings > Local search > `browser_engine`: auto (default: the Panoptes
  browser when installed, otherwise Chrome, Edge or Brave), panoptes, or system. Each engine keeps its own
  profile.
- **Browser tab.** The page shows inside the app as a live picture, and your clicks, scrolling and typing go
  through to it: no browser window ever appears. Links Panoptes found open here (`open_links`: panoptes or
  system), with back, forward, reload, an address bar and "Open in your browser". Right-click any link, in the
  results, profile or graph, for "Open in Panoptes browser", "Open in your default browser" or "Copy link".
  The browser starts only when needed and closes five minutes after the tab is out of sight.
- **Captchas.** Panoptes first ticks "I'm human" checkboxes (Cloudflare Turnstile, hCaptcha, reCAPTCHA) itself
  with a real mouse click. If that isn't enough, "Solve now" opens the challenge in the Browser tab, and the
  search continues by itself once it's solved. On Windows the browser's own window is an invisible,
  click-through ghost at an ordinary screen position, since a window parked off-screen is a bot signal.
- **Components.** Settings > Components (and `panoptes components list|install|remove`) downloads, sets up and
  removes large optional parts:
  - the Panoptes browser: about 215 MB download, 200 MB on disk;
  - GeoCLIP offline photo geolocation: PyTorch for CPUs plus the model.

  Files are kept compressed by the operating system (NTFS/LZX on Windows, APFS on macOS) and read straight from
  the compressed copy, so nothing is unpacked. GeoCLIP is loaded only while a photo is being analysed. Its
  model files live inside its component folder, so removing it frees everything, and its packages never
  replace Panoptes' own.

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
