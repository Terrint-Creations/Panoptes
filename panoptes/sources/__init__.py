"""Source registry. Add a new source by appending an instance to SOURCES."""
from __future__ import annotations

from panoptes.sources.archives import ArchivedAccountsSource, RedditHistorySource
from panoptes.sources.flights import AircraftSource, FlightSource
from panoptes.sources.vehicles import OwnedVehiclesSource, VehicleRegisterSource
from panoptes.sources.boats import OwnedBoatsSource, ShipRegisterSource
from panoptes.sources.alphabets import AlphabetSource
from panoptes.sources.homes import CivicRecordsSource, HomesSource
from panoptes.sources.accounts import AccountsSource, WalledAccountsSource
from panoptes.sources.base import Context, SearchOptions, Source
from panoptes.sources.breaches import (BreachDirectorySource, CombNameSource, LeakLookupSource, CombSource, HIBPSource, InfostealerSource, LeakCheckSource, XposedOrNotSource)
from panoptes.sources.company import (CompaniesHouseSource, EDGARSource, GLEIFSource, LittleSisSource,
                                      OpenCorporatesSource, OpenSanctionsSource)
from panoptes.sources.community import CommunityProfilesSource
from panoptes.sources.crypto import CryptoWalletSource, Web3IdentitySource
from panoptes.sources.education import CertificatesSource, EducationSource
from panoptes.sources.exposure import ExposureInferenceSource, RansomwareSource, SiteBreachSource
from panoptes.sources.infra import (ASNSource, MailSecuritySource, ThreatFeedsSource, VulnIntelSource, WebSecuritySource)
from panoptes.sources.objects import HashLookupSource, MacVendorSource, VINSource
from panoptes.sources.works import EmailFootprintSource, OrganisationRecordsSource, PublishedWorksSource
from panoptes.sources.forums import EmailTracesSource, ForumProfilesSource
from panoptes.sources.library import LibrarySource
from panoptes.sources.justice import CourtRecordsSource, LicencesSource, WatchListsSource
from panoptes.sources.localpress import BritainSource, GermanySource, IcelandLocalSource
from panoptes.sources.nordic import EuropeSource, IcelandSource, NordicSource
from panoptes.sources.pursuits import PursuitsSource
from panoptes.sources.interests import InterestProfilesSource, PackageAuthorsSource
from panoptes.sources.clues import ClueSearchSource
from panoptes.sources.darkweb import AhmiaSource, OnionScanSource, OnionSearchSource
from panoptes.sources.deep import AltAccountSource, SiteDiscoverySource, UsernameDomainsSource
from panoptes.sources.domain import DNSSource, RDAPDomainSource, SubdomainSource, WaybackSource, WebsiteSource
from panoptes.sources.email import (EmailBasicsSource, EmailSitesSource, GoogleAccountSource, GravatarSource,
                                    PGPKeySource, RegistrationSource)
from panoptes.sources.files import FileMetadataSource
from panoptes.sources.geo import LocationSource, WigleSource
from panoptes.sources.github import GitHubEmailSource, GitHubProfileSource
from panoptes.sources.harvester import HarvesterSource
from panoptes.sources.images import ImageIntelSource
from panoptes.sources.ip import GeoIPSource, InternetDBSource, RDAPIPSource, ReverseDNSSource
from panoptes.sources.phone import (NameLeadsSource, NameUsernamesSource, NumverifySource, PhoneInfoSource,
                                    PhoneLeadsSource, PhoneRegistrationSource)
from panoptes.sources.platforms import PlatformProfilesSource, ProfileMetadataSource
from panoptes.sources.records import (OffshoreLeaksSource, SexOffenderRegistrySource, USASpendingSource,
                                      USRecordsSource)
from panoptes.sources.recon import DNSBruteSource, LookalikeSource, TLSCertificateSource
from panoptes.sources.social import (InstagramSource, LinkPagesSource, RedditSource, TelegramSource, TikTokSource,
                                     XSource)
from panoptes.sources.openrecords import USOpenRecordsSource
from panoptes.sources.threat import AbuseReportsSource, DomainReputationSource, IPReputationSource
from panoptes.sources.urls import HistoricalURLSource
from panoptes.sources.emailfind import EmailDiscoverySource
from panoptes.sources.imageanalysis import (AIVisionSource, ImageLocationVerdictSource, ImageTextSource,
                                           VisualGeolocationSource)
from panoptes.sources.people import (DevRegistriesSource, NameDirectorySource, ProfileHistorySource, ReverseIPSource,
                                     WikidataSource)
from panoptes.sources.profiles import PlatformIntelSource
from panoptes.sources.social_direct import (SocialPageReaderSource, EmailIdentitySource, FacebookSource, GamingSource, LinkedInSource,
                                            SocialDiscoverySource, SteamSource)
from panoptes.sources.synthesis import AliasSource, LocationSynthesisSource
from panoptes.sources.more import FediverseSource, ProtonSource
from panoptes.sources.sitereader import SiteReaderSource
from panoptes.sources.registries import (CodeSearchSource, CzechRegistrySource, DenmarkRegistrySource,
                                         EstoniaRegistrySource, FinlandRegistrySource, FranceRegistrySource,
                                         IcelandRegistrySource, LatviaRegistrySource, NorwayRegistrySource,
                                         SlovakiaRegistrySource)
from panoptes.sources.whitepages import WhitePagesSource
from panoptes.sources.peoplesearch import USPeopleSource
from panoptes.sources.contests import ContestSource
from panoptes.sources.pagefacts import PageFactsSource
from panoptes.sources.olympiads import OlympiadSource
from panoptes.sources.at_address import AtAddressSource
from panoptes.sources.address_registers import AddressRegistersSource, IcelandLandSource
from panoptes.sources.iceland_open import (IntellectualPropertySource, RaceResultsSource, ReykjavikRaceSource, ReykjavikSource, TourismSource,
                                           TransportSource)
from panoptes.sources.idnumbers import IdNumberSource
from panoptes.sources.links import AdAccountSource, LinkSource
from panoptes.sources.property import PropertyOwnersSource
from panoptes.sources.uk_fleet import UKFleetSource
from panoptes.sources.userscan import EmailScanSource, ProfileScanSource
from panoptes.sources.leakdb import (CombUsernameSource, DeHashedSource, IntelXSource, LeakCheckProSource,
                                     SnusbaseSource)
from panoptes.sources.social_login import FacebookSearchSource, InstagramSearchSource, LinkedInSearchSource
from panoptes.sources.world import WorldCompaniesSource, WorldRegistersSource
from panoptes.sources.worldprofiles import WorldProfilesSource
from panoptes.sources.websearch import CorrelatedSearchSource, NewsSource, PublicRecordsSource, WebSearchSource

SOURCES: list[Source] = [
    # username
    AccountsSource(), WalledAccountsSource(), ProfileScanSource(), FediverseSource(), GitHubProfileSource(), PlatformProfilesSource(), XSource(), InstagramSource(), TikTokSource(),
    TelegramSource(), RedditSource(), RedditHistorySource(), ArchivedAccountsSource(), PlatformIntelSource(), UsernameDomainsSource(), LeakCheckSource(), OlympiadSource(), ContestSource(), LeakLookupSource(), BreachDirectorySource(), CombNameSource(),
    InfostealerSource(), ProfileMetadataSource(), LinkPagesSource(), SiteDiscoverySource(), AltAccountSource(),
    EmailDiscoverySource(), AliasSource(), DevRegistriesSource(), ProfileHistorySource(), FacebookSource(),
    LinkedInSource(), SteamSource(), GamingSource(), SocialDiscoverySource(), FacebookSearchSource(),
    LinkedInSearchSource(), InstagramSearchSource(), CommunityProfilesSource(), InterestProfilesSource(),
    PackageAuthorsSource(), Web3IdentitySource(), WorldProfilesSource(),
    # search engines, news, public records
    WebSearchSource(), CorrelatedSearchSource(), PageFactsSource(), NewsSource(), PublicRecordsSource(),
    # email
    EmailBasicsSource(), EmailIdentitySource(), RegistrationSource(), EmailScanSource(), EmailSitesSource(), GravatarSource(), GoogleAccountSource(),
    GitHubEmailSource(), PGPKeySource(), XposedOrNotSource(), HIBPSource(), CombSource(), CombUsernameSource(), ProtonSource(),
    DeHashedSource(), SnusbaseSource(), LeakCheckProSource(), IntelXSource(), EmailFootprintSource(), ExposureInferenceSource(),
    # phone / name
    PhoneInfoSource(), PhoneRegistrationSource(), NumverifySource(), PhoneLeadsSource(), NameUsernamesSource(), AlphabetSource(),
    NameLeadsSource(), NameDirectorySource(), WikidataSource(), WhitePagesSource(), USPeopleSource(), SocialPageReaderSource(), PublishedWorksSource(), PursuitsSource(), IcelandSource(), IcelandLocalSource(), BritainSource(), GermanySource(), NordicSource(), EuropeSource(), ForumProfilesSource(), EmailTracesSource(), ClueSearchSource(),
    # companies & people networks
    SexOffenderRegistrySource(), USRecordsSource(), USOpenRecordsSource(), OffshoreLeaksSource(), USASpendingSource(),
    GLEIFSource(), OpenCorporatesSource(), CompaniesHouseSource(), EDGARSource(), LittleSisSource(), OpenSanctionsSource(),
    IcelandRegistrySource(), NorwayRegistrySource(), DenmarkRegistrySource(), FinlandRegistrySource(),
    FranceRegistrySource(), CzechRegistrySource(), SlovakiaRegistrySource(), EstoniaRegistrySource(),
    LatviaRegistrySource(), CodeSearchSource(), OrganisationRecordsSource(), SiteBreachSource(), RansomwareSource(),
    # domain
    DNSSource(), RDAPDomainSource(), SubdomainSource(), DNSBruteSource(), TLSCertificateSource(), WebsiteSource(),
    SiteReaderSource(),
    HarvesterSource(), HistoricalURLSource(), LookalikeSource(), DomainReputationSource(), WaybackSource(),
    ThreatFeedsSource(), MailSecuritySource(), WebSecuritySource(),
    # ip
    GeoIPSource(), RDAPIPSource(), InternetDBSource(), IPReputationSource(), AbuseReportsSource(), ReverseDNSSource(), ReverseIPSource(), VulnIntelSource(), ASNSource(),
    # cars, aircraft, flights
    VehicleRegisterSource(), AircraftSource(), FlightSource(), OwnedVehiclesSource(),
    ShipRegisterSource(), UKFleetSource(), OwnedBoatsSource(), HomesSource(), PropertyOwnersSource(), AtAddressSource(),
    CivicRecordsSource(), WorldRegistersSource(), WorldCompaniesSource(), EducationSource(), CertificatesSource(),
    LicencesSource(), CourtRecordsSource(), WatchListsSource(), LibrarySource(),
    IcelandLandSource(), ReykjavikSource(), ReykjavikRaceSource(), TourismSource(), TransportSource(), AddressRegistersSource(),
    RaceResultsSource(), IntellectualPropertySource(),
    # links, tracking IDs, ID and account numbers
    LinkSource(), AdAccountSource(), IdNumberSource(),
    # geo / wifi
    LocationSource(), WigleSource(), MacVendorSource(),
    # dark web
    AhmiaSource(), OnionSearchSource(), OnionScanSource(),
    # crypto / files / images
    CryptoWalletSource(), HashLookupSource(), VINSource(), FileMetadataSource(), ImageTextSource(), AIVisionSource(), VisualGeolocationSource(),
    ImageIntelSource(), ImageLocationVerdictSource(),
    # cross-source synthesis
    LocationSynthesisSource(),
]


def sources_for(kind: str) -> list[Source]:
    return [s for s in SOURCES if kind in s.kinds]


def get_source(name: str) -> Source | None:
    return next((s for s in SOURCES if s.name == name), None)


__all__ = ["SOURCES", "Context", "SearchOptions", "Source", "sources_for", "get_source"]
