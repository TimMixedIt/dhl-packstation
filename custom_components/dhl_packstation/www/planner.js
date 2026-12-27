import { SIZES, availableCount, escapeHTML as esc, language, relativeTimestamp, stationName } from "./data.js";
import { directions, isStationOutOfOperation, packageFit, stationAccess } from "./station-view.js";
import { fitCompartments, weeklyWindows } from "./trip.js";

const ACCESS_ORDER = { always: 0, open: 0, unknown: 1, closed: 2 };
const CLOCK = new Intl.DateTimeFormat("en-GB", { timeZone: "Europe/Berlin", weekday: "short", hour: "numeric", minute: "numeric", hourCycle: "h23" });
const DAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];
const clockMinute = time => Number(time.slice(0, 2)) * 60 + Number(time.slice(3));
export function planningStationName(station) {
  const name = station.customName || station.meta.location_name;
  return name ? `${stationName(station)} · ${name}` : stationName(station);
}

export const hasDemand = demand => SIZES.some(size => (demand[size] ?? 0) > 0);

export function recommendStation(items, demand, options, hass, now) {
  if (!hasDemand(demand)) return null;
  const candidates = [];
  for (const station of items) {
    const fit = packageFit(station, demand, options.allowLarger);
    if (fit?.state !== "fits") continue;
    const access = stationAccess(station, hass, now, true);
    const order = ACCESS_ORDER[access.state];
    if (options.requireAccess && order !== 0) continue;
    const substitutions = fit.substitutions ?? [];
    const reserve = [];
    for (const size of SIZES) {
      if (!(demand[size] > 0)) continue;
      const available = availableCount(station, size);
      const used = demand[size]
        - substitutions.filter(change => change.size === size).reduce((sum, change) => sum + change.count, 0)
        + substitutions.filter(change => change.candidate === size).reduce((sum, change) => sum + change.count, 0);
      if (available !== null) reserve.push({ size, count: available - used });
    }
    const extra = reserve.reduce((sum, entry) => sum + entry.count, 0);
    const replaced = substitutions.reduce((sum, change) => sum + change.count, 0);
    const stamp = Date.parse(station.entities.source_timestamp?.state) || 0;
    candidates.push({ station, access, order, reserve, extra, replaced, stamp });
  }
  candidates.sort((a, b) => a.order - b.order || a.replaced - b.replaced || b.extra - a.extra
    || b.stamp - a.stamp || Number(options.favorites?.has(b.station.id)) - Number(options.favorites?.has(a.station.id)));
  return candidates[0] ?? null;
}

export function recommendationView(recommendation, hass, config, now) {
  if (!recommendation) return "";
  const { station, access, reserve, replaced } = recommendation;
  const de = language(hass) === "de";
  const name = planningStationName(station);
  const updated = relativeTimestamp(station, hass, now);
  const extra = reserve.filter(entry => entry.count > 0).map(({ size, count }) => `${count}× ${size.toUpperCase()}`).join(" · ");
  return `<div class="recommendation-title">${de ? "Empfohlene Station" : "Recommended station"}</div>
    <strong>${esc(name)}</strong>
    <div class="recommendation-info">
      <span>${de ? "Alle Pakete passen" : "Fits all packages"}</span>
      ${replaced ? `<span>${esc(de ? `${replaced} mit größerem Fach` : `${replaced} use larger compartments`)}</span>` : ""}
      ${extra ? `<span>${esc(de ? `Reserve ${extra}` : `Spare ${extra}`)}</span>` : ""}
    </div>
    <div class="recommendation-meta">${esc(access.label)}${updated ? ` · DHL ${esc(updated)}` : ""}</div>
    ${directions(station, hass, config.navigation)}`;
}

export function historicRates(station, demand, allowLarger, includeWindow) {
  const history = station.entities.free_total?.attributes?.package_availability_history;
  if (!Array.isArray(history) || !hasDemand(demand)) return [];
  return history.flatMap(({ weekday, start, days, samples }) => {
    if (!Array.isArray(samples) || !Number.isInteger(weekday) || weekday < 0 || weekday > 6
      || !Number.isInteger(start) || start < 0 || start > 22 || start % 2
      || !Number.isInteger(days) || days < 3 || (includeWindow && !includeWindow(weekday, start))) return [];
    let weight = 0;
    let matches = 0;
    for (const sample of samples) {
      if (!Array.isArray(sample) || sample.length !== 5) continue;
      const counts = sample.slice(0, 4);
      const contribution = sample[4];
      if (!counts.every(n => Number.isSafeInteger(n) && n >= 0)
        || !Number.isFinite(contribution) || contribution <= 0) continue;
      weight += contribution;
      const bySize = Object.fromEntries(SIZES.map((size, index) => [size, counts[index]]));
      if (fitCompartments(demand, bySize, allowLarger)?.state === "fits") matches += contribution;
    }
    return weight ? [{ weekday, start, days, percent: Math.round(matches / weight * 100) }] : [];
  });
}

function accessDuring(station, day, start, earliest) {
  const hours = station.entities.source_timestamp?.attributes?.station_hours;
  if (hours?.kind !== "access") return true;
  const windows = weeklyWindows(hours);
  const previous = windows[(day + 6) % 7].flatMap(([from, to]) =>
    to < from ? [[0, clockMinute(to)]] : []);
  const today = windows[day].map(([from, to]) => [
    clockMinute(from), to < from ? 1440 : clockMinute(to),
  ]);
  if (!today.length && !previous.length) return true;
  const remainingStart = Math.max(start * 60, earliest);
  const remainingEnd = (start + 2) * 60;
  return [...previous, ...today].some(([from, to]) => from <= remainingStart && to >= remainingEnd);
}

export function nextDropoffTimes(items, demand, options, now = new Date()) {
  const parts = Object.fromEntries(CLOCK.formatToParts(now).map(({ type, value }) => [type, value]));
  const day = DAYS.indexOf(parts.weekday);
  const minute = Number(parts.hour) * 60 + Number(parts.minute);
  const dayOffset = weekday => (weekday - day + 7) % 7;
  const candidates = items.flatMap(station => {
    if (isStationOutOfOperation(station)) return [];
    const canVisit = (weekday, start) => {
      const offset = dayOffset(weekday);
      const earliest = offset ? 0 : minute;
      return offset <= 1 && (start + 2) * 60 > earliest
        && accessDuring(station, weekday, start, earliest);
    };
    return historicRates(station, demand, options.allowLarger, canVisit)
      .filter(rate => rate.percent > 0)
      .map(rate => ({ ...rate, offset: dayOffset(rate.weekday), station }));
  });
  const best = [];
  for (const offset of [0, 1]) {
    const sorted = candidates.filter(rate => rate.offset === offset).sort((a, b) =>
      b.percent - a.percent || b.days - a.days || a.start - b.start);
    const seen = new Set();
    for (const rate of sorted) {
      if (seen.has(rate.start)) continue;
      seen.add(rate.start);
      best.push(rate);
      if (seen.size === 2) break;
    }
  }
  return best;
}
