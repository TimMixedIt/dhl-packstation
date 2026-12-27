import test from "node:test";
import assert from "node:assert/strict";
import { splitStations, splitView } from "../../custom_components/dhl_packstation/www/split.js";

const now = new Date("2026-12-11T12:00:00Z");
const hass = { locale: { language: "de" } };
function station(id, counts, access = "always", stale = false) {
  const hours = access === "unknown" ? undefined : {
    kind: "access",
    weekdays: Object.fromEntries(["mon","tue","wed","thu","fri","sat","sun"].map(day =>
      [day, access === "always" ? [["00:00","24:00"]] : [["01:00","02:00"]]])),
  };
  return {
    id, meta: { station_number: id, location_type: "PACKSTATION" },
    entities: {
      stale_data: { state: stale ? "on" : "off" },
      source_timestamp: { attributes: { station_hours: hours } },
      ...Object.fromEntries(["s","m","l","xl"].map((size,index) => [
        "free_" + size, { state: counts[index] === null ? "unavailable" : String(counts[index]) },
      ])),
    },
  };
}

test("no split when a single eligible station fits", () => {
  const items = [station("1",[0,2,0,0]), station("2",[0,3,0,0])];
  assert.equal(splitStations(items,{m:2},{},hass,now),null);
});

test("split covers every package and respects size and capacity", () => {
  const items = [station("1",[0,2,0,0]), station("2",[0,1,1,0])];
  const result = splitStations(items,{m:3,l:1},{},hass,now);
  assert.equal(result.stops.length,2);
  assert.equal(result.substitutions,0);
  assert.equal(result.stops.flatMap(stop=>stop.assignments).reduce((sum,a)=>sum+a.count,0),4);
  assert.match(splitView(result,hass),/Aufteilung auf zwei Stationen/);
});

test("larger compartments are assigned once", () => {
  const items = [station("1",[0,1,1,0]), station("2",[0,0,0,1])];
  assert.equal(splitStations(items,{m:3},{allowLarger:false},hass,now),null);
  const result = splitStations(items,{m:3},{allowLarger:true},hass,now);
  assert.equal(result.substitutions,2);
  assert.equal(result.stops.flatMap(stop=>stop.assignments).reduce((sum,a)=>sum+a.count,0),3);
  assert.match(splitView(result,hass),/XL-Fächer/);
  assert.equal(splitStations(items,{m:4},{allowLarger:true},hass,now),null);
});

test("missing and stale counts never become capacity", () => {
  const first = station("1",[0,2,0,0]);
  assert.equal(splitStations([first,station("2",[0,2,0,0],"always",true)],{m:4},{},hass,now),null);
  assert.equal(splitStations([first,station("2",[0,2,null,0])],{m:4},{},hass,now),null);
  assert.equal(splitStations([first,station("2",[0,null,0,0])],{m:4},{},hass,now),null);
});

test("requireAccess excludes closed and unknown stations", () => {
  const first = station("1",[0,2,0,0]);
  assert.equal(splitStations([first,station("2",[0,2,0,0],"closed")],{m:4},{requireAccess:true},hass,now),null);
  assert.equal(splitStations([first,station("2",[0,2,0,0],"unknown")],{m:4},{requireAccess:true},hass,now),null);
  assert.ok(splitStations([first,station("2",[0,2,0,0],"closed")],{m:4},{},hass,now));
});

test("prefer open pairs and avoid duplicate stations", () => {
  const first = station("1",[0,2,0,0]);
  const result = splitStations([first,station("2",[0,2,0,0],"closed"),station("3",[0,2,0,0])],{m:4},{},hass,now);
  assert.deepEqual(result.stops.map(stop=>stop.station.id),["1","3"]);
  assert.equal(splitStations([first,first],{m:4},{},hass,now),null);
});

test("invalid or empty demand cannot produce a split", () => {
  const items = [station("1",[0,2,0,0]),station("2",[0,2,0,0])];
  for (const demand of [{},{m:-1},{m:1.5},{m:NaN}]) {
    assert.equal(splitStations(items,demand,{},hass,now),null);
  }
  assert.equal(splitView(null,hass),"");
});

test("unavailable stations do not prevent a split among qualified stations", () => {
  const items = [station("1",[0,2,0,0]), station("2",[0,2,0,0]), station("3",[0,0,0,0],"always",true)];
  assert.deepEqual(splitStations(items,{m:4},{},hass,now).stops.map(stop=>stop.station.id),["1","2"]);
});

test("a station out of operation cannot be part of a split", () => {
  const first = station("1", [0,2,0,0]);
  const second = station("2", [0,2,0,0]);
  second.entities.source_timestamp.attributes.operating_status = "out_of_operation";
  assert.equal(splitStations([first,second], {m:4}, {}, hass, now), null);
});
