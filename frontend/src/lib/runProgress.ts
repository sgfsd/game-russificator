interface ProjectStats {
  total?: number
  translated?: number
  skipped?: number
  failed?: number
  static_strings?: number | null
}

// A retry batch, the translation project and the writes to game files have different denominators.
export function projectProgress(stats: ProjectStats) {
  const total = stats.total ?? 0
  const done = stats.translated ?? 0
  const staticStrings = stats.static_strings ?? null
  const pending = Math.max(0, total - done - (stats.skipped ?? 0) - (stats.failed ?? 0))
  const partial = staticStrings !== null || pending > 0 || !!stats.failed || !!stats.skipped
  return { total, done, staticStrings, pending, partial, fraction: total ? done / total : null }
}
