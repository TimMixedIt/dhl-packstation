import test from "node:test";
import assert from "node:assert/strict";
import { historicRates, nextDropoffTimes, recommendStation } from "../../custom_components/dhl_packstation/www/planner.js";

const days = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"];
const sizes = ["s", "m", "l", "xl"];
const now = new Date("2026-12-11T12:00:00Z");
const hass = { language: "de" };

function station(id, counts, options = {}) {
  const { fresh = true, hours = ["00:00", "24:00"], history = [] } = options;
  return {
    id,
    entities: {
      ...Object.fromEntries(sizes.map((size, index) => [`free_${size}`, { state: String(counts[index]) }])),
      free_total: { attributes: { package_availability_history: history } },
      stale_data: { state: fresh ? "off" : "on" },
      source_timestamp: { state: now.toISOString(), attributes: {
        station_hours: { kind: "access", weekdays: Object.fromEntries(days.map(day => [day, [hours]])) },
      } },
    },
  };
}

test("recommendation ranks access, substitutions and real reserve, discarding stale figures", () => {
  const stale = station("stale", [4, 20, 2, 1], { fresh: false });
  const closed = station("closed", [4, 14, 2, 1], { hours: ["06:00", "12:00"] });
  const substituted = station("substituted", [50, 0, 4, 1]);
  const leader = station("leader", [4, 7, 2, 1]);
  const smaller = station("smaller", [4, 4, 2, 1]);
  const recommendation = recommendStation([stale, closed, substituted, smaller, leader], { m: 2 },
    { allowLarger: true }, hass, now);
  assert.equal(recommendation.station.id, "leader");
  assert.deepEqual(recommendation.reserve, [{ size: "m", count: 5 }]);
  assert.equal(recommendStation([closed], { m: 2 }, { requireAccess: true }, hass, now), null);
  assert.equal(recommendStation([leader], {}, {}, hass, now), null);
});

test("demand must fit a simultaneous snapshot and never reuses a larger compartment", () => {
  const mixed = station("mixed", [3, 5, 1, 0], { history: [
    { weekday: 4, start: 14, days: 4, samples: [[2, 0, 0, 0, 1.5], [0, 3, 0, 0, 1.5], [1, 2, 0, 0, 1]] },
    { weekday: 5, start: 14, days: 2, samples: [[2, 3, 0, 0, 2]] },
    { weekday: 5, start: 16, days: 4, samples: [[0, 0, 1, 0, 4]] },
  ] });
  assert.deepEqual(historicRates(mixed, { s: 1, m: 2 }, false).map(rate => rate.percent), [25, 0]);
  assert.deepEqual(historicRates(mixed, { s: 1, m: 2 }, true).map(rate => rate.percent), [63, 0]);
});

test("best times use Berlin time and exclude elapsed and closed windows", () => {
  const windows = [
    { weekday: 4, start: 10, days: 4, samples: [[0, 4, 0, 0, 4]] },
    { weekday: 4, start: 14, days: 4, samples: [[0, 4, 0, 0, 3], [0, 0, 0, 0, 1]] },
    { weekday: 4, start: 18, days: 4, samples: [[0, 4, 0, 0, 4]] },
    { weekday: 5, start: 10, days: 4, samples: [[0, 4, 0, 0, 4]] },
    { weekday: 6, start: 10, days: 4, samples: [[0, 4, 0, 0, 4]] },
  ];
  const sample = station("sample", [0, 4, 0, 0], { history: windows, hours: ["07:00", "19:00"] });
  const result = nextDropoffTimes([sample], { m: 3 }, {}, now);
  assert.deepEqual(result.map(({ offset, start, percent }) => [offset, start, percent]), [[0, 14, 75], [1, 10, 100]]);
});
