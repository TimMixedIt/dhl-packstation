import assert from "node:assert/strict";
import test from "node:test";
import { COMPARTMENT_LIMITS, compartmentFor, parseLength } from "../../custom_components/dhl_packstation/www/size.js";

test("picks the smallest compartment in any orientation", () => {
  assert.equal(compartmentFor([30, 20, 5]).size, "s");
  assert.equal(compartmentFor([5, 30, 20]).size, "s");
  assert.equal(compartmentFor([35, 25, 10]).size, "m");
  assert.equal(compartmentFor([45, 35, 20]).size, "l");
  assert.equal(compartmentFor([70, 30, 10]).size, "xl");
});

test("includes the limits and rejects anything above them", () => {
  for (const [size, limits] of Object.entries(COMPARTMENT_LIMITS)) assert.equal(compartmentFor(limits).size, size);
  assert.equal(compartmentFor([60, 43, 7.6]).size, "m");
  assert.equal(compartmentFor([75.1, 10, 5]).size, null);
  assert.equal(compartmentFor([50, 50, 50]).size, null);
});

test("marks parcels below the minimum and ignores incomplete input", () => {
  assert.equal(compartmentFor([14, 10, 2]).belowMinimum, true);
  assert.equal(compartmentFor([1, 15, 11]).belowMinimum, false);
  assert.equal(compartmentFor([30, 20, null]), null);
  assert.equal(parseLength("7,5"), 7.5);
  for (const value of ["", "0", "-3", "1e3", "abc"]) assert.equal(parseLength(value), null);
});
