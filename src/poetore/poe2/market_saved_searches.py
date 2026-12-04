"""PoE2条件指定検索のフォルダ・保存検索を永続化する。"""

from __future__ import annotations

import json
import os
import shutil
import tempfile
from dataclasses import asdict, dataclass, fields
from datetime import datetime
from pathlib import Path
from uuid import uuid4

from src.poetore.poe2.market import (
    MarketOptionFilter,
    MarketRangeFilter,
    MarketSearchCriteria,
    MarketStatFilter,
)
from src.utils.config_manager import ConfigManager

SCHEMA_VERSION = 1
SAVED_SEARCHES_FILE = "poetore_market_searches_poe2.json"


@dataclass
class SavedSearchFolder:
    id: str
    name: str


@dataclass
class SavedMarketSearch:
    id: str
    name: str
    criteria: MarketSearchCriteria
    folder_id: str | None = None
    favorite: bool = False
    favorite_order: int | None = None


def criteria_to_dict(criteria: MarketSearchCriteria) -> dict:
    """Convert every stable search condition to JSON-safe values.

    League is intentionally absent: saved searches always use the current league.
    """
    return asdict(criteria)


def _mapping_rows(payload, key, row_type):
    rows = payload.get(key, ())
    if not isinstance(rows, (list, tuple)):
        return ()
    allowed = {field.name for field in fields(row_type)}
    result = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        values = {name: row[name] for name in allowed if name in row}
        try:
            result.append(row_type(**values))
        except (TypeError, ValueError):
            continue
    return tuple(result)


def criteria_from_dict(payload: dict) -> MarketSearchCriteria:
    """Restore known conditions while tolerating fields from future versions."""
    if not isinstance(payload, dict):
        return MarketSearchCriteria()
    nested = {
        "equipment_filters": MarketRangeFilter,
        "requirement_filters": MarketRangeFilter,
        "endgame_range_filters": MarketRangeFilter,
        "misc_range_filters": MarketRangeFilter,
        "misc_option_filters": MarketOptionFilter,
        "stat_filters": MarketStatFilter,
    }
    values = {}
    for field in fields(MarketSearchCriteria):
        if field.name in nested:
            values[field.name] = _mapping_rows(payload, field.name, nested[field.name])
        elif field.name in payload:
            values[field.name] = payload[field.name]
    try:
        return MarketSearchCriteria(**values)
    except (TypeError, ValueError):
        return MarketSearchCriteria()


class MarketSavedSearchRepository:
    """Mutable saved-search collection whose every change is atomically persisted."""

    def __init__(self, path: str | Path | None = None):
        self.path = (
            Path(path) if path is not None
            else ConfigManager.get_user_data_path(SAVED_SEARCHES_FILE)
        )
        self._folders: list[SavedSearchFolder] = []
        self._searches: list[SavedMarketSearch] = []
        self._load()

    @property
    def folders(self) -> tuple[SavedSearchFolder, ...]:
        return tuple(self._folders)

    @property
    def searches(self) -> tuple[SavedMarketSearch, ...]:
        return tuple(self._searches)

    @property
    def favorite_searches(self) -> tuple[SavedMarketSearch, ...]:
        rows = [row for row in self._searches if row.favorite]
        rows.sort(key=lambda row: (
            row.favorite_order is None,
            row.favorite_order if row.favorite_order is not None else 0,
        ))
        return tuple(rows)

    def searches_in_folder(
        self, folder_id: str | None,
    ) -> tuple[SavedMarketSearch, ...]:
        return tuple(row for row in self._searches if row.folder_id == folder_id)

    def get_folder(self, folder_id: str) -> SavedSearchFolder | None:
        return next((row for row in self._folders if row.id == folder_id), None)

    def get_search(self, search_id: str) -> SavedMarketSearch | None:
        return next((row for row in self._searches if row.id == search_id), None)

    def create_folder(self, name: str) -> SavedSearchFolder:
        folder = SavedSearchFolder(uuid4().hex, self._valid_name(name))
        self._folders.append(folder)
        self._persist()
        return folder

    def rename_folder(self, folder_id: str, name: str) -> None:
        folder = self._require_folder(folder_id)
        folder.name = self._valid_name(name)
        self._persist()

    def move_folder(self, folder_id: str, delta: int) -> None:
        folder = self._require_folder(folder_id)
        index = self._folders.index(folder)
        target = max(0, min(len(self._folders) - 1, index + int(delta)))
        if target == index:
            return
        self._folders[index], self._folders[target] = (
            self._folders[target], self._folders[index],
        )
        self._persist()

    def place_folder(self, folder_id: str, index: int) -> None:
        folder = self._require_folder(folder_id)
        self._folders.remove(folder)
        target = max(0, min(len(self._folders), int(index)))
        self._folders.insert(target, folder)
        self._persist()

    def delete_folder(self, folder_id: str) -> None:
        folder = self._require_folder(folder_id)
        self._folders.remove(folder)
        for saved in self._searches:
            if saved.folder_id == folder_id:
                saved.folder_id = None
        self._persist()

    def add_search(
        self, name: str, criteria: MarketSearchCriteria, *,
        folder_id: str | None = None, favorite: bool = False,
    ) -> SavedMarketSearch:
        self._validate_folder_id(folder_id)
        saved = SavedMarketSearch(
            id=uuid4().hex,
            name=self._valid_name(name),
            criteria=criteria,
            folder_id=folder_id,
            favorite=bool(favorite),
            favorite_order=(
                len(self.favorite_searches) if favorite else None
            ),
        )
        self._searches.append(saved)
        self._persist()
        return saved

    def update_search(self, search_id: str, criteria: MarketSearchCriteria) -> None:
        self._require_search(search_id).criteria = criteria
        self._persist()

    def rename_search(self, search_id: str, name: str) -> None:
        self._require_search(search_id).name = self._valid_name(name)
        self._persist()

    def toggle_favorite(self, search_id: str) -> bool:
        saved = self._require_search(search_id)
        saved.favorite = not saved.favorite
        saved.favorite_order = None
        self._normalize_favorite_order()
        self._persist()
        return saved.favorite

    def set_search_folder(self, search_id: str, folder_id: str | None) -> None:
        self._validate_folder_id(folder_id)
        saved = self._require_search(search_id)
        if saved.folder_id == folder_id:
            return
        self._searches.remove(saved)
        saved.folder_id = folder_id
        self._searches.append(saved)
        self._persist()

    def move_search(self, search_id: str, folder_id: str | None, delta: int) -> None:
        self._validate_folder_id(folder_id)
        saved = self._require_search(search_id)
        if saved.folder_id != folder_id:
            self.set_search_folder(search_id, folder_id)
            saved = self._require_search(search_id)
        sibling_indexes = [
            index for index, row in enumerate(self._searches)
            if row.folder_id == folder_id
        ]
        position = sibling_indexes.index(self._searches.index(saved))
        target_position = max(0, min(len(sibling_indexes) - 1, position + int(delta)))
        if target_position == position:
            return
        source_index = sibling_indexes[position]
        target_index = sibling_indexes[target_position]
        self._searches[source_index], self._searches[target_index] = (
            self._searches[target_index], self._searches[source_index],
        )
        self._persist()

    def place_search(
        self, search_id: str, folder_id: str | None, index: int,
    ) -> None:
        self._validate_folder_id(folder_id)
        saved = self._require_search(search_id)
        self._searches.remove(saved)
        saved.folder_id = folder_id
        siblings = [
            row for row in self._searches if row.folder_id == folder_id
        ]
        target = max(0, min(len(siblings), int(index)))
        if target < len(siblings):
            insert_at = self._searches.index(siblings[target])
        elif siblings:
            insert_at = self._searches.index(siblings[-1]) + 1
        else:
            insert_at = len(self._searches)
        self._searches.insert(insert_at, saved)
        self._persist()

    def place_favorite(self, search_id: str, index: int) -> None:
        saved = self._require_search(search_id)
        if not saved.favorite:
            raise ValueError("search is not a favorite")
        rows = list(self.favorite_searches)
        rows.remove(saved)
        target = max(0, min(len(rows), int(index)))
        rows.insert(target, saved)
        for order, row in enumerate(rows):
            row.favorite_order = order
        self._persist()

    def delete_search(self, search_id: str) -> None:
        self._searches.remove(self._require_search(search_id))
        self._normalize_favorite_order()
        self._persist()

    def _load(self) -> None:
        if not self.path.exists():
            return
        try:
            payload = json.loads(self.path.read_text(encoding="utf-8"))
            if (
                not isinstance(payload, dict)
                or payload.get("schema_version") != SCHEMA_VERSION
            ):
                message = "unsupported saved-search schema"
                raise ValueError(message)
            self._load_payload(payload)
        except Exception as exc:  # noqa: BLE001 - preserve broken user data.
            self._backup_broken_file()
            self.path.unlink(missing_ok=True)
            self._folders = []
            self._searches = []
            print(f"[MarketSavedSearchRepository] Recovered invalid data: {exc}")

    def _load_payload(self, payload: dict) -> None:
        folders = []
        folder_ids = set()
        for row in payload.get("folders", ()):
            if not isinstance(row, dict):
                continue
            folder_id = str(row.get("id", "")).strip()
            name = str(row.get("name", "")).strip()
            if not folder_id or not name or folder_id in folder_ids:
                continue
            folder_ids.add(folder_id)
            folders.append(SavedSearchFolder(folder_id, name))

        searches = []
        search_ids = set()
        for row in payload.get("searches", ()):
            if not isinstance(row, dict):
                continue
            search_id = str(row.get("id", "")).strip()
            name = str(row.get("name", "")).strip()
            if not search_id or not name or search_id in search_ids:
                continue
            folder_id = row.get("folder_id")
            folder_id = str(folder_id) if folder_id in folder_ids else None
            search_ids.add(search_id)
            searches.append(SavedMarketSearch(
                id=search_id,
                name=name,
                criteria=criteria_from_dict(row.get("criteria") or {}),
                folder_id=folder_id,
                favorite=bool(row.get("favorite", False)),
                favorite_order=self._favorite_order(row.get("favorite_order")),
            ))
        self._folders = folders
        self._searches = searches
        self._normalize_favorite_order()

    def _payload(self) -> dict:
        return {
            "schema_version": SCHEMA_VERSION,
            "folders": [asdict(folder) for folder in self._folders],
            "searches": [{
                "id": saved.id,
                "name": saved.name,
                "folder_id": saved.folder_id,
                "favorite": saved.favorite,
                "favorite_order": saved.favorite_order,
                "criteria": criteria_to_dict(saved.criteria),
            } for saved in self._searches],
        }

    def _persist(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        descriptor, temp_name = tempfile.mkstemp(
            prefix=f".{self.path.name}.", suffix=".tmp", dir=self.path.parent,
        )
        temp_path = Path(temp_name)
        try:
            with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
                json.dump(self._payload(), stream, ensure_ascii=False, indent=2)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temp_path, self.path)
        except Exception:
            temp_path.unlink(missing_ok=True)
            raise

    def _backup_broken_file(self) -> Path:
        timestamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        backup = self.path.with_name(
            f"{self.path.stem}.backup-broken-{timestamp}{self.path.suffix}",
        )
        suffix = 2
        while backup.exists():
            backup = self.path.with_name(
                f"{self.path.stem}.backup-broken-{timestamp}-{suffix}{self.path.suffix}",
            )
            suffix += 1
        shutil.copy2(self.path, backup)
        return backup

    @staticmethod
    def _valid_name(name: str) -> str:
        normalized = str(name).strip()
        if not normalized:
            message = "name must not be blank"
            raise ValueError(message)
        return normalized[:100]

    def _validate_folder_id(self, folder_id: str | None) -> None:
        if folder_id is not None and self.get_folder(folder_id) is None:
            raise KeyError(folder_id)

    def _require_folder(self, folder_id: str) -> SavedSearchFolder:
        folder = self.get_folder(folder_id)
        if folder is None:
            raise KeyError(folder_id)
        return folder

    def _require_search(self, search_id: str) -> SavedMarketSearch:
        saved = self.get_search(search_id)
        if saved is None:
            raise KeyError(search_id)
        return saved

    @staticmethod
    def _favorite_order(value) -> int | None:
        try:
            parsed = int(value)
        except (TypeError, ValueError):
            return None
        return parsed if parsed >= 0 else None

    def _normalize_favorite_order(self) -> None:
        indexed = list(enumerate(self._searches))
        favorites = [(index, row) for index, row in indexed if row.favorite]
        favorites.sort(key=lambda pair: (
            pair[1].favorite_order is None,
            pair[1].favorite_order if pair[1].favorite_order is not None else 0,
            pair[0],
        ))
        for order, (_index, row) in enumerate(favorites):
            row.favorite_order = order
        for _index, row in indexed:
            if not row.favorite:
                row.favorite_order = None
