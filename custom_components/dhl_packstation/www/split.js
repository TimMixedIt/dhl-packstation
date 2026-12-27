import { SIZES, availableCount, escapeHTML as esc, language } from "./data.js";
import { planningStationName } from "./planner.js";
import { directions, isStationOutOfOperation, packageFit, stationAccess } from "./station-view.js";

const accessOrder = { always: 0, open: 0, unknown: 1, closed: 2 };

// Assign exact sizes first, then larger compartments. Each slot is consumed once.
function assignPackages(stations, demand, allowLarger) {
  const capacity = stations.map(station => Object.fromEntries(
    SIZES.map(size => [size, availableCount(station, size)])
  ));
  const assignments = stations.map(() => []);
  const remaining = { ...demand };
  let substitutions = 0;
  function take(size, compartment, index) {
    const count = Math.min(remaining[size] || 0, capacity[index][compartment]);
    if (!count) return;
    remaining[size] -= count;
    capacity[index][compartment] -= count;
    assignments[index].push({ size, compartment, count });
    if (size !== compartment) substitutions += count;
  }
  for (const size of [...SIZES].reverse()) {
    for (let index = 0; index < stations.length; index++) take(size, size, index);
  }
  if (allowLarger) {
    for (let sizeIndex = SIZES.length - 1; sizeIndex >= 0; sizeIndex--) {
      const size = SIZES[sizeIndex];
      for (const compartment of SIZES.slice(sizeIndex + 1)) {
        for (let index = 0; index < stations.length; index++) take(size, compartment, index);
      }
    }
  }
  if (SIZES.some(size => (remaining[size] || 0) > 0) || assignments.some(rows => !rows.length)) return null;
  return { assignments, substitutions };
}

export function splitStations(items, demand = {}, options = {}, hass, now = new Date()) {
  if (!SIZES.some(size => Number.isSafeInteger(demand[size]) && demand[size] > 0)
    || SIZES.some(size => demand[size] !== undefined && (!Number.isSafeInteger(demand[size]) || demand[size] < 0))) return null;
  const eligible = [];
  const seen = new Set();
  for (const station of items) {
    if (seen.has(station.id) || isStationOutOfOperation(station)) continue;
    seen.add(station.id);
    const access = stationAccess(station, hass, now, true);
    const order = accessOrder[access.state] ?? 1;
    if (options.requireAccess && order !== 0) continue;
    const fit = packageFit(station, demand, Boolean(options.allowLarger));
    if (fit?.state === "fits") return null;
    // Both stops of a split need a complete, current observation.
    if (SIZES.some(size => availableCount(station, size) === null)) continue;
    eligible.push({ station, access, order });
  }
  let best = null;
  for (let first = 0; first < eligible.length; first++) {
    for (let second = first + 1; second < eligible.length; second++) {
      const pair = [eligible[first], eligible[second]];
      const allocation = assignPackages(pair.map(entry => entry.station), demand, Boolean(options.allowLarger));
      if (!allocation) continue;
      const accessScore = pair.filter(entry => entry.order !== 0).length * 3
        + pair.filter(entry => entry.order === 2).length;
      if (best && (accessScore > best.accessScore ||
          (accessScore === best.accessScore && allocation.substitutions >= best.substitutions))) continue;
      best = {
        stops: pair.map((entry, index) => ({ station: entry.station, access: entry.access, assignments: allocation.assignments[index] })),
        substitutions: allocation.substitutions,
        accessScore,
      };
    }
  }
  return best;
}

export function splitView(result, hass, config = {}) {
  if (!result) return "";
  const de = language(hass) === "de";
  return `<div class="recommendation-title">${de ? "Aufteilung auf zwei Stationen" : "Split across two stations"}</div>
    <p class="recommendation-meta">${de ? "An keiner einzelnen berücksichtigten Station passen alle Pakete. Die Reihenfolge ist ein Vorschlag." : "No single eligible station fits all packages. Stop order is a suggestion."}</p>
    ${result.stops.map(({ station, access, assignments }, index) => {
      const name = planningStationName(station);
      const rows = assignments.map(({ size, compartment, count }) => {
        const requested = `${count} × ${size.toUpperCase()}`;
        return size === compartment ? requested : de
          ? `${requested} in ${compartment.toUpperCase()}-Fächer`
          : `${requested} in ${compartment.toUpperCase()} compartments`;
      }).join(" · ");
      return `<div class="split-stop"><strong>${index + 1}. ${esc(name)}</strong>
        <div class="recommendation-info">${esc(rows)}</div>
        <div class="recommendation-meta">${esc(access.label)}</div>
        ${directions(station, hass, config.navigation)}</div>`;
    }).join("")}`;
}
