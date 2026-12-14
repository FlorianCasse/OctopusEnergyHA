"""Constants for the OEFR Energy integration."""

from zoneinfo import ZoneInfo

DOMAIN = "octopus_french"

CONF_ACCOUNT_NUMBER = "account_number"
CONF_REFRESH_TOKEN = "refresh_token"
CONF_REFRESH_TOKEN_EXPIRY = "refresh_token_expiry"

LEDGER_TYPE_ELECTRICITY = "FRA_ELECTRICITY_LEDGER"
LEDGER_TYPE_GAS = "FRA_GAS_LEDGER"
LEDGER_TYPE_POT = "POT_LEDGER"

DEFAULT_SCAN_INTERVAL = 60

INTELLIGENT_SCAN_INTERVAL = 5

# Smart-charge history (lot 2).
DISPATCH_EVENT_COMPLETED = "octopus_french_dispatch_completed"
HISTORY_COLLECT_INTERVAL_MIN = 30
HISTORY_PAGE_SIZE = 20
HISTORY_REDUCED_PAGE_SIZE = 5
HISTORY_MAX_PAGES = 5
HISTORY_LOOKBACK_DAYS = 7
HISTORY_CURSOR_OVERLAP_HOURS = 48
HISTORY_WINDOW_RETENTION_HOURS = 48
HISTORY_RETENTION_DAYS = 400
HISTORY_MAX_SESSIONS = 2000
# Serialized (compact JSON) size cap of the sessions attribute (recorder limit 16 KB).
HISTORY_ATTR_MAX_BYTES = 12000
HISTORY_ATTR_SESSIONS = 20
HISTORY_S2_MAX_CONSECUTIVE_400 = 3

# Smart-charge "in progress" binary sensor: the planned windows are trusted for
# this long after the last usable flexPlannedDispatches answer.
DISPATCH_PLANNED_MAX_AGE_MINUTES = 60
# currentState values that force the sensor off whatever the windows say.
DISPATCH_BLOCKING_STATES = frozenset(
    {
        "BOOSTING",
        "SMART_CONTROL_OFF",
        "SMART_CONTROL_NOT_AVAILABLE",
        "LOST_CONNECTION",
        "RETIRED",
        "PENDING_RETIREMENT",
    }
)
# Estimated pot credit (lot 4, estimation mode): flat rule in EUR per piloted kWh.
CREDIT_ESTIMATE_FLAT_EUR_PER_KWH = 0.08
# The cumul starts at the first observation, never before this local date.
CREDIT_ESTIMATE_START_DATE = "2026-12-13"
# completedDispatches (S1) only serves about this many hours back: a longer
# silence between two successful collections may have lost sessions.
CREDIT_ESTIMATE_S1_WINDOW_HOURS = 12
FAN_CLUB_SCAN_INTERVAL = 15
PREVIOUS_MONTH_OVERLAP_DAYS = 7

SERVICE_FORCE_UPDATE = "force_update"
SERVICE_RECOMPUTE_STATISTICS = "recompute_statistics"
SERVICE_PURGE_ORPHAN_STATISTICS = "purge_orphan_statistics"
SERVICE_PROBE_MEASUREMENT_GRANULARITY = "probe_measurement_granularity"

ISSUE_HC_FALLBACK_LINKY = "hc_fallback_linky_{}"
ISSUE_UNKNOWN_CONSUMPTION_LABEL = "unknown_consumption_label_{}"
ISSUE_API_BLOCKED = "api_blocked"

TARIFF_TYPE_TEMPO = "TEMPO"
TEMPO_TIME_ZONE = ZoneInfo("Europe/Paris")
TARIFF_TYPE_HPHC_TWO_SEASON = "HPHC_2_SAISONS"

TEMPO_STATISTICS_LABELS: frozenset[str] = frozenset(
    {
        "CONSUMPTION_OCTOFLEX_4_V4_HPE_0.0_37.0",
        "CONSUMPTION_OCTOFLEX_4_V4_HCE_0.0_37.0",
        "CONSUMPTION_OCTOFLEX_4_V4_HPHI_0.0_37.0",
        "CONSUMPTION_OCTOFLEX_4_V4_HCHI_0.0_37.0",
        "CONSUMPTION_OCTOFLEX_4_V4_HPP_0.0_37.0",
        "CONSUMPTION_OCTOFLEX_4_V4_HCP_0.0_37.0",
    }
)

TEMPO_SHORT_LABELS: frozenset[str] = frozenset(
    {
        "TEMPO_ETE_HP",
        "TEMPO_ETE_HC",
        "TEMPO_HIVER_HP",
        "TEMPO_HIVER_HC",
        "TEMPO_ROUGE_HP",
        "TEMPO_ROUGE_HC",
    }
)

TEMPO_PRODUCT_CODE_KEYWORDS: tuple[str, ...] = ("TEMPO", "OCTOFLEX")

TEMPO_TEMPORAL_CLASS_CODES: frozenset[str] = frozenset(
    {"HPP", "HCP", "HPHI", "HCHI", "HPE", "HCE"}
)

TWO_SEASON_TEMPORAL_CLASS_TO_SEASON: dict[str, str] = {
    "HPB": "ETE",
    "HCB": "ETE",
    "HPH": "HIVER",
    "HCH": "HIVER",
}

TWO_SEASON_TEMPORAL_CLASS_CODES: frozenset[str] = frozenset(
    TWO_SEASON_TEMPORAL_CLASS_TO_SEASON
)

TWO_SEASON_CANONICAL_LABELS: frozenset[str] = frozenset(
    {
        "HEURES_PLEINES_ETE",
        "HEURES_CREUSES_ETE",
        "HEURES_PLEINES_HIVER",
        "HEURES_CREUSES_HIVER",
    }
)

TEMPO_CALENDAR_COLORS: frozenset[str] = frozenset({"ETE", "HIVER", "ROUGE"})

TEMPO_TEMPORAL_CLASS_TO_COLOR: dict[str, str] = {
    "HPP": "ROUGE",
    "HCP": "ROUGE",
    "HPHI": "HIVER",
    "HCHI": "HIVER",
    "HPE": "ETE",
    "HCE": "ETE",
}

FRENCH_MONTH_NUMBERS: dict[str, int] = {
    "janvier": 1,
    "février": 2,
    "mars": 3,
    "avril": 4,
    "mai": 5,
    "juin": 6,
    "juillet": 7,
    "août": 8,
    "septembre": 9,
    "octobre": 10,
    "novembre": 11,
    "décembre": 12,
}

TEMPO_DEFAULT_SEASON_MONTHS: dict[str, tuple[int, int]] = {
    "ETE": (4, 10),
    "HIVER": (11, 3),
}

TWO_SEASON_DEFAULT_SEASON_MONTHS: dict[str, tuple[int, int]] = {
    "ETE": (4, 10),
    "HIVER": (11, 3),
}

ENERGY_KEY_TO_LABEL: dict[str, str] = {
    "energy_base": "BASE",
    "energy_peak_hours": "HEURES_PLEINES",
    "energy_off_peak_hours": "HEURES_CREUSES",
    "energy_tempo_ete_hp": "CONSUMPTION_OCTOFLEX_4_V4_HPE_0.0_37.0",
    "energy_tempo_ete_hc": "CONSUMPTION_OCTOFLEX_4_V4_HCE_0.0_37.0",
    "energy_tempo_hiver_hp": "CONSUMPTION_OCTOFLEX_4_V4_HPHI_0.0_37.0",
    "energy_tempo_hiver_hc": "CONSUMPTION_OCTOFLEX_4_V4_HCHI_0.0_37.0",
    "energy_tempo_rouge_hp": "CONSUMPTION_OCTOFLEX_4_V4_HPP_0.0_37.0",
    "energy_tempo_rouge_hc": "CONSUMPTION_OCTOFLEX_4_V4_HCP_0.0_37.0",
    "energy_summer_peak_hours": "HEURES_PLEINES_ETE",
    "energy_summer_off_peak_hours": "HEURES_CREUSES_ETE",
    "energy_winter_peak_hours": "HEURES_PLEINES_HIVER",
    "energy_winter_off_peak_hours": "HEURES_CREUSES_HIVER",
}

PEAK_ENERGY_KEYS: tuple[str, ...] = (
    "energy_peak_hours",
    "energy_summer_peak_hours",
    "energy_winter_peak_hours",
    "energy_tempo_ete_hp",
    "energy_tempo_hiver_hp",
    "energy_tempo_rouge_hp",
)

OFF_PEAK_ENERGY_KEYS: tuple[str, ...] = (
    "energy_off_peak_hours",
    "energy_summer_off_peak_hours",
    "energy_winter_off_peak_hours",
    "energy_tempo_ete_hc",
    "energy_tempo_hiver_hc",
    "energy_tempo_rouge_hc",
)

COST_KEY_TO_LABEL: dict[str, str] = {
    "cost_base": "BASE",
    "cost_peak_hours": "HEURES_PLEINES",
    "cost_off_peak_hours": "HEURES_CREUSES",
    "cost_tempo_ete_hp": "CONSUMPTION_OCTOFLEX_4_V4_HPE_0.0_37.0",
    "cost_tempo_ete_hc": "CONSUMPTION_OCTOFLEX_4_V4_HCE_0.0_37.0",
    "cost_tempo_hiver_hp": "CONSUMPTION_OCTOFLEX_4_V4_HPHI_0.0_37.0",
    "cost_tempo_hiver_hc": "CONSUMPTION_OCTOFLEX_4_V4_HCHI_0.0_37.0",
    "cost_tempo_rouge_hp": "CONSUMPTION_OCTOFLEX_4_V4_HPP_0.0_37.0",
    "cost_tempo_rouge_hc": "CONSUMPTION_OCTOFLEX_4_V4_HCP_0.0_37.0",
    "cost_summer_peak_hours": "HEURES_PLEINES_ETE",
    "cost_summer_off_peak_hours": "HEURES_CREUSES_ETE",
    "cost_winter_peak_hours": "HEURES_PLEINES_HIVER",
    "cost_winter_off_peak_hours": "HEURES_CREUSES_HIVER",
}
