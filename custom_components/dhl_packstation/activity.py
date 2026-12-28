"""Persist one package request and compact station history."""

import asyncio
import logging
import re
import secrets
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from urllib.parse import quote

import probatio
from homeassistant.components import websocket_api
from homeassistant.const import EVENT_HOMEASSISTANT_STOP
from homeassistant.core import Event, HomeAssistant, ServiceCall, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.dispatcher import (
    async_dispatcher_connect,
    async_dispatcher_send,
)
from homeassistant.helpers.event import async_track_point_in_utc_time
from homeassistant.helpers.service import async_register_admin_service
from homeassistant.helpers.start import async_at_started
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

from .api import TIME_OF_DAY, PackstationData, valid_primary_key
from .const import COMPARTMENTS, CONF_PRIMARY_KEY, DOMAIN
from .departure import DepartureListener, departure_deadline
from .history import (
    CountHistory,
    SizeHistory,
    package_history_summary,
    record_count_sample,
    record_sample,
    record_size_sample,
    size_windows,
    weekday_totals,
)
from .trip import STATION_TIMEZONE, allocate, compartment_summary, scheduled_access

SIGNAL_ALARM_UPDATED = f"{DOMAIN}_alarm_updated"
DEFAULT_ALARM = "default"
DEVICE_ID = re.compile(r"[0-9A-Za-z]{26,36}")
RETRY_ACTION = "DHL_PACKSTATION_RETRY_"
ALARM_EVENT = f"{DOMAIN}_alarm"
MOBILE_ACTION_EVENT = "mobile_app_notification_action"
# Older searches end quietly, for example after a long Home Assistant outage.
ENDED_NOTICE_LIMIT = timedelta(hours=12)
RETRY_LIMIT = timedelta(hours=24)
_LOGGER = logging.getLogger(__name__)


def _count(value: int) -> int:
    if type(value) is not int or not 0 <= value <= 99:
        raise probatio.Invalid("Enter a whole number from 0 to 99")
    return value


def _station_id(value: str) -> str:
    """Accept a DHL identifier or a Home Assistant device ID."""
    if not valid_primary_key(value) and not (
        isinstance(value, str) and DEVICE_ID.fullmatch(value)
    ):
        raise probatio.Invalid("Invalid station identifier")
    return value


def _expiry_choice(value: str) -> str:
    """Validate a relative duration, end of day, or German local time."""
    if not isinstance(value, str) or (
        value not in ("", "1h", "4h", "today") and not TIME_OF_DAY.fullmatch(value)
    ):
        raise probatio.Invalid("Use 1h, 4h, today, or HH:MM")
    return value


def _deadline(choice: str, now: datetime) -> datetime | None:
    if not choice:
        return None
    if choice in ("1h", "4h"):
        return now + timedelta(hours=int(choice[0]))
    local_day = now.astimezone(STATION_TIMEZONE).date()
    if choice == "today":
        return dt_util.as_utc(
            datetime.combine(local_day + timedelta(days=1), time(), STATION_TIMEZONE)
        )
    local_end = datetime.combine(
        local_day, time.fromisoformat(choice), STATION_TIMEZONE
    )
    for fold in (0, 1):
        end = dt_util.as_utc(local_end.replace(fold=fold))
        if end > now and end.astimezone(STATION_TIMEZONE) == local_end:
            return end
    raise HomeAssistantError("Choose a remaining time today in Germany")


ALARM_FIELDS = {
    probatio.Required("stations"): [_station_id],
    probatio.Optional("notifier", default="none"): str,
    probatio.Optional("allow_larger", default=False): bool,
    probatio.Optional("require_access", default=False): bool,
    probatio.Optional("expires", default=""): _expiry_choice,
    probatio.Optional("departure_person", default=""): str,
    probatio.Optional("continue_after_departure", default=False): bool,
    **{probatio.Optional(size, default=0): _count for size in COMPARTMENTS},
}
DEFAULT_NAVIGATION = ("apple", "google")
NAVIGATION_APPS = (*DEFAULT_NAVIGATION, "osm")


def _template_name(value: str) -> str:
    if not isinstance(value, str):
        raise probatio.Invalid("Enter a template name")
    name = value.strip()
    if not name or len(name) > 48 or not name.isprintable():
        raise probatio.Invalid("Enter a template name with 1 to 48 characters")
    return name


@websocket_api.websocket_command(
    {
        probatio.Required("type"): f"{DOMAIN}/alarm_templates",
        probatio.Optional("save"): probatio.Schema(
            {probatio.Required("name"): _template_name, **ALARM_FIELDS}
        ),
        probatio.Optional("delete"): _template_name,
    }
)
@websocket_api.require_admin
@websocket_api.async_response
async def async_alarm_templates(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict
) -> None:
    """Read or edit the authenticated administrator's alarm templates."""
    activity: PackstationActivity = hass.data[DOMAIN]
    templates = await activity.async_edit_templates(
        connection.user.id, msg.get("save"), msg.get("delete")
    )
    connection.send_result(msg["id"], templates)


@dataclass(frozen=True)
class AlarmMatch:
    """A claim saved before sending its notification."""

    id: str
    waiting: dict
    matched: dict
    data: PackstationData
    observed: datetime
    access: str
    offset: int | None
    time: str | None


def _alarm_id(value: str) -> str:
    if not isinstance(value, str) or not re.fullmatch(r"[a-zA-Z0-9_-]{1,48}", value):
        raise probatio.Invalid("Use 1 to 48 letters, digits, underscores or hyphens")
    return value


def _alarm_title(value: str) -> str:
    if value == "":
        return ""
    return _template_name(value)


@websocket_api.websocket_command(
    {probatio.Required("type"): f"{DOMAIN}/subscribe_alarms"}
)
@websocket_api.require_admin
@callback
def async_subscribe_alarms(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict
) -> None:
    """Send all searches to an authenticated Home Assistant administrator."""
    activity: PackstationActivity = hass.data[DOMAIN]
    identifier = msg["id"]

    @callback
    def send_alarms() -> None:
        connection.send_event(identifier, activity.admin_alarm_states)

    connection.subscriptions[identifier] = async_dispatcher_connect(
        hass, SIGNAL_ALARM_UPDATED, send_alarms
    )
    connection.send_result(identifier)
    send_alarms()


class PackstationActivity:
    """Track observations and notify when all requested sizes fit one station."""

    def __init__(self, hass: HomeAssistant) -> None:
        self.hass = hass
        self.store = Store(hass, 1, f"{DOMAIN}.activity", private=True)
        self.history: dict[str, dict[str, dict[str, int]]] = {}
        self.size_history: dict[str, SizeHistory] = {}
        self.count_history: dict[str, CountHistory] = {}
        self._windows: dict[str, tuple[date, dict]] = {}
        self._package_windows: dict[str, tuple[date, list[dict]]] = {}
        self.alarms: dict[str, dict] = {}
        self.templates: dict[str, dict[str, dict]] = {}
        self.retries: dict[str, dict] = {}
        self._lock = asyncio.Lock()
        self._departure = DepartureListener(hass, self._queue_departure)
        self._cancel_deadline: Callable[[], None] | None = None

    async def async_setup(self) -> None:
        """Restore state and expose card and automation actions."""
        data = await self.store.async_load() or {}
        self.history = data.get("history", {})
        self.size_history = data.get("size_history", {})
        self.count_history = data.get("count_history", {})
        self.alarms = data.get("alarms", {})
        if alarm := data.get("alarm"):
            self.alarms[DEFAULT_ALARM] = alarm
        self.templates = data.get("templates", {})
        self.retries = data.get("retries", {})
        self.hass.bus.async_listen(MOBILE_ACTION_EVENT, self._async_retry)
        self.hass.bus.async_listen_once(EVENT_HOMEASSISTANT_STOP, self._cancel_expiry)
        self.hass.bus.async_listen_once(EVENT_HOMEASSISTANT_STOP, self._departure.stop)
        self._sync_departure()
        if not await self._async_expire_if_due():
            self._schedule_deadline()
        async_register_admin_service(
            self.hass,
            DOMAIN,
            "start_alarm",
            self._async_start,
            schema=probatio.Schema(
                {
                    **ALARM_FIELDS,
                    probatio.Optional("alarm_id", default=DEFAULT_ALARM): _alarm_id,
                    probatio.Optional("title", default=""): _alarm_title,
                    probatio.Optional("navigation"): [probatio.In(NAVIGATION_APPS)],
                }
            ),
        )
        async_register_admin_service(
            self.hass,
            DOMAIN,
            "stop_alarm",
            self._async_stop,
            schema=probatio.Schema(
                {probatio.Optional("alarm_id", default=DEFAULT_ALARM): _alarm_id}
            ),
        )
        if websocket_api.DOMAIN in self.hass.config.components:
            websocket_api.async_register_command(self.hass, async_alarm_templates)
            websocket_api.async_register_command(self.hass, async_subscribe_alarms)

    @callback
    def _snapshot(self) -> dict:
        return {
            "history": self.history,
            "size_history": self.size_history,
            "count_history": self.count_history,
            "alarm": self.alarm,
            "alarms": {
                identifier: alarm
                for identifier, alarm in self.alarms.items()
                if identifier != DEFAULT_ALARM
            },
            "templates": self.templates,
            "retries": self.retries,
        }

    @property
    def alarm(self) -> dict:
        """Return the single search used by existing actions and cards."""
        return self.alarms.get(DEFAULT_ALARM, {})

    @property
    def admin_alarm_states(self) -> list[dict]:
        """Include recipients only in the administrator subscription."""
        return [
            {"id": identifier, **alarm} for identifier, alarm in self.alarms.items()
        ]

    @property
    def alarm_state(self) -> dict:
        """Expose the current search to dashboard cards."""
        return {
            key: value
            for key, value in self.alarm.items()
            if key not in ("notifier", "departure_person")
        }

    def week(self, station: str) -> list[dict]:
        """Return the seven typical totals for one station."""
        today = dt_util.utcnow().astimezone(STATION_TIMEZONE).date()
        return weekday_totals(self.history.get(station, {}), today)

    def availability_windows(self, station: str) -> dict:
        """Return the compact local projection, refreshed at a new sample or day."""
        today = dt_util.utcnow().astimezone(STATION_TIMEZONE).date()
        cached = self._windows.get(station)
        if cached is None or cached[0] != today:
            cached = today, size_windows(self.size_history.get(station, {}), today)
            self._windows[station] = cached
        return cached[1]

    def package_availability_history(self, station: str) -> list[dict]:
        """Return historical simultaneous counts for package planning."""
        today = dt_util.utcnow().astimezone(STATION_TIMEZONE).date()
        cached = self._package_windows.get(station)
        if cached is None or cached[0] != today:
            cached = (
                today,
                package_history_summary(self.count_history.get(station, {}), today),
            )
            self._package_windows[station] = cached
        return cached[1]

    async def async_remove_station(self, station: str) -> None:
        """Drop history when the integration entry is removed."""
        async with self._lock:
            self.history.pop(station, None)
            self.size_history.pop(station, None)
            self.count_history.pop(station, None)
            self._windows.pop(station, None)
            self._package_windows.pop(station, None)
            for identifier, alarm in list(self.alarms.items()):
                if alarm["status"] != "waiting" or station not in alarm["stations"]:
                    continue
                stations = [item for item in alarm["stations"] if item != station]
                if stations:
                    alarm["stations"] = stations
                else:
                    del self.alarms[identifier]
            await self._async_save_alarm()

    def _station_key(self, value: str) -> str:
        """Translate the device picked in the action editor."""
        if valid_primary_key(value):
            return value
        if device := dr.async_get(self.hass).async_get(value):
            for domain, key in device.identifiers:
                if domain == DOMAIN:
                    return key
        raise HomeAssistantError("Select configured stations")

    def _request_data(self, data: dict) -> tuple[dict, list]:
        sizes = {size: data[size] for size in COMPARTMENTS}
        stations = list(dict.fromkeys(map(self._station_key, data["stations"])))
        configured = self.hass.config_entries.async_entries(DOMAIN)
        if not any(sizes.values()) or not stations:
            raise HomeAssistantError("Select at least one station and one package")
        if not set(stations) <= {entry.data[CONF_PRIMARY_KEY] for entry in configured}:
            raise HomeAssistantError("Select configured stations")
        notifier = data["notifier"].strip() or "none"
        if notifier != "none" and (
            not notifier.startswith("mobile_app_")
            or not self.hass.services.has_service("notify", notifier)
        ):
            raise HomeAssistantError("Select a Home Assistant mobile app")
        person = data.get("departure_person", "")
        if person and (
            not person.startswith("person.") or self.hass.states.get(person) is None
        ):
            raise HomeAssistantError("Select an existing person")
        return {
            "sizes": sizes,
            **(
                {
                    "departure_person": person,
                    "departure_pending": True,
                    "continue_after_departure": data.get(
                        "continue_after_departure", False
                    ),
                }
                if person
                else {}
            ),
            "stations": stations,
            "notifier": notifier,
            "allow_larger": data["allow_larger"],
            "require_access": data["require_access"],
        }, configured

    async def async_edit_templates(
        self, user_id: str, save: dict | None, delete: str | None
    ) -> list[dict]:
        """Persist a single edit without overwriting concurrent edits."""
        async with self._lock:
            user = dict(self.templates.get(user_id, {}))
            if save is not None and delete is not None:
                raise HomeAssistantError("Choose one template operation")
            if save is not None:
                request, _ = self._request_data(save)
                name = save["name"]
                user[name] = {**request, "name": name, "expires": save["expires"]}
            elif delete is not None:
                user.pop(delete, None)
            else:
                return list(user.values())
            updated = {**self.templates, user_id: user}
            if not user:
                del updated[user_id]
            await self.store.async_save({**self._snapshot(), "templates": updated})
            self.templates = updated
            return list(user.values())

    async def _async_start(self, call: ServiceCall) -> None:
        await self._async_start_search(call.data)

    async def _async_start_search(self, fields: dict) -> None:
        identifier = fields["alarm_id"]
        match = None
        async with self._lock:
            request, configured = self._request_data(fields)
            await self._async_expire_if_due()
            if self.alarms.get(identifier, {}).get("status") == "waiting":
                raise HomeAssistantError("Stop the current package alarm first")
            now = dt_util.utcnow()
            deadline = _deadline(fields["expires"], now)
            alarm = {"status": "waiting", **request}
            if title := fields["title"]:
                alarm["title"] = title
            if "navigation" in fields:
                alarm["navigation"] = list(dict.fromkeys(fields["navigation"]))
            if fields["expires"] in ("1h", "4h"):
                alarm["duration"] = fields["expires"]
            if deadline:
                alarm["expires_at"] = deadline.isoformat()
            self.alarms.pop(identifier, None)
            self.alarms[identifier] = alarm
            entries = {entry.data[CONF_PRIMARY_KEY]: entry for entry in configured}
            for station_id in (
                [] if alarm.get("departure_pending") else request["stations"]
            ):
                coordinator = getattr(entries[station_id], "runtime_data", None)
                if coordinator is None or not coordinator.last_update_success:
                    continue
                data = coordinator.data
                if data is not None and data.is_fresh(now, coordinator.max_age):
                    match = self._claim(identifier, alarm, data, now)
                    if match is not None:
                        break
            await self._async_save_alarm()
        if match is not None:
            await self._async_deliver(match)

    async def _async_stop(self, call: ServiceCall) -> None:
        async with self._lock:
            self.alarms.pop(call.data["alarm_id"], None)
            await self._async_save_alarm()

    @callback
    def _sync_departure(self) -> None:
        """Watch only searches awaiting a departure."""
        self._departure.update(
            {
                alarm["departure_person"]
                for alarm in self.alarms.values()
                if alarm.get("status") == "waiting"
                and alarm.get("departure_pending")
                and alarm.get("departure_person")
            }
        )

    @callback
    def _queue_departure(self, person: str) -> None:
        self.hass.async_create_task(self._async_departure(person))

    def _awaiting_departure(self, alarm: dict, person: str) -> bool:
        return bool(
            alarm.get("status") == "waiting"
            and alarm.get("departure_pending")
            and alarm.get("departure_person") == person
        )

    async def _async_latest_data(
        self, stations: set[str]
    ) -> dict[str, tuple[PackstationData, timedelta]]:
        """Request current counts for the stations of a triggered search."""
        coordinators = {
            entry.data[CONF_PRIMARY_KEY]: entry.runtime_data
            for entry in self.hass.config_entries.async_entries(DOMAIN)
            if entry.data[CONF_PRIMARY_KEY] in stations
            and getattr(entry, "runtime_data", None) is not None
        }
        results = await asyncio.gather(
            *(item.async_refresh_for_search() for item in coordinators.values())
        )
        return {
            station: (data, coordinator.max_age)
            for (station, coordinator), data in zip(
                coordinators.items(), results, strict=True
            )
            if data is not None
        }

    async def _async_departure(self, person: str) -> None:
        """Claim each armed search once, then evaluate current data."""
        armed = {
            identifier: alarm
            for identifier, alarm in self.alarms.items()
            if self._awaiting_departure(alarm, person)
        }
        if not armed:
            return
        left = dt_util.utcnow()
        # Refreshing records observations, which needs the lock. Fetch before it.
        latest = await self._async_latest_data(
            {station for alarm in armed.values() for station in alarm["stations"]}
        )
        matches = []
        async with self._lock:
            await self._async_expire_if_due()
            now = dt_util.utcnow()
            changed = False
            for identifier, alarm in armed.items():
                # The search may have been stopped or replaced while fetching.
                if self.alarms.get(identifier) is not alarm or not (
                    self._awaiting_departure(alarm, person)
                ):
                    continue
                alarm.pop("departure_pending", None)
                changed = True
                deadline = self._alarm_deadline(alarm)
                end = (
                    departure_deadline(left)
                    if alarm.get("continue_after_departure")
                    else left
                )
                if deadline is not None:
                    end = min(end, deadline)
                candidates = []
                for index, station_id in enumerate(alarm["stations"]):
                    if station_id not in latest:
                        continue
                    data, max_age = latest[station_id]
                    if data.is_out_of_operation or not data.is_fresh(now, max_age):
                        continue
                    assignments, missing = allocate(
                        alarm["sizes"],
                        data.compartments,
                        alarm.get("allow_larger", False),
                    )
                    access, _, _ = scheduled_access(data.station_hours, now)
                    if missing or (
                        alarm.get("require_access") and access not in ("open", "always")
                    ):
                        continue
                    access_rank = (
                        0
                        if access in ("open", "always")
                        else 1
                        if access == "unknown"
                        else 2
                    )
                    substitutions = sum(
                        count
                        for (size, slot), count in assignments.items()
                        if size != slot
                    )
                    remaining = sum(
                        max(
                            0,
                            (data.compartments.get(size) or 0)
                            - sum(
                                count
                                for (_, slot), count in assignments.items()
                                if slot == size
                            ),
                        )
                        for size, requested in alarm["sizes"].items()
                        if requested
                    )
                    score = (
                        access_rank,
                        substitutions,
                        -remaining,
                        -data.source_timestamp.timestamp(),
                        index,
                    )
                    candidates.append((score, data))
                if candidates:
                    _, data = min(candidates, key=lambda candidate: candidate[0])
                    match = self._claim(identifier, alarm, data, now)
                    if match:
                        matches.append(match)
                alarm["expires_at"] = end.isoformat()
                if self.alarms.get(identifier) is alarm and end <= now:
                    alarm["status"] = "expired"
                    self._queue_ended(identifier, alarm, departed=True)
            if changed:
                await self._async_save_alarm()
        if matches:
            await asyncio.gather(*(self._async_deliver(match) for match in matches))

    @staticmethod
    def _alarm_deadline(alarm: dict) -> datetime | None:
        stamp = alarm.get("expires_at")
        if alarm.get("status") == "waiting" and isinstance(stamp, str):
            deadline = dt_util.parse_datetime(stamp)
            if deadline is not None and deadline.tzinfo is not None:
                return deadline
        return None

    @callback
    def _cancel_expiry(self, _event: Event | None = None) -> None:
        if self._cancel_deadline is not None:
            self._cancel_deadline()
            self._cancel_deadline = None

    @callback
    def _schedule_deadline(self) -> None:
        self._cancel_expiry()
        deadlines = (
            value
            for alarm in self.alarms.values()
            if (value := self._alarm_deadline(alarm)) is not None
        )
        if deadline := min(deadlines, default=None):
            self._cancel_deadline = async_track_point_in_utc_time(
                self.hass, self._async_deadline_reached, deadline
            )

    async def _async_deadline_reached(self, _now: datetime) -> None:
        async with self._lock:
            if not await self._async_expire_if_due():
                self._schedule_deadline()

    async def _async_expire_if_due(self, quiet: str | None = None) -> bool:
        now = dt_util.utcnow()
        expired = [
            identifier
            for identifier, alarm in self.alarms.items()
            if (deadline := self._alarm_deadline(alarm)) is not None and deadline <= now
        ]
        for identifier in expired:
            alarm = self.alarms.pop(identifier)
            ended = dt_util.parse_datetime(alarm["expires_at"])
            if identifier != quiet and now - ended <= ENDED_NOTICE_LIMIT:
                self._queue_ended(identifier, alarm)
            self.alarms[identifier] = (
                {"status": "expired"}
                if identifier == DEFAULT_ALARM
                else {**alarm, "status": "expired"}
            )
        if expired:
            await self._async_save_alarm()
        return bool(expired)

    async def _async_save_alarm(self) -> None:
        self._schedule_deadline()
        self._sync_departure()
        await self.store.async_save(self._snapshot())
        async_dispatcher_send(self.hass, SIGNAL_ALARM_UPDATED)

    async def async_observe(self, data: PackstationData, max_age: timedelta) -> None:
        """Record a valid complete sample, then check the pending request."""
        now = dt_util.utcnow()
        if data.is_out_of_operation or not data.is_fresh(now, max_age):
            return
        async with self._lock:
            local = data.source_timestamp.astimezone(STATION_TIMEZONE)
            today = now.astimezone(STATION_TIMEZONE).date()
            changed = record_size_sample(
                self.size_history.setdefault(data.primary_key, {}),
                local,
                data.compartments,
                today,
            )
            count_changed = record_count_sample(
                self.count_history.setdefault(data.primary_key, {}),
                local,
                data.compartments,
                today,
            )
            if count_changed:
                self._package_windows.pop(data.primary_key, None)
            changed = count_changed or changed
            if changed:
                self._windows.pop(data.primary_key, None)
            if data.total is not None:
                record_sample(
                    self.history.setdefault(data.primary_key, {}),
                    local,
                    data.total,
                    today,
                )
            if changed or data.total is not None:
                self.store.async_delay_save(self._snapshot, 30)
            await self._async_expire_if_due()
            match_time = dt_util.utcnow()
            if not data.is_fresh(match_time, max_age):
                return
            matches = [
                claim
                for identifier, alarm in list(self.alarms.items())
                if (claim := self._claim(identifier, alarm, data, match_time))
                is not None
            ]
            if matches:
                # A restart must not send an already claimed notification a second time.
                await self._async_save_alarm()
        if matches:
            await asyncio.gather(*(self._async_deliver(match) for match in matches))

    def _claim(
        self, identifier: str, request: dict, data: PackstationData, now: datetime
    ) -> AlarmMatch | None:
        if (
            request.get("status") != "waiting"
            or data.is_out_of_operation
            or request.get("departure_pending")
            or data.primary_key not in request["stations"]
        ):
            return None
        deadline = self._alarm_deadline(request)
        if deadline is not None and deadline <= now:
            return None
        assignments, missing = allocate(
            request["sizes"], data.compartments, request.get("allow_larger", False)
        )
        access, offset, time = scheduled_access(data.station_hours, now)
        if (
            missing
            or request.get("require_access", False)
            and access not in ("open", "always")
        ):
            return None
        matched = {
            **request,
            "status": "matched",
            "match": data.primary_key,
            "compartments": compartment_summary(assignments),
        }
        self.alarms.pop(identifier)
        self.alarms[identifier] = matched
        return AlarmMatch(identifier, request, matched, data, now, access, offset, time)

    async def _async_deliver(self, match: AlarmMatch) -> None:
        data, request, now = match.data, match.waiting, match.observed
        access, offset, time = match.access, match.offset, match.time
        compartments = match.matched["compartments"]
        stamp = data.source_timestamp.astimezone(STATION_TIMEZONE).strftime(
            "%d.%m. %H:%M"
        )
        station = data.title
        german = self.hass.config.language.startswith("de")
        title = "Passende Fächer frei" if german else "Matching compartments available"
        if name := request.get("title"):
            title = f"{title} · {name}"
        day = (
            now.astimezone(STATION_TIMEZONE).date() + timedelta(days=offset or 0)
        ).strftime("%d.%m.")
        if access == "always":
            access_text = (
                "Zugang laut Plan rund um die Uhr"
                if german
                else "Scheduled access 24/7"
            )
        elif access == "open":
            access_text = (
                f"Zugang laut Plan bis {day} {time}"
                if german
                else f"Scheduled access until {day} {time}"
            )
        elif access == "closed" and time:
            access_text = (
                f"Zugang laut Plan ab {day} {time}"
                if german
                else f"Scheduled access from {day} {time}"
            )
        elif access == "closed":
            access_text = (
                "Laut Wochenplan derzeit kein Zugang"
                if german
                else "Closed according to the weekly schedule"
            )
        else:
            access_text = "Zugangszeit unbekannt" if german else "Access hours unknown"
        message = (
            f"{station}\n{data.address}\n{compartments}\n{access_text}\nDHL: {stamp}"
        )
        payload: dict = {"title": title, "message": message}
        navigation = request.get("navigation", DEFAULT_NAVIGATION)
        if navigation and data.coordinates is not None:
            lat, lon = data.coordinates
            destination = quote(f"{lat},{lon}", safe="")
            providers = {
                "apple": (
                    "Apple Karten" if german else "Apple Maps",
                    f"https://maps.apple.com/directions?destination={destination}",
                ),
                "google": (
                    "Google Maps",
                    f"https://www.google.com/maps/dir/?api=1&destination={destination}",
                ),
                "osm": (
                    "OpenStreetMap",
                    f"https://www.openstreetmap.org/directions?to={destination}#map=18/{lat}/{lon}",
                ),
            }
            routes = [providers[app] for app in navigation]
            if request["notifier"] == "none":
                links = " · ".join(f"[{label}]({url})" for label, url in routes)
                payload["message"] = f"{message}\n\n{links}"
            else:
                payload["data"] = {
                    "actions": [
                        {"action": "URI", "title": label, "uri": url}
                        for label, url in routes
                    ]
                }
        try:
            await self.hass.services.async_call(
                "persistent_notification"
                if request["notifier"] == "none"
                else "notify",
                "create" if request["notifier"] == "none" else request["notifier"],
                payload,
                blocking=True,
            )
        except Exception as err:
            # Notification service failures must not mark the DHL update as failed.
            _LOGGER.warning(
                "Could not deliver package alarm for %s (%s)",
                data.primary_key,
                type(err).__name__,
            )
            async with self._lock:
                if self.alarms.get(match.id) is match.matched:
                    self.alarms[match.id] = request
                    # A match existed, so do not report an unsuccessful search.
                    if not await self._async_expire_if_due(quiet=match.id):
                        await self._async_save_alarm()
            return
        # Fired after delivery, so a retried notification cannot repeat the event.
        event = {
            "type": "match",
            "alarm_id": match.id,
            "title": request.get("title", ""),
            "station_id": data.primary_key,
            "station": station,
            "address": data.address,
            "compartments": compartments,
        }
        if data.coordinates is not None:
            event["latitude"], event["longitude"] = data.coordinates
        self.hass.bus.async_fire(ALARM_EVENT, event)

    @callback
    def _queue_ended(
        self, identifier: str, alarm: dict, *, departed: bool = False
    ) -> None:
        """Report a search that ended without a match and offer to repeat it."""
        notifier = alarm["notifier"]
        german = self.hass.config.language.startswith("de")
        title = "Paketsuche beendet" if german else "Package search ended"
        if name := alarm.get("title"):
            title = f"{title} · {name}"
        if departed:
            reason = (
                "Beim Losfahren meldete keine ausgewählte Station passende freie Fächer."
                if german
                else "No selected station reported matching compartments when you left."
            )
        elif alarm.get("departure_pending"):
            reason = (
                "Die Suche ist abgelaufen, bevor eine Abfahrt erkannt wurde."
                if german
                else "The search expired before a departure was detected."
            )
        else:
            reason = (
                "Bis zum Ende der Suche gab es keinen Treffer."
                if german
                else "The search ended without a match."
            )
        packages = " · ".join(
            f"{alarm['sizes'][size]}× {size.upper()}"
            for size in COMPARTMENTS
            if alarm["sizes"].get(size)
        )
        message = f"{reason}\n{'Gesucht' if german else 'Requested'}: {packages}"
        payload: dict = {"title": title, "message": message}
        if notifier == "none":
            payload["message"] += (
                "\nAuf der Karte kannst du eine neue Suche starten."
                if german
                else "\nYou can start a new search on the card."
            )
        else:
            self._prune_retries()
            token = secrets.token_hex(16)
            self.retries[token] = {
                "alarm_id": identifier,
                "created": dt_util.utcnow().isoformat(),
                "request": {
                    key: alarm[key]
                    for key in (
                        "sizes",
                        "stations",
                        "notifier",
                        "allow_larger",
                        "require_access",
                        "title",
                        "navigation",
                        "duration",
                    )
                    if key in alarm
                },
            }
            hours = alarm.get("duration", "1h")[0]
            payload["data"] = {
                "actions": [
                    {
                        "action": f"{RETRY_ACTION}{token}",
                        "title": f"Erneut suchen ({hours} Std.)"
                        if german
                        else f"Search again ({hours} h)",
                    }
                ]
            }

        async def send(_hass: HomeAssistant) -> None:
            try:
                await self.hass.services.async_call(
                    "persistent_notification" if notifier == "none" else "notify",
                    "create" if notifier == "none" else notifier,
                    payload,
                    blocking=True,
                )
            except Exception as err:
                _LOGGER.warning(
                    "Could not report an ended package search (%s)", type(err).__name__
                )

            self.hass.bus.async_fire(
                ALARM_EVENT,
                {
                    "type": "ended",
                    "alarm_id": identifier,
                    "title": alarm.get("title", ""),
                },
            )

        # Searches can expire during startup, before notify actions exist.
        async_at_started(self.hass, send)

    @callback
    def _prune_retries(self) -> None:
        cutoff = dt_util.utcnow() - RETRY_LIMIT
        self.retries = {
            token: retry
            for token, retry in self.retries.items()
            if dt_util.parse_datetime(retry["created"]) > cutoff
        }

    async def _async_retry(self, event: Event) -> None:
        """Repeat an ended search when its notification button is tapped."""
        action = event.data.get("action")
        if not isinstance(action, str) or not action.startswith(RETRY_ACTION):
            return
        async with self._lock:
            self._prune_retries()
            retry = self.retries.pop(action.removeprefix(RETRY_ACTION), None)
            if retry is None:
                return
            await self.store.async_save(self._snapshot())
        request = retry["request"]
        configured = {
            entry.data[CONF_PRIMARY_KEY]
            for entry in self.hass.config_entries.async_entries(DOMAIN)
        }
        stations = [item for item in request["stations"] if item in configured]
        await self._async_latest_data(set(stations))
        fields = {
            **request["sizes"],
            "stations": stations,
            "notifier": request["notifier"],
            "allow_larger": request.get("allow_larger", False),
            "require_access": request.get("require_access", False),
            "expires": request.get("duration", "1h"),
            "alarm_id": retry["alarm_id"],
            "title": request.get("title", ""),
        }
        if "navigation" in request:
            fields["navigation"] = request["navigation"]
        try:
            await self._async_start_search(fields)
        except HomeAssistantError as err:
            _LOGGER.warning("Could not repeat a package search: %s", err)
