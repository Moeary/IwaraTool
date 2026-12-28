"""Settings card registry. Group order and site visibility live in presentation.settings.groups."""
from .agents import AgentsCard
from .asmr import AsmrCard
from .dlsite import DlsiteAccountCard, DlsiteCard
from .accounts import (AsmrAccountCard, HanimeAccountCard, IwaraAccountCard, IwaraApiCard, ProxyCard,
                       RequestPolicyCard)
from .appearance import AppearanceCard, CoverPerformanceCard, FontCard, LanguageCard, LookCard, WindowCard
from .browsing import (
    CardClicksCard,
    CoverQualityCard,
    HomeCacheCard,
    HomeLayoutCard,
    PlaybackCard,
    RatingCard,
)
from .discovery import (
    SearchBridgeCard,
    SearchEngineCard,
    SearchHistoryCard,
    SearchLimitCard,
    SubscriptionAutomationCard,
    SubscriptionPromptCard,
)
from .downloads import Aria2Card, BehaviorCard, ConcurrencyCard, DownloadDirCard, DownloadPolicyCard
from .nas import NasCard, PairedDevicesCard
from .support import AboutCard, DataPathsCard, FeedbackCard, MaintenanceCard, UpdatesCard
from .site_list import SitesCard
from .sites import (EmbyCard, EmbyDownloadsCard, HanimeHomeCard, HanimeMediaCard, HanimeSiteCard, IwaraMediaCard,
                    JellyfinCard, JellyfinDownloadsCard)
from .history import PlayHistoryCard, PrivacyCard
from .media_playback import MediaPlaybackCard
from .tools import FfmpegCard, ShortcutsCard
from .translation import TranslationCard

CARDS = {
    "appearance": AppearanceCard,
    "font": FontCard,
    "language": LanguageCard,
    "updates": UpdatesCard,
    "data_paths": DataPathsCard,
    "home_layout": HomeLayoutCard,
    "home_cache": HomeCacheCard,
    "rating": RatingCard,
    "look": LookCard,
    "about": AboutCard,
    "feedback": FeedbackCard,
    "proxy": ProxyCard,
    "download_dir": DownloadDirCard,
    "nas": NasCard,
    "paired_devices": PairedDevicesCard,
    "behavior": BehaviorCard,
    "concurrency": ConcurrencyCard,
    "download_policy": DownloadPolicyCard,
    "aria2": Aria2Card,
    "search_engine": SearchEngineCard,
    "search_history": SearchHistoryCard,
    "search_limit": SearchLimitCard,
    "search_bridge": SearchBridgeCard,
    "subscription_automation": SubscriptionAutomationCard,
    "subscription_prompt": SubscriptionPromptCard,
    "cover_performance": CoverPerformanceCard,
    "ffmpeg": FfmpegCard,
    "window": WindowCard,
    "mcp": AgentsCard,
    "card_clicks": CardClicksCard,
    "cover_quality": CoverQualityCard,
    "playback": PlaybackCard,
    "translation": TranslationCard,
    "play_history": PlayHistoryCard,
    "privacy_mode": PrivacyCard,
    "media_playback": MediaPlaybackCard,
    "request_policy": RequestPolicyCard,
    "maintenance": MaintenanceCard,
    "shortcuts": ShortcutsCard,
    "asmr": AsmrCard,
    "sites": SitesCard,
    # A site's own page
    "iwara_account": IwaraAccountCard,
    "iwara_media": IwaraMediaCard,
    "iwara_api": IwaraApiCard,
    "hanime_site": HanimeSiteCard,
    "hanime_account": HanimeAccountCard,
    "hanime_media": HanimeMediaCard,
    "hanime_home": HanimeHomeCard,
    "asmr_account": AsmrAccountCard,
    "dlsite": DlsiteCard,
    "dlsite_account": DlsiteAccountCard,
    "jellyfin": JellyfinCard,
    "jellyfin_downloads": JellyfinDownloadsCard,
    "emby": EmbyCard,
    "emby_downloads": EmbyDownloadsCard,
}
