// Wording and small rules for the voice jobs (enrol and recognition test). Plain functions, tested in
// tests/voiceJob.test.mjs. The job object is what GET /api/voice/job returns (see docs/PART11G.md).

export const CONFIRM_REENROLL = "re-enroll";
export const CONFIRM_CLEAR = "delete voice";

export function isRunning(job) {
  return !!job && job.status === "running";
}

/** True when there is a job to show (the server answers {status: "idle"} when none has run). */
export function hasJob(job) {
  return !!job && !!job.status && job.status !== "idle";
}

const STEP_TEXT = {
  starting: "Starting",
  loading: "Loading the speaker model",
  saving: "Saving the voiceprint",
  stopping: "Stopping",
  done: "Finished",
  failed: "Failed",
  stopped: "Stopped",
};

export function jobTitle(job) {
  if (!job) return "";
  return job.kind === "enroll" ? "Enrolling your voice" : job.kind === "test" ? "Recognition test" : "Voice job";
}

export function stepText(job) {
  if (!job) return "";
  if (job.step === "recording") return `Sentence ${job.n || 1} of ${job.total || "?"}`;
  if (job.step === "listening") return `Attempt ${job.n || 1} of ${job.total || "?"}`;
  return STEP_TEXT[job.step] || "";
}

const clamp = (x) => Math.max(0, Math.min(1, x));

/** 0 to 1, for the progress bar. */
export function progress(job) {
  if (!job || !job.total) return 0;
  if (job.status === "done") return 1;
  if (job.step === "saving") return 1;
  if (job.kind === "enroll") return clamp(((job.n || 1) - 1) / job.total); // n is the sentence being recorded now
  if (job.kind === "test") return clamp((Array.isArray(job.samples) ? job.samples.length : 0) / job.total);
  return 0;
}

export const fmt = (x) => (typeof x === "number" && Number.isFinite(x) ? x.toFixed(2) : "–");

/** One line for one recognition-test attempt. */
export function attemptText(s) {
  if (!s) return "";
  const score = typeof s.score === "number" ? ` (score ${fmt(s.score)})` : "";
  if (s.accepted) return `Recognised${score}`;
  if (s.hint) return s.hint; // too short, too quiet or distorted: the server already wrote the advice
  if (s.band === "not_enrolled") return "Not recognised"; // Part 24
  return `Not recognised${score}`;
}

export function testSummary(report) {
  if (!report || !report.attempts) return "Nothing was scored.";
  const { attempts, accepted } = report;
  if (attempts === 1) return accepted ? "Your voice was recognised." : "Your voice was not recognised.";
  if (accepted === attempts) return `Your voice was recognised ${attempts} out of ${attempts} times.`;
  if (accepted === 0) return `Your voice was not recognised in any of the ${attempts} attempts.`;
  return `Your voice was recognised ${accepted} out of ${attempts} times.`;
}

export function enrollScoreLine(report) {
  if (!report || report.min_score == null) return "";
  return `How well your samples agree with each other: lowest ${fmt(report.min_score)}, average ${fmt(report.mean_score)}.`;
}

/** The plain-words result of a finished job, or "" while it runs. */
export function outcome(job) {
  if (!job || job.status === "running" || job.status === "idle") return "";
  if (job.status === "cancelled") return "Stopped. Nothing was changed.";
  if (job.status === "failed") return job.message || "The job failed.";
  if (job.kind === "enroll") return job.saved ? job.message || "Voiceprint saved." : job.message || "Not saved.";
  return `${testSummary(job.report)} ${job.message || ""}`.trim();
}

export function enrolledText(v) {
  if (!v) return "";
  if (!v.configured) return "Settings can't be read";
  if (v.error && !v.enrolled) return v.error;
  if (!v.enrolled) return "Not enrolled";
  const when = v.enrolled_at ? new Date(v.enrolled_at * 1000) : null;
  const date = when && !Number.isNaN(when.getTime()) ? ` on ${when.toLocaleDateString()}` : "";
  return `Enrolled, ${v.samples} samples${date}`;
}
