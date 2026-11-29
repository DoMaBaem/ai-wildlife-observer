import assert from "node:assert/strict";
import test from "node:test";
import {LiveSensorHistory} from "../static/live-history.mjs";

function sample(index, temperature = index) {
  return {sampled_at: String(index).padStart(3, "0"), temperature, humidity: index % 3 ? 60 : null};
}

function range(start, end) {
  return Array.from({length: end - start + 1}, (_, i) => sample(start + i));
}

test("reconnect restores the latest 40 timestamps and preserves the EMA before the gap", () => {
  const expected = new LiveSensorHistory(["temperature", "humidity"], 40);
  for (const row of range(1, 81)) expected.merge([row]);
  const actual = new LiveSensorHistory(["temperature", "humidity"], 40);
  actual.merge(range(1, 41));
  actual.merge([sample(80), sample(81)]);
  actual.merge(range(42, 81).reverse());
  assert.deepEqual(actual.rows, expected.rows);
  assert.deepEqual(actual.rows.map((row) => row.sampled_at), range(42, 81).map((row) => row.sampled_at));
  assert.equal(actual.merge(range(1, 41)), false);
  assert.equal(actual.merge([sample(81)]), false);
});

test("late readings recompute subsequent EMA values and missing readings keep a gap", () => {
  const history = new LiveSensorHistory(["temperature"], 3);
  const temperatures = () => history.rows.map((row) => row.smoothed.temperature?.toFixed(3) ?? null);
  history.merge([sample(1, 20), sample(4, 24)]);
  history.merge([sample(3, null), sample(2, 24)]);
  assert.deepEqual(temperatures(), ["20.600", null, "21.110"]);
  history.merge([sample(5, 24)]);
  assert.deepEqual(temperatures(), [null, "21.110", "21.544"]);
});
