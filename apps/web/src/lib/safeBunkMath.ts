export type BandStatus = "ELIGIBLE" | "CONDONATION_BAND" | "DETAINED_RISK";

export interface SimulatedCourseProjection {
  projectedAttended: number;
  projectedTotal: number;
  attendancePct: number;
  bSafe: number;
  rNeeded: number;
  bandStatus: BandStatus;
}

/**
 * Mirrors backend PostgreSQL `attendance.student_course_standing_mv` and
 * `get_safe_bunk_simulator` math identically.
 */
export function simulateCourseStanding(params: {
  weightedAttended: number;
  weightedTotal: number;
  thresholdPct: number;
  condonationBandMin: number;
  deltaAttend: number;
  deltaSkip: number;
}): SimulatedCourseProjection {
  const attended = Math.max(0, params.weightedAttended + params.deltaAttend);
  const total = Math.max(
    0,
    params.weightedTotal + params.deltaAttend + params.deltaSkip
  );
  const threshold = params.thresholdPct / 100;

  const attendancePct =
    total > 0 ? Math.round((attended / total) * 10000) / 100 : 100;

  let bSafe = 0;
  let rNeeded = 0;

  if (total > 0 && threshold > 0 && threshold < 1) {
    if (attendancePct >= params.thresholdPct) {
      bSafe = Math.max(0, Math.floor((attended - threshold * total) / threshold));
    } else {
      rNeeded = Math.max(
        0,
        Math.ceil((threshold * total - attended) / (1 - threshold))
      );
    }
  }

  let bandStatus: BandStatus = "DETAINED_RISK";
  if (attendancePct >= params.thresholdPct) {
    bandStatus = "ELIGIBLE";
  } else if (attendancePct >= params.condonationBandMin) {
    bandStatus = "CONDONATION_BAND";
  }

  return {
    projectedAttended: Math.round(attended * 100) / 100,
    projectedTotal: Math.round(total * 100) / 100,
    attendancePct,
    bSafe,
    rNeeded,
    bandStatus,
  };
}
