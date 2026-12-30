import assert from "node:assert/strict";
import test from "node:test";
import { formatIST } from "../frontend/src/utils/formatIST.js";

test("formatIST converts ISO UTC (+00:00) to exact IST string", () => {
  assert.equal(formatIST("2026-12-30T08:54:52+00:00"), "30 Dec 2026, 2:24:52 PM IST");
});

test("formatIST converts Z-suffixed UTC and SQLite naive UTC identically", () => {
  assert.equal(formatIST("2026-12-30T08:55:16Z"), "30 Dec 2026, 2:25:16 PM IST");
  assert.equal(formatIST("2026-12-30 08:55:16"), "30 Dec 2026, 2:25:16 PM IST");
});

test("formatIST prevents double conversion on already-IST (+05:30) timestamps", () => {
  assert.equal(formatIST("2026-12-30T14:24:52+05:30"), "30 Dec 2026, 2:24:52 PM IST");
});

test("formatIST handles empty and sentinel labels cleanly", () => {
  assert.equal(formatIST("On demand"), "On demand");
  assert.equal(formatIST("Not scheduled"), "Not scheduled");
  assert.equal(formatIST(""), "—");
  assert.equal(formatIST(null), "—");
});
