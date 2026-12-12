from __future__ import annotations

import json
import re
import threading
import time
import unicodedata
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from urllib.parse import quote
from urllib.request import Request, urlopen

from .models import ParsedItem

API_URL = "https://poe.ninja/poe1/api/economy/current/dense/overviews"
STASH_OVERVIEW_URL = "https://poe.ninja/poe1/api/economy/stash/current/item/overview"
POE2_STASH_OVERVIEW_URL = "https://poe.ninja/poe2/api/economy/stash/current/item/overview"
POE2_EXCHANGE_OVERVIEW_URL = "https://poe.ninja/poe2/api/economy/exchange/current/overview"
CACHE_TTL_SECONDS = 31 * 60
POE2_EXPEDITION_REWARD_TYPES = (
    "Currency", "Expedition", "UncutGems", "Runes", "Verisium",
)
POE2_AUGMENT_TYPES = ("Runes", "SoulCores", "Ultimatum", "Idols", "Abyss")

_UNIQUE_TYPES = {
    "UniqueJewel", "ForbiddenJewel", "UniqueFlask", "UniqueWeapon", "UniqueArmour",
    "UniqueAccessory", "UniqueMap", "UniqueRelic", "UniqueIdol", "UniqueTincture",
}
_EXACT_TYPES_BY_CATEGORY = {
    "currency": {"Currency", "Fragment", "Essence", "Fossil", "Resonator", "Scarab", "Oil",
                 "DeliriumOrb", "Artifact", "Tattoo", "Omen", "Vial", "Incubator", "Runegraft",
                 "DjinnCoin", "Astrolabe", "Ducat", "EnshroudingCrystal", "AllflameEmber",
                 "Thread"},
    "divination_card": {"DivinationCard"},
    "captured_beast": {"Beast"},
    "invitation": {"Invitation"},
    "incursion_item": {"IncursionTemple"},
    "scarab": {"Scarab"},
    "corpse": {"Corpse"},
}
_MAP_TYPES = {"Map", "BlightedMap", "BlightRavagedMap", "ValdoMap"}
POE2_FRAGMENT_EXCHANGE_NAMES = frozenset({
    "Ancient Crisis Fragment", "Azmeri Reliquary Key", "Breachlord Sac",
    "Call of the Shadows", "Cowardly Fate", "Deadly Fate", "Faded Crisis Fragment",
    "Kulemak's Invitation", "Olroth's Reliquary Key", "Origin Core", "Origin Cradle",
    "Origin Spark", "Raven's Reflection", "Ritualistic Reliquary Key", "Simulacrum",
    "Tangmazu's Reliquary Key", "The Arbiter's Reliquary Key",
    "The Trialmaster's Reliquary Key", "The Triskelion Reforged",
    "Twilight Reliquary Key", "Victorious Fate", "Weathered Crisis Fragment",
    "Xesht's Reliquary Key", "Zarokh's Reliquary Key: Against the Darkness",
})
POE2_EXPEDITION_SAGA_NAMES = frozenset({
    "Aldur's Saga", "Medved's Saga", "Olroth's Saga", "Uhtred's Saga",
    "Vorana's Saga",
})
POE2_OMEN_ITEM_CLASSES = frozenset({"Omens", "Omen", "お告げ"})
POE2_RITUAL_EXCHANGE_NAMES = frozenset({
    "An Audience with the King", "Head of the King",
})
POE2_BREACH_EXCHANGE_NAMES = frozenset({"Breachstone"})


@dataclass(frozen=True)
class PoeNinjaPrice:
    name: str
    variant: str | None
    chaos: float
    graph: tuple[float | None, ...]
    url: str
    divine_chaos: float | None = None
    total_change: float | None = None
    source_type: str | None = None
    quote_amount: float | None = None
    quote_currency: str | None = None

    def display_price_parts(self) -> tuple[str, str]:
        if self.quote_amount is not None and self.quote_currency:
            return _display_number(self.quote_amount), self.quote_currency
        if self.divine_chaos and self.chaos >= self.divine_chaos * 0.94:
            value = self.chaos / self.divine_chaos
            return _display_number(value), "divine"
        return _display_number(self.chaos), "chaos"

    def display_price(self) -> str:
        amount, currency = self.display_price_parts()
        suffix = "div" if currency == "divine" else currency
        return f"{amount} {suffix}"

    def graph_points(self) -> tuple[float, ...]:
        return tuple(float(value) for value in self.graph if value is not None)

    def trend_summary(self) -> tuple[str, str] | None:
        change = self.total_change
        if change is None:
            points = self.graph_points()
            change = points[-1] if points else None
        if change is None:
            return None
        rounded = round(change)
        if rounded > 0:
            return "↗", f"+{rounded}%"
        if rounded < 0:
            return "↘", f"{rounded}%"
        return "→", "0%"


def _display_number(value: float) -> str:
    if abs(value) < 1:
        return f"{value:.2f}".rstrip("0").rstrip(".")
    if abs(value) < 10:
        return f"{value:.1f}".rstrip("0").rstrip(".")
    return str(round(value))


def _default_fetcher(league: str) -> dict:
    url = f"{API_URL}?league={quote(league, safe='')}&language=en"
    request = Request(url, headers={"User-Agent": "PoENavi/poetore"})
    with urlopen(request, timeout=30) as response:
        return json.load(response)


def _default_stash_fetcher(league: str, type_name: str) -> dict:
    url = (
        f"{STASH_OVERVIEW_URL}?league={quote(league, safe='')}"
        f"&type={quote(type_name, safe='')}"
    )
    request = Request(url, headers={"User-Agent": "PoENavi/poetore"})
    with urlopen(request, timeout=30) as response:
        return json.load(response)


def _default_poe2_fetcher(league: str, type_name: str) -> dict:
    url = (
        f"{POE2_STASH_OVERVIEW_URL}?league={quote(league, safe='')}"
        f"&type={quote(type_name, safe='')}"
    )
    request = Request(url, headers={"User-Agent": "PoENavi/poetore"})
    with urlopen(request, timeout=30) as response:
        return json.load(response)


def _default_poe2_exchange_fetcher(league: str, type_name: str) -> dict:
    url = (
        f"{POE2_EXCHANGE_OVERVIEW_URL}?league={quote(league, safe='')}"
        f"&type={quote(type_name, safe='')}"
    )
    request = Request(url, headers={"User-Agent": "PoENavi/poetore"})
    with urlopen(request, timeout=30) as response:
        return json.load(response)


def _slug(value: str) -> str:
    normalized = unicodedata.normalize("NFKD", value)
    normalized = re.sub(r"[^a-zA-Z0-9:\- ]", "", normalized).lower()
    return normalized.replace(" ", "-")


def _league_slug(league: str) -> str:
    if league == "Standard":
        return "standard"
    if league == "Hardcore":
        return "hardcore"
    hardcore = league.startswith(("Hardcore ", "HC "))
    value = league.removeprefix("Hardcore ").removeprefix("HC ").lower().replace(" ", "")
    return f"{value}hc" if hardcore else value


def _poe2_core_rate(core: dict, source: str, target: str) -> float | None:
    primary = str(core.get("primary", "")).casefold()
    rates = core.get("rates") or {}

    def relative_value(currency: str) -> float | None:
        if currency.casefold() == primary:
            return 1.0
        try:
            value = float(rates.get(currency.casefold(), 0))
        except (TypeError, ValueError):
            return None
        return value if value > 0 else None

    source_value = relative_value(source)
    target_value = relative_value(target)
    if source_value is None or target_value is None:
        return None
    return target_value / source_value


def _line_url(league: str, overview_url: str, line: dict) -> str:
    details = str(line.get("name", ""))
    if line.get("variant"):
        details += f", {line['variant']}"
    return f"https://poe.ninja/poe1/economy/{_league_slug(league)}/{overview_url}/{_slug(details)}"


_URL_BY_TYPE = {
    "Currency": "currency", "Fragment": "fragments", "DivinationCard": "divination-cards",
    "Essence": "essences", "Fossil": "fossils", "Resonator": "resonators",
    "Scarab": "scarabs", "Oil": "oils", "DeliriumOrb": "delirium-orbs",
    "Artifact": "artifacts", "Tattoo": "tattoos", "Omen": "omens", "Vial": "vials",
    "Incubator": "incubators", "Runegraft": "runegrafts", "DjinnCoin": "djinn-coins",
    "Astrolabe": "astrolabes", "Ducat": "ducats",
    "Thread": "threads",
    "Corpse": "corpses",
    "EnshroudingCrystal": "enshrouding-crystals", "AllflameEmber": "allflame-embers", "Beast": "beasts",
    "Invitation": "invitations", "Map": "maps", "BlightedMap": "blighted-maps",
    "BlightRavagedMap": "blight-ravaged-maps", "ValdoMap": "valdo-maps",
    "IncursionTemple": "incursion-temples", "UniqueJewel": "unique-jewels",
    "ForbiddenJewel": "unique-jewels", "UniqueFlask": "unique-flasks",
    "UniqueWeapon": "unique-weapons", "UniqueArmour": "unique-armours",
    "UniqueAccessory": "unique-accessories", "UniqueMap": "unique-maps",
    "UniqueRelic": "unique-relics", "UniqueIdol": "unique-idols",
    "UniqueTincture": "unique-tinctures", "SkillGem": "skill-gems", "ImbuedGem": "skill-gems",
}


class PoeNinjaPriceService:
    """poe.ninja価格一覧の取得・キャッシュ・高信頼度照合をUIから分離する。"""

    def __init__(
        self,
        fetcher: Callable[[str], dict] = _default_fetcher,
        stash_fetcher: Callable[[str, str], dict] = _default_stash_fetcher,
        clock: Callable[[], float] = time.monotonic,
        poe2_fetcher: Callable[[str, str], dict] = _default_poe2_fetcher,
        poe2_exchange_fetcher: Callable[[str, str], dict] = _default_poe2_exchange_fetcher,
    ):
        self._fetcher = fetcher
        self._stash_fetcher = stash_fetcher
        self._poe2_fetcher = poe2_fetcher
        self._poe2_exchange_fetcher = poe2_exchange_fetcher
        self._clock = clock
        self._cache: dict[str, tuple[float, dict]] = {}
        self._stash_cache: dict[tuple[str, str], tuple[float, dict]] = {}
        self._poe2_cache: dict[tuple[str, str], tuple[float, dict]] = {}
        self._poe2_exchange_cache: dict[tuple[str, str], tuple[float, dict]] = {}
        self._poe2_exchange_fetch_locks: dict[tuple[str, str], threading.Lock] = {}
        self._lock = threading.Lock()

    def clear(self):
        with self._lock:
            self._cache.clear()
            self._stash_cache.clear()
            self._poe2_cache.clear()
            self._poe2_exchange_cache.clear()

    def _poe2_unique_conversion_core(self, payload: dict, league: str) -> dict:
        """Return rates that can normalize a PoE2 unique price to Exalted."""
        conversion_core = payload.get("core") or {}
        primary_currency = str(conversion_core.get("primary", "")).casefold()
        if (
            _poe2_core_rate(conversion_core, primary_currency, "exalted") is not None
            and _poe2_core_rate(conversion_core, "divine", "exalted") is not None
        ):
            return conversion_core
        try:
            currency_payload = self._poe2_exchange_payload(league, "Currency")
            return currency_payload.get("core") or conversion_core
        except Exception:
            # 参考価格そのものは表示できるため、換算失敗時は元通貨を維持する。
            return conversion_core

    def lookup_poe2_unique(
        self,
        item: ParsedItem,
        league: str,
        *,
        trade_name: str | None = None,
        trade_base_type: str | None = None,
    ) -> PoeNinjaPrice | None:
        if not league or re.search(r"\(PL\d+\)$", league):
            return None
        type_name = _poe2_unique_overview_type(item.category)
        if type_name is None or item.rarity.casefold() not in {"unique", "ユニーク"}:
            return None
        payload = self._poe2_payload(league, type_name)
        conversion_core = self._poe2_unique_conversion_core(payload, league)
        return match_poe2_unique_price(
            payload,
            item,
            league,
            trade_name=trade_name,
            trade_base_type=trade_base_type,
            source_type=type_name,
            conversion_core=conversion_core,
        )

    def lookup_poe2_exchange(
        self,
        item: ParsedItem,
        league: str,
        *,
        trade_name: str | None = None,
        trade_base_type: str | None = None,
    ) -> PoeNinjaPrice | None:
        if not league or re.search(r"\(PL\d+\)$", league):
            return None
        type_names = _poe2_exchange_overview_types(item)
        if not type_names:
            return None
        for type_name in type_names:
            payload = self._poe2_exchange_payload(league, type_name)
            price = match_poe2_exchange_price(
                payload,
                item,
                league,
                trade_name=trade_name,
                trade_base_type=trade_base_type,
                source_type=type_name,
            )
            if price is not None:
                return price
        return None

    def lookup_poe2_identities(
        self, identities: tuple[tuple[str, str, str | None, str | None], ...], league: str,
    ) -> tuple[PoeNinjaPrice | None, ...]:
        """Resolve Related Items using only each row's pinned poe.ninja category."""
        if not league or re.search(r"\(PL\d+\)$", league):
            return tuple(None for _identity in identities)
        results = []
        for namespace, name, variant, type_name in identities:
            if not type_name:
                results.append(None)
                continue
            try:
                if namespace.upper() == "UNIQUE":
                    payload = self._poe2_payload(league, type_name)
                    conversion_core = self._poe2_unique_conversion_core(
                        payload, league,
                    )
                    results.append(match_poe2_unique_identity(
                        payload,
                        name,
                        variant,
                        league,
                        type_name,
                        conversion_core=conversion_core,
                    ))
                else:
                    payload = self._poe2_exchange_payload(league, type_name)
                    results.append(match_poe2_exchange_identity(
                        payload, name, league, type_name,
                    ))
            except Exception:
                # One optional price category must not hide the relationship list.
                results.append(None)
        return tuple(results)

    def lookup(
        self,
        item: ParsedItem,
        league: str,
        *,
        trade_name: str | None = None,
        trade_base_type: str | None = None,
    ) -> PoeNinjaPrice | None:
        if not league or re.search(r"\(PL\d+\)$", league):
            return None
        payload = self._payload(league)
        price = match_poe_ninja_price(
            payload, item, league, trade_name=trade_name, trade_base_type=trade_base_type,
        )
        if price is None or not price.source_type or price.source_type in {"Currency", "Fragment"}:
            return price
        try:
            current = self._stash_payload(league, price.source_type)
            return _refresh_from_stash_overview(price, current)
        except Exception:
            # 参考価格の補助取得失敗で通常検索を妨げず、dense API値へフォールバックする。
            return price

    def divine_chaos_rate(self, league: str) -> float | None:
        """Return the league's current Divine Orb value in Chaos Orbs."""
        if not league or re.search(r"\(PL\d+\)$", league):
            return None
        return divine_chaos_rate(self._payload(league))

    def divine_exalted_rate(self, league: str) -> float | None:
        """Return the PoE2 league's current Divine Orb value in Exalted Orbs."""
        if not league or re.search(r"\(PL\d+\)$", league):
            return None
        payload = self._poe2_exchange_payload(league, "Currency")
        return _poe2_core_rate(payload.get("core") or {}, "divine", "exalted")

    def exalted_chaos_rate(self, league: str) -> float | None:
        """Return the PoE2 league's current Exalted Orb value in Chaos Orbs."""
        if not league or re.search(r"\(PL\d+\)$", league):
            return None
        payload = self._poe2_exchange_payload(league, "Currency")
        return _poe2_core_rate(payload.get("core") or {}, "exalted", "chaos")

    def lookup_poe2_expedition_rewards(
        self, names: tuple[str, ...], league: str,
    ) -> dict[str, PoeNinjaPrice]:
        """Resolve exact English reward names across poe.ninja exchange categories."""
        wanted = tuple(dict.fromkeys(name.strip() for name in names if name.strip()))
        if not wanted or not league or re.search(r"\(PL\d+\)$", league):
            return {}

        payloads = self._fetch_poe2_exchange_categories(
            league, POE2_EXPEDITION_REWARD_TYPES,
        )

        resolved: dict[str, PoeNinjaPrice] = {}
        for type_name in POE2_EXPEDITION_REWARD_TYPES:
            payload = payloads.get(type_name)
            if payload is None:
                continue
            for name in wanted:
                if name in resolved:
                    continue
                price = match_poe2_exchange_identity(
                    payload, name, league, type_name,
                )
                if price is not None:
                    resolved[name] = price
        return resolved

    def lookup_poe2_augments(
        self, names: tuple[str, ...], league: str,
    ) -> dict[str, PoeNinjaPrice]:
        """Resolve only requested Rune/Soul Core names, rejecting ambiguity."""
        wanted = tuple(dict.fromkeys(name.strip() for name in names if name.strip()))
        if not wanted or not league or re.search(r"\(PL\d+\)$", league):
            return {}
        payloads = self._fetch_poe2_exchange_categories(league, POE2_AUGMENT_TYPES)
        matches: dict[str, list[PoeNinjaPrice]] = {name: [] for name in wanted}
        for type_name in POE2_AUGMENT_TYPES:
            payload = payloads.get(type_name)
            if payload is None:
                continue
            for name in wanted:
                price = match_poe2_exchange_identity(payload, name, league, type_name)
                if price is not None:
                    matches[name].append(price)
        return {
            name: rows[0] for name, rows in matches.items() if len(rows) == 1
        }

    def prefetch_poe2_expedition_rewards(self, league: str) -> int:
        """Warm the Expedition exchange cache outside the scan critical path."""
        if not league or re.search(r"\(PL\d+\)$", league):
            return 0
        return len(self._fetch_poe2_exchange_categories(
            league, POE2_EXPEDITION_REWARD_TYPES,
        ))

    def _fetch_poe2_exchange_categories(
        self, league: str, type_names: tuple[str, ...],
    ) -> dict[str, dict]:
        def fetch(type_name: str) -> tuple[str, dict]:
            return type_name, self._poe2_exchange_payload(league, type_name)

        payloads: dict[str, dict] = {}
        with ThreadPoolExecutor(max_workers=4) as executor:
            futures = {
                executor.submit(fetch, type_name): type_name
                for type_name in type_names
            }
            for future in as_completed(futures):
                try:
                    type_name, payload = future.result()
                except Exception:  # noqa: BLE001, S112 - optional category
                    continue
                payloads[type_name] = payload
        return payloads

    def lookup_identity(
        self, namespace: str, name: str, variant: str | None, league: str,
    ) -> PoeNinjaPrice | None:
        """Awakenedのquery IDで関連アイテムの参考価格を照合する。"""
        if not league or re.search(r"\(PL\d+\)$", league):
            return None
        return match_poe_ninja_identity(
            self._payload(league), namespace, name, variant, league,
        )

    def lookup_identities(
        self, identities: tuple[tuple[str, str, str | None], ...], league: str,
    ) -> tuple[PoeNinjaPrice | None, ...]:
        """関連品一式をdense overviewの単一インデックスからまとめて照合する。"""
        if not league or re.search(r"\(PL\d+\)$", league):
            return tuple(None for _identity in identities)
        payload = self._payload(league)
        overviews = _overview_lines(payload)
        divine_rate = divine_chaos_rate(payload)
        return tuple(
            _match_poe_ninja_identity_overviews(
                overviews, divine_rate, namespace, name, variant, league,
            )
            for namespace, name, variant in identities
        )

    def _payload(self, league: str) -> dict:
        with self._lock:
            cached = self._cache.get(league)
            now = self._clock()
            if cached and now - cached[0] < CACHE_TTL_SECONDS:
                return cached[1]
            payload = self._fetcher(league)
            if not isinstance(payload, dict):
                raise ValueError("poe.ninjaの応答形式を認識できませんでした。")
            self._cache[league] = (now, payload)
            return payload

    def _stash_payload(self, league: str, type_name: str) -> dict:
        key = (league, type_name)
        with self._lock:
            cached = self._stash_cache.get(key)
            now = self._clock()
            if cached and now - cached[0] < CACHE_TTL_SECONDS:
                return cached[1]
            payload = self._stash_fetcher(league, type_name)
            if not isinstance(payload, dict):
                raise ValueError("poe.ninjaの現行価格応答を認識できませんでした。")
            self._stash_cache[key] = (now, payload)
            return payload

    def _poe2_payload(self, league: str, type_name: str) -> dict:
        key = (league, type_name)
        with self._lock:
            cached = self._poe2_cache.get(key)
            now = self._clock()
            if cached and now - cached[0] < CACHE_TTL_SECONDS:
                return cached[1]
            payload = self._poe2_fetcher(league, type_name)
            if not isinstance(payload, dict):
                raise ValueError("poe.ninja PoE2の応答形式を認識できませんでした。")
            self._poe2_cache[key] = (now, payload)
            return payload

    def _poe2_exchange_payload(self, league: str, type_name: str) -> dict:
        key = (league, type_name)
        with self._lock:
            cached = self._poe2_exchange_cache.get(key)
            now = self._clock()
            if cached and now - cached[0] < CACHE_TTL_SECONDS:
                return cached[1]
            fetch_lock = self._poe2_exchange_fetch_locks.setdefault(
                key, threading.Lock(),
            )
        # Coalesce a background prefetch and an early user scan for the same
        # category without serializing unrelated categories.
        with fetch_lock:
            with self._lock:
                cached = self._poe2_exchange_cache.get(key)
                now = self._clock()
                if cached and now - cached[0] < CACHE_TTL_SECONDS:
                    return cached[1]
            payload = self._poe2_exchange_fetcher(league, type_name)
            if not isinstance(payload, dict):
                raise ValueError(
                    "poe.ninja PoE2 Currency Exchangeの応答形式を認識できませんでした。"
                )
            with self._lock:
                cached = self._poe2_exchange_cache.get(key)
                now = self._clock()
                if cached and now - cached[0] < CACHE_TTL_SECONDS:
                    return cached[1]
                self._poe2_exchange_cache[key] = (now, payload)
                return payload


def _refresh_from_stash_overview(price: PoeNinjaPrice, payload: dict) -> PoeNinjaPrice:
    details = price.name
    if price.variant:
        details += f", {price.variant}"
    details_id = _slug(details)
    lines = payload.get("lines", ())
    line = next((row for row in lines if str(row.get("detailsId", "")) == details_id), None)
    if line is None:
        return price
    chaos = float(line.get("chaosValue", 0))
    if chaos <= 0:
        return price
    sparkline = line.get("sparkLine") or {}
    graph = tuple(sparkline.get("data", ()))
    total_change = sparkline.get("totalChange")
    return PoeNinjaPrice(
        price.name, price.variant, chaos, graph, price.url, price.divine_chaos,
        float(total_change) if total_change is not None else None, price.source_type,
    )


def _overview_lines(payload: dict) -> dict[str, list[dict]]:
    result: dict[str, list[dict]] = {}
    seen: dict[str, set[tuple[str, str, float]]] = {}
    for group in ("currencyOverviews", "itemOverviews"):
        for overview in payload.get(group, ()):
            type_name = str(overview.get("type", ""))
            if type_name in _URL_BY_TYPE:
                target = result.setdefault(type_name, [])
                type_seen = seen.setdefault(type_name, set())
                for line in overview.get("lines", ()):
                    key = (
                        str(line.get("name", "")), str(line.get("variant", "")),
                        float(line.get("chaos", 0)),
                    )
                    if key not in type_seen:
                        type_seen.add(key)
                        target.append(line)
    return result


def divine_chaos_rate(payload: dict) -> float | None:
    """Extract a sane Divine Orb rate from poe.ninja's dense overview."""
    overviews = _overview_lines(payload)
    divine_line = next(
        (row for row in overviews.get("Currency", ()) if row.get("name") == "Divine Orb"),
        None,
    )
    if divine_line is None:
        return None
    rate = float(divine_line.get("chaos", 0))
    return rate if rate >= 30 else None


def _english_candidates(item: ParsedItem, trade_name: str | None, trade_base_type: str | None) -> tuple[str, ...]:
    values = (trade_name, trade_base_type, item.name, item.base_type)
    return tuple(dict.fromkeys(str(value).strip() for value in values if value and str(value).strip()))


def _gem_variant(item: ParsedItem) -> str:
    level_text = item.properties.get("ジェムレベル") or item.properties.get("Gem Level") \
        or item.properties.get("レベル") or item.properties.get("Level") or "1"
    level_match = re.search(r"\d+", level_text)
    level = int(level_match.group()) if level_match else 1
    quality_text = item.properties.get("品質") or item.properties.get("Quality") or ""
    quality_match = re.search(r"\d+", quality_text)
    quality = int(quality_match.group()) if quality_match else 0
    variant = str(level if level >= 20 else 1)
    if quality:
        variant += f"/{20 if 16 <= quality <= 20 else quality}"
    if "corrupted" in item.flags:
        variant += "c"
    return variant


def _map_tier(item: ParsedItem) -> int | None:
    value = item.properties.get("マップティア") or item.properties.get("Map Tier")
    if not value:
        match = re.search(r"(?:Tier|ティア)\s*(\d+)", f"{item.name} {item.base_type}", re.I)
        return int(match.group(1)) if match else None
    match = re.search(r"\d+", value)
    return int(match.group()) if match else None


def _best_unique_line(lines: list[dict], name: str, item: ParsedItem, base_type: str | None) -> dict | None:
    matches = [line for line in lines if str(line.get("name", "")).casefold() == name.casefold()]
    if len(matches) == 1:
        return matches[0]
    if not matches:
        return None
    variant_hint = _unique_variant_hint(name, item)
    if variant_hint:
        variant_matches = [
            line for line in matches
            if variant_hint.casefold() in str(line.get("variant", "")).casefold()
        ]
        if len(variant_matches) == 1:
            return variant_matches[0]
    base = (base_type or item.base_type or "").casefold()
    links = "6L" if re.search(r"(?:^|\s)(?:[RGBWAB]-){5}[RGBWAB](?:\s|$)", item.properties.get("ソケット", "") or item.properties.get("Sockets", "")) else ""
    scored = []
    for line in matches:
        variant = str(line.get("variant", ""))
        score = int(bool(base and base in variant.casefold())) + int(bool(links and links in variant))
        scored.append((score, line))
    best_score = max(score for score, _line in scored)
    best = [line for score, line in scored if score == best_score]
    return best[0] if best_score > 0 and len(best) == 1 else None


def _unique_variant_hint(name: str, item: ParsedItem) -> str | None:
    """詳細コピーからpoe.ninja固有のUnique variant識別子を返す。"""
    if name.casefold() != "mageblood":
        return None
    match = re.search(
        r"(?:Leftmost\s+(\d+)(?:\s*\(\s*\d+\s*-\s*\d+\s*\))?\s+Magic Utility Flasks?"
        r"|左から\s*(\d+)(?:\s*\(\s*\d+\s*-\s*\d+\s*\))?"
        r"\s*個のマジックユーティリティフラスコ)",
        item.raw_text,
        re.IGNORECASE,
    )
    if match is None:
        return None
    flask_count = next((value for value in match.groups() if value is not None), None)
    return f"{flask_count} Flasks" if flask_count else None


def _current_map_generation(overviews: dict[str, list[dict]]) -> int | None:
    generations = []
    for type_name in _MAP_TYPES:
        for line in overviews.get(type_name, ()):
            match = re.search(r"\bGen-(\d+)\b", str(line.get("variant", "")))
            if match:
                generations.append(int(match.group(1)))
    return max(generations) if generations else None


def match_poe_ninja_price(
    payload: dict,
    item: ParsedItem,
    league: str,
    *,
    trade_name: str | None = None,
    trade_base_type: str | None = None,
) -> PoeNinjaPrice | None:
    overviews = _overview_lines(payload)
    candidates = _english_candidates(item, trade_name, trade_base_type)
    rarity = item.rarity.casefold()
    selected: tuple[str, dict] | None = None

    if rarity in {"unique", "ユニーク"}:
        if "unidentified" in item.flags or "foil" in item.flags or "foulborn" in item.flags:
            return None
        unique_name = trade_name or item.name
        for type_name in _UNIQUE_TYPES:
            line = _best_unique_line(overviews.get(type_name, []), unique_name, item, trade_base_type)
            if line is not None:
                selected = (type_name, line)
                break
    elif item.category == "gem":
        variant = _gem_variant(item)
        for type_name in ("SkillGem", "ImbuedGem"):
            for name in candidates:
                line = next((row for row in overviews.get(type_name, ())
                             if str(row.get("name", "")).casefold() == name.casefold()
                             and str(row.get("variant", "")) == variant), None)
                if line is not None:
                    selected = (type_name, line)
                    break
            if selected:
                break
    elif item.category == "map":
        tier = _map_tier(item)
        map_identity = f"{item.name}\n{item.base_type}\n{item.raw_text}".casefold()
        is_ravaged = "blight-ravaged" in map_identity or "ブライトに破壊" in map_identity
        is_blighted = (
            is_ravaged or "blighted map" in map_identity or "エリアは真菌に覆われている" in item.raw_text
        )
        type_names = ("BlightRavagedMap",) if is_ravaged else \
            (("BlightedMap",) if is_blighted else ("ValdoMap", "Map"))
        map_names = list(candidates)
        if tier is not None:
            if is_ravaged:
                map_names.insert(0, f"Blight-ravaged Map (Tier {tier})")
            elif is_blighted:
                map_names.insert(0, f"Blighted Map (Tier {tier})")
        for type_name in type_names:
            lines = [row for row in overviews.get(type_name, ())
                     if str(row.get("name", "")).casefold() in {name.casefold() for name in map_names}]
            current_generation = _current_map_generation(overviews)
            current_lines = [
                row for row in lines
                if current_generation is not None
                and f"Gen-{current_generation}" in str(row.get("variant", ""))
            ]
            if len(current_lines) == 1:
                selected = (type_name, current_lines[0])
                break
            if len(lines) == 1:
                selected = (type_name, lines[0])
                break
            # Atlas世代違いで複数行ある場合は誤価格防止のため表示しない。
        if selected is None:
            # Pinnacle fragments use the broad Misc Map Items class and are
            # therefore parsed as maps.  They still belong to poe.ninja's
            # Fragment overview; use it only when the map overviews had no
            # match and the exact English identity resolves to one row.
            candidate_names = {name.casefold() for name in candidates}
            fragment_lines = [
                row for row in overviews.get("Fragment", ())
                if str(row.get("name", "")).casefold() in candidate_names
            ]
            if len(fragment_lines) == 1:
                selected = ("Fragment", fragment_lines[0])
    else:
        allowed_types = _EXACT_TYPES_BY_CATEGORY.get(item.category, set())
        matches = []
        for type_name in allowed_types:
            for line in overviews.get(type_name, ()):
                if str(line.get("name", "")).casefold() in {name.casefold() for name in candidates}:
                    matches.append((type_name, line))
        if len(matches) == 1:
            selected = matches[0]

    if selected is None:
        return None
    type_name, line = selected
    chaos = float(line.get("chaos", 0))
    if chaos <= 0:
        return None
    divine_chaos = divine_chaos_rate(payload)
    return PoeNinjaPrice(
        str(line.get("name", "")), str(line["variant"]) if line.get("variant") else None,
        chaos, tuple(line.get("graph", ())),
        _line_url(league, _URL_BY_TYPE[type_name], line), divine_chaos,
        float(line["sparkLine"]["totalChange"])
        if isinstance(line.get("sparkLine"), dict) and line["sparkLine"].get("totalChange") is not None
        else None,
        type_name,
    )


def match_poe_ninja_identity(
    payload: dict, namespace: str, name: str, variant: str | None, league: str,
) -> PoeNinjaPrice | None:
    """関連品定義のnamespace/name/variantをdense overviewへ直接照合する。"""
    return _match_poe_ninja_identity_overviews(
        _overview_lines(payload), divine_chaos_rate(payload),
        namespace, name, variant, league,
    )


def _match_poe_ninja_identity_overviews(
    overviews: dict[str, list[dict]], divine_rate: float | None,
    namespace: str, name: str, variant: str | None, league: str,
) -> PoeNinjaPrice | None:
    namespace = namespace.upper()
    allowed = {
        "DIVINATION_CARD": {"DivinationCard"},
        "GEM": {"SkillGem", "ImbuedGem"},
        "CAPTURED_BEAST": {"Beast"},
    }.get(namespace)
    if namespace == "UNIQUE":
        allowed = _UNIQUE_TYPES
    elif namespace == "ITEM":
        allowed = set(_URL_BY_TYPE) - _UNIQUE_TYPES - {"DivinationCard", "SkillGem", "ImbuedGem"}
    if not allowed:
        return None

    matches = []
    for type_name in allowed:
        for line in overviews.get(type_name, ()):
            if str(line.get("name", "")).casefold() != name.casefold():
                continue
            line_variant = str(line.get("variant", ""))
            if variant and variant.casefold() not in line_variant.casefold():
                continue
            matches.append((type_name, line))
    if len(matches) != 1:
        return None
    type_name, line = matches[0]
    chaos = float(line.get("chaos", 0))
    if chaos <= 0:
        return None
    return PoeNinjaPrice(
        str(line.get("name", "")),
        str(line["variant"]) if line.get("variant") else None,
        chaos,
        tuple(line.get("graph", ())),
        _line_url(league, _URL_BY_TYPE[type_name], line),
        divine_rate,
        float(line["sparkLine"]["totalChange"])
        if isinstance(line.get("sparkLine"), dict)
        and line["sparkLine"].get("totalChange") is not None else None,
        type_name,
    )


def _poe2_unique_overview_type(category: str) -> str | None:
    if category in {"ring", "amulet", "belt"}:
        return "UniqueAccessories"
    if category in {
        "bow", "crossbow", "spear", "flail", "staff", "quarterstaff", "wand",
        "sceptre", "one_mace", "two_mace", "one_sword", "two_sword", "one_axe",
        "two_axe", "dagger", "trap",
    }:
        return "UniqueWeapons"
    if category in {
        "focus", "buckler", "shield", "body_armour", "helmet", "gloves", "boots",
        "quiver",
    }:
        return "UniqueArmours"
    return None


def _poe2_exchange_overview_types(item: ParsedItem) -> tuple[str, ...]:
    if item.category == "uncut_gem":
        return ("UncutGems",)
    if item.category == "soul_core":
        return ("SoulCores", "Runes", "Idols", "Abyss")
    if item.category == "rune":
        return ("Runes", "Idols", "Abyss", "SoulCores")
    identity = str(item.base_type or item.name or "").strip()
    if identity in POE2_EXPEDITION_SAGA_NAMES:
        return ("Expedition",)
    if identity in POE2_RITUAL_EXCHANGE_NAMES:
        return ("Ritual",)
    if identity in POE2_BREACH_EXCHANGE_NAMES or item.category == "breachstone":
        return ("Breach",)
    if item.item_class in POE2_OMEN_ITEM_CLASSES:
        return ("Ritual",)
    if item.category == "currency":
        # PoE2のコピー文では専用交換品もCurrencyクラスになる。価格一覧側の
        # 分類は名前から安定して復元できないため、一覧をキャッシュし完全一致
        # したカテゴリを採用する。
        return (
            "Currency", "Essences", "Delirium", "Breach", "Verisium",
            "Expedition", "Ritual",
        )
    if item.category == "expedition_logbook":
        return ("Expedition",)
    if identity in POE2_FRAGMENT_EXCHANGE_NAMES:
        return ("Fragments",)
    return ()


def _poe2_exchange_overview_type(item: ParsedItem) -> str | None:
    """Return the first candidate for compatibility with category-only callers."""
    types = _poe2_exchange_overview_types(item)
    return types[0] if types else None


def is_poe2_exchange_price_item(item: ParsedItem) -> bool:
    return bool(_poe2_exchange_overview_types(item))


def is_poe1_exchange_price_item(item: ParsedItem) -> bool:
    """Return whether the parsed item belongs to a Currency Exchange category."""
    return (
        item.rarity.casefold() not in {"unique", "ユニーク"}
        and item.category in _EXACT_TYPES_BY_CATEGORY
    )


def match_poe2_exchange_price(
    payload: dict,
    item: ParsedItem,
    league: str,
    *,
    trade_name: str | None = None,
    trade_base_type: str | None = None,
    source_type: str = "Currency",
) -> PoeNinjaPrice | None:
    candidates = {
        str(value).strip().casefold()
        for value in (trade_name, trade_base_type, item.name, item.base_type)
        if value and str(value).strip()
    }
    items_by_id = {
        str(row.get("id", "")): row for row in payload.get("items", ())
        if str(row.get("id", ""))
    }
    matches = [
        row for row in items_by_id.values()
        if str(row.get("name", "")).casefold() in candidates
    ]
    if len(matches) != 1:
        return None
    identity = matches[0]
    item_id = str(identity.get("id", ""))
    line = next(
        (row for row in payload.get("lines", ()) if str(row.get("id", "")) == item_id),
        None,
    )
    if line is None:
        return None

    primary = float(line.get("primaryValue", 0))
    max_volume_rate = float(line.get("maxVolumeRate", 0))
    quote_currency = str(line.get("maxVolumeCurrency", "")).casefold()
    core = payload.get("core") or {}
    primary_currency = str(core.get("primary", "")).casefold()
    if primary <= 0 or not primary_currency:
        return None
    primary_chaos_rate = _poe2_core_rate(core, primary_currency, "chaos")
    if primary_chaos_rate is None:
        return None
    divine_in_chaos = _poe2_core_rate(core, "divine", "chaos")
    supported_quotes = {"divine", "exalted", "chaos"}
    if max_volume_rate > 0 and quote_currency in supported_quotes:
        quote_amount = 1 / max_volume_rate
    else:
        quote_amount = primary
        quote_currency = primary_currency

    sparkline = line.get("sparkline") or {}
    details_id = str(identity.get("detailsId", ""))
    return PoeNinjaPrice(
        str(identity.get("name", "")),
        None,
        primary * primary_chaos_rate,
        tuple(sparkline.get("data", ())),
        f"https://poe.ninja/poe2/economy/{_league_slug(league)}/"
        f"{_poe2_overview_slug(source_type)}/{details_id}",
        divine_in_chaos,
        float(sparkline["totalChange"])
        if sparkline.get("totalChange") is not None else None,
        source_type,
        quote_amount,
        quote_currency,
    )


def match_poe2_unique_price(
    payload: dict,
    item: ParsedItem,
    league: str,
    *,
    trade_name: str | None = None,
    trade_base_type: str | None = None,
    source_type: str = "UniqueAccessories",
    include_corrupted: bool = False,
    conversion_core: dict | None = None,
) -> PoeNinjaPrice | None:
    name = str(trade_name or item.name or "").strip()
    base_type = str(trade_base_type or item.base_type or "").strip()
    matches = [
        row for row in payload.get("lines", ())
        if str(row.get("name", "")).casefold() == name.casefold()
        and (not base_type or str(row.get("baseType", "")).casefold() == base_type.casefold())
        and (include_corrupted or not bool(row.get("corrupted")))
    ]
    if len(matches) != 1:
        return None
    line = matches[0]
    primary = float(line.get("primaryValue", 0))
    core = payload.get("core") or {}
    primary_currency = str(core.get("primary", "")).casefold()
    if primary <= 0 or not primary_currency:
        return None
    primary_chaos_rate = _poe2_core_rate(core, primary_currency, "chaos")
    divine_in_chaos = _poe2_core_rate(core, "divine", "chaos")
    rates = conversion_core or core
    primary_exalted_rate = _poe2_core_rate(
        rates, primary_currency, "exalted"
    )
    divine_exalted_rate = _poe2_core_rate(rates, "divine", "exalted")
    quote_amount = primary
    quote_currency = primary_currency
    if primary_exalted_rate is not None and divine_exalted_rate is not None:
        exalted_amount = primary * primary_exalted_rate
        if exalted_amount >= divine_exalted_rate * 0.94:
            quote_amount = exalted_amount / divine_exalted_rate
            quote_currency = "divine"
        else:
            quote_amount = exalted_amount
            quote_currency = "exalted"
    sparkline = line.get("sparkLine") or {}
    details_id = str(line.get("detailsId", ""))
    return PoeNinjaPrice(
        str(line.get("name", "")),
        str(line["variant"]) if line.get("variant") else None,
        primary * primary_chaos_rate if primary_chaos_rate is not None else 0.0,
        tuple(sparkline.get("data", ())),
        f"https://poe.ninja/poe2/economy/{_league_slug(league)}/"
        f"{_poe2_overview_slug(source_type)}/{details_id}",
        divine_in_chaos,
        float(sparkline["totalChange"])
        if sparkline.get("totalChange") is not None else None,
        source_type,
        quote_amount,
        quote_currency,
    )


def match_poe2_exchange_identity(
    payload: dict, name: str, league: str, source_type: str,
) -> PoeNinjaPrice | None:
    item = ParsedItem("", "normal", name, name, "currency")
    return match_poe2_exchange_price(
        payload, item, league, trade_name=name, source_type=source_type,
    )


def match_poe2_unique_identity(
    payload: dict,
    name: str,
    base_type: str | None,
    league: str,
    source_type: str,
    *,
    conversion_core: dict | None = None,
) -> PoeNinjaPrice | None:
    item = ParsedItem("", "Unique", name, str(base_type or ""), "")
    return match_poe2_unique_price(
        payload, item, league, trade_name=name, trade_base_type=base_type,
        source_type=source_type, include_corrupted=True,
        conversion_core=conversion_core,
    )


def _poe2_overview_slug(type_name: str) -> str:
    return {
        "UniqueAccessories": "unique-accessories",
        "UniqueWeapons": "unique-weapons",
        "UniqueArmours": "unique-armours",
        "UniqueFlasks": "unique-flasks",
        "UniqueCharms": "unique-charms",
        "UniqueJewels": "unique-jewels",
        "UniqueTablets": "unique-tablets",
        "UniqueSanctumRelics": "unique-relics",
        "Currency": "currency",
        "UncutGems": "uncut-gems",
        "Fragments": "fragments",
        "Abyss": "abyssal-bones",
        "LineageSupportGems": "lineage-support-gems",
        "Essences": "essences",
        "Ultimatum": "soul-cores",
        "SoulCores": "soul-cores",
        "Idols": "idols",
        "Runes": "runes",
        "Ritual": "omens",
        "Expedition": "expedition",
        "Delirium": "distilled-emotions",
        "Breach": "breach-catalyst",
        "Verisium": "verisium",
        "PrecursorTablets": "precursor-tablets",
    }[type_name]


default_poe_ninja_service = PoeNinjaPriceService()
