import assert from "node:assert/strict"
import test from "node:test"
import { projectProgress } from "../frontend/src/lib/runProgress.ts"

test("final totals replace the last retry counter and distinguish direct writes", () => {
  const p = projectProgress({total: 2554, translated: 2498, skipped: 54, failed: 2, static_strings: 114})
  assert.equal(p.done, 2498)
  assert.equal(p.total, 2554)
  assert.equal(Math.floor(p.fraction * 100), 97)
  assert.equal(p.pending, 0)
  assert.ok(p.partial)
  assert.equal(p.staticStrings, 114)
})

test("cancellation and missing totals never imply a completed translation", () => {
  const p = projectProgress({total: 12, translated: 3, skipped: 2, failed: 1})
  assert.equal(p.pending, 6)
  assert.equal(p.fraction, .25)
  assert.equal(p.staticStrings, null)
  assert.equal(projectProgress({}).fraction, null)
})

test("entries and rendered output are separate quantities", () => {
  assert.equal(projectProgress({total: 8, translated: 8}).partial, false)
  assert.equal(projectProgress({total: 8, translated: 8, static_strings: 0}).partial, true)
  assert.equal(projectProgress({total: 8, translated: 7, skipped: 1}).fraction, 7 / 8)
})
