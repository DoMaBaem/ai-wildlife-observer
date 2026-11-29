import assert from "node:assert/strict";
import test from "node:test";
import {LiveSensorHistory} from "../static/live-history.mjs";

function sample(index, temperature = index) {
  return {sampled_at: String(index).padStart(3, "0"), temperature, humidity: index % 3 ? 60 : null};
}

function range(start, end) {
  return Array.from({length: end - start + 1}, (_, i) => sample(start + i));
}

test("reconnect restores the latest 20 timestamps and preserves the EMA before the gap", () => {
  const expected = new LiveSensorHistory(["temperature", "humidity"]);
  for (const row of range(1, 41)) expected.merge([row]);
  const actual = new LiveSensorHistory(["temperature", "humidity"]);
  actual.merge(range(1, 20));
  actual.merge([sample(40), sample(41)]);
  actual.merge(range(21, 40).reverse());
  assert.deepEqual(actual.rows, expected.rows);
  assert.deepEqual(actual.rows.map((row) => row.sampled_at), range(22, 41).map((row) => row.sampled_at));
  assert.equal(actual.merge(range(1, 20)), false);
  assert.equal(actual.merge([sample(41)]), false);
});

test("late readings recompute subsequent EMA values and missing readings keep a gap", () => {
  const history = new LiveSensorHistory(["temperature"], 3);
  history.merge([sample(1, 20), sample(4, 24)]);
  history.merge([sample(3, null), sample(2, 24)]);
  assert.deepEqual(history.rows.map((row) => row.smoothed.temperature), [21, null, 21.75]);
  history.merge([sample(5, 24)]);
  assert.deepEqual(history.rows.map((row) => row.smoothed.temperature), [null, 21.75, 22.3125]);
});
