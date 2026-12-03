/**
 * Live state of Hiro's care mode, built from the robot's `hiro_event` messages,
 * plus care-log metrics for the Care tab. Pure functions, so they are easy to test.
 */

export type CarePhase =
  | 'off'
  | 'starting'
  | 'standby'
  | 'talking'
  | 'pain'
  | 'step'
  | 'follow_up'
  | 'paused'
  | 'stopped';

export type StepOutcome =
  | 'done'
  | 'heard'
  | 'skipped'
  | 'needs_help'
  | 'unconfirmed'
  | 'escalated'
  | 'spoken';

export interface CareStep {
  number: number;
  total: number;
  text: string;
  outcome: StepOutcome | null;
}

export interface CareInjury {
  injury: string | null;
  body_part: string | null;
  bleeding?: boolean;
  helping_other?: boolean;
  red_flags: string[];
  supplies: string[];
  escalate?: boolean;
}

export interface TranscriptLine {
  id: number;
  who: 'hiro' | 'person' | 'staff' | 'system';
  text: string;
  typed?: boolean;
  time: number;
}

export interface CareAlert {
  id: number;
  redFlags: string[];
  heard: string;
  time: number;
}

export interface CareRecord {
  started: number;
  wake?: string;
  injuries: CareInjury[];
  pain: number | null;
  steps: { number: number; text: string; outcome: StepOutcome }[];
  escalated: boolean;
  satisfied: boolean | null;
  outcome: string | null;
  seconds?: number;
  seconds_to_supplies?: number | null;
}

export interface CareState {
  phase: CarePhase;
  listening: boolean;
  canPoint: boolean | null;
  hasHearing: boolean | null;
  injury: CareInjury | null;
  pain: number | null;
  steps: CareStep[];
  pointingAt: string | null;
  transcript: TranscriptLine[];
  alert: CareAlert | null;
  lastRecord: CareRecord | null;
  nextId: number;
}

export const MAX_TRANSCRIPT = 60;

export const initialCareState: CareState = {
  phase: 'off',
  listening: false,
  canPoint: null,
  hasHearing: null,
  injury: null,
  pain: null,
  steps: [],
  pointingAt: null,
  transcript: [],
  alert: null,
  lastRecord: null,
  nextId: 1,
};

const RED_FLAG_LABELS: Record<string, string> = {
  heavy_bleeding: 'Heavy bleeding',
  head: 'Head injury / fainting',
  eye: 'Eye injury',
  chemical: 'Chemical burn',
  electrical: 'Electrical injury',
  broken_bone: 'Possible broken bone',
  numb: 'Numbness / tingling',
  large_burn: 'Large burn',
  breathing: 'Breathing problem',
  allergy: 'Allergic reaction',
};

export const redFlagLabel = (flag: string) =>
  RED_FLAG_LABELS[flag] ?? flag.replace(/_/g, ' ').replace(/^./, (c) => c.toUpperCase());

function addLine(state: CareState, line: Omit<TranscriptLine, 'id'>): CareState {
  const transcript = [...state.transcript, { ...line, id: state.nextId }].slice(-MAX_TRANSCRIPT);
  return { ...state, transcript, nextId: state.nextId + 1 };
}

/** Applies one `hiro_event` from the robot. Unknown kinds leave the state unchanged. */
export function reduceCareEvent(state: CareState, event: any): CareState {
  if (!event || typeof event.kind !== 'string') {
    return state;
  }
  const time = typeof event.time === 'number' ? event.time : Date.now() / 1000;

  switch (event.kind) {
    case 'state': {
      const phase = (event.state as CarePhase) || state.phase;
      if (phase === 'talking') {
        // A new interaction: clear the last one's details.
        return {
          ...state,
          phase,
          listening: false,
          injury: null,
          pain: null,
          steps: [],
          pointingAt: null,
        };
      }
      if (phase === 'stopped') {
        return { ...state, phase: 'off', listening: false, pointingAt: null };
      }
      return { ...state, phase, listening: phase === 'standby' ? state.listening : false };
    }
    case 'ready':
      return {
        ...state,
        phase: 'standby',
        canPoint: typeof event.can_point === 'boolean' ? event.can_point : state.canPoint,
        hasHearing: typeof event.has_hearing === 'boolean' ? event.has_hearing : state.hasHearing,
      };
    case 'listening':
      return { ...state, listening: true, pointingAt: null };
    case 'said':
      return addLine(
        { ...state, listening: false },
        { who: event.staff ? 'staff' : 'hiro', text: String(event.text ?? ''), time }
      );
    case 'heard':
      return addLine(
        { ...state, listening: false },
        { who: 'person', text: String(event.text ?? ''), typed: !!event.typed, time }
      );
    case 'pointing':
      return { ...state, pointingAt: typeof event.bin === 'string' ? event.bin : null };
    case 'triage': {
      const injury: CareInjury = {
        injury: event.injury ?? null,
        body_part: event.body_part ?? null,
        bleeding: !!event.bleeding,
        helping_other: !!event.helping_other,
        red_flags: Array.isArray(event.red_flags) ? event.red_flags : [],
        supplies: Array.isArray(event.supplies) ? event.supplies : [],
        escalate: !!event.escalate,
      };
      return { ...state, injury };
    }
    case 'pain':
      return { ...state, pain: typeof event.pain === 'number' ? event.pain : null };
    case 'step': {
      const step: CareStep = {
        number: Number(event.number) || 0,
        total: Number(event.total) || 0,
        text: String(event.text ?? ''),
        outcome: (event.outcome as StepOutcome) ?? null,
      };
      // A nested injury restarts the numbering at step 1.
      const base = step.number === 1 && step.outcome === null ? [] : state.steps;
      const steps = base.filter((s) => s.number !== step.number);
      steps.push(step);
      steps.sort((a, b) => a.number - b.number);
      return { ...state, phase: 'step', steps };
    }
    case 'escalated': {
      const alert: CareAlert = {
        id: state.nextId,
        redFlags: Array.isArray(event.red_flags) ? event.red_flags : [],
        heard: String(event.heard ?? ''),
        time,
      };
      return addLine(
        { ...state, alert },
        { who: 'system', text: `🚨 Escalated: ${alert.redFlags.map(redFlagLabel).join(', ') || 'red flag'}`, time }
      );
    }
    case 'interaction':
      return { ...state, lastRecord: event.record ?? null };
    default:
      return state;
  }
}

export function clearAlert(state: CareState): CareState {
  return { ...state, alert: null };
}

/** The robot's status reply says whether care mode is the running activity. */
export function isCareActivity(name: string | null | undefined): boolean {
  return !!name && name.startsWith('hiro_first_aid');
}

export const PHASE_LABELS: Record<CarePhase, string> = {
  off: 'Care mode is off',
  starting: 'Starting care mode…',
  standby: 'Standing by. Say "Hiro, help"',
  talking: 'Talking with someone',
  pain: 'Asking about pain',
  step: 'Guiding care steps',
  follow_up: 'Checking satisfaction',
  paused: 'Paused (bin calibration)',
  stopped: 'Care mode stopped',
};

export const OUTCOME_LABELS: Record<StepOutcome, { icon: string; label: string }> = {
  done: { icon: '✅', label: 'Done' },
  heard: { icon: '👂', label: 'Understood' },
  skipped: { icon: '⏭️', label: 'Skipped' },
  needs_help: { icon: '🙋', label: 'Needed staff help' },
  unconfirmed: { icon: '❔', label: 'No answer' },
  escalated: { icon: '🚨', label: 'Escalated' },
  spoken: { icon: '🗣️', label: 'Read out' },
};

// --- Care log metrics -----------------------------------------------------

export interface CareMetrics {
  interactions: number;
  cared: number;
  escalations: number;
  notUnderstood: number;
  medianSecondsToSupplies: number | null;
  stepCompletionRate: number | null; // done / action steps that were asked about
  satisfactionRate: number | null; // satisfied / answered
  averagePain: number | null;
  injuryCounts: Record<string, number>;
}

const median = (values: number[]): number | null => {
  if (!values.length) return null;
  const sorted = [...values].sort((a, b) => a - b);
  const mid = Math.floor(sorted.length / 2);
  return sorted.length % 2 ? sorted[mid] : (sorted[mid - 1] + sorted[mid]) / 2;
};

export function computeMetrics(records: CareRecord[]): CareMetrics {
  const toSupplies: number[] = [];
  const pains: number[] = [];
  const injuryCounts: Record<string, number> = {};
  let done = 0;
  let asked = 0;
  let satisfied = 0;
  let answered = 0;
  let escalations = 0;
  let cared = 0;
  let notUnderstood = 0;

  for (const r of records) {
    if (r.escalated) escalations += 1;
    if (r.outcome === 'cared') cared += 1;
    if (r.outcome === 'not_understood') notUnderstood += 1;
    if (typeof r.seconds_to_supplies === 'number') toSupplies.push(r.seconds_to_supplies);
    if (typeof r.pain === 'number') pains.push(r.pain);
    if (typeof r.satisfied === 'boolean') {
      answered += 1;
      if (r.satisfied) satisfied += 1;
    }
    for (const s of r.steps || []) {
      if (s.outcome === 'heard' || s.outcome === 'spoken') continue;
      asked += 1;
      if (s.outcome === 'done') done += 1;
    }
    for (const i of r.injuries || []) {
      const key = i.injury || (i.supplies?.length ? 'supplies only' : 'unknown');
      injuryCounts[key] = (injuryCounts[key] || 0) + 1;
    }
  }

  return {
    interactions: records.length,
    cared,
    escalations,
    notUnderstood,
    medianSecondsToSupplies: median(toSupplies),
    stepCompletionRate: asked ? done / asked : null,
    satisfactionRate: answered ? satisfied / answered : null,
    averagePain: pains.length ? pains.reduce((a, b) => a + b, 0) / pains.length : null,
    injuryCounts,
  };
}

const csvCell = (value: unknown): string => {
  const text = value === null || value === undefined ? '' : String(value);
  return /[",\n]/.test(text) ? `"${text.replace(/"/g, '""')}"` : text;
};

/** One row per interaction, for analysis in a spreadsheet. */
export function recordsToCsv(records: CareRecord[]): string {
  const header = [
    'started', 'outcome', 'injuries', 'body_parts', 'red_flags', 'supplies', 'pain',
    'steps_total', 'steps_done', 'steps_skipped', 'steps_needs_help', 'steps_unconfirmed',
    'satisfied', 'seconds_to_supplies', 'seconds',
  ];
  const rows = records.map((r) => {
    const steps = r.steps || [];
    const count = (o: StepOutcome) => steps.filter((s) => s.outcome === o).length;
    const injuries = r.injuries || [];
    return [
      new Date(r.started * 1000).toISOString(),
      r.outcome,
      injuries.map((i) => i.injury || '').filter(Boolean).join('; '),
      injuries.map((i) => i.body_part || '').filter(Boolean).join('; '),
      injuries.flatMap((i) => i.red_flags || []).join('; '),
      injuries.flatMap((i) => i.supplies || []).join('; '),
      r.pain,
      steps.length,
      count('done'),
      count('skipped'),
      count('needs_help'),
      count('unconfirmed'),
      r.satisfied === null || r.satisfied === undefined ? '' : r.satisfied ? 'yes' : 'no',
      r.seconds_to_supplies,
      r.seconds,
    ].map(csvCell).join(',');
  });
  return [header.join(','), ...rows].join('\n');
}

export const SUPPLIES = ['wipes', 'gauze', 'bandages', 'burn cream', 'ice packs', 'gloves'] as const;

export interface StockEntry {
  count: number | null;
  used: number;
  left: number | null;
  low: boolean;
}

export interface HiroSettings {
  home_mode: 'first_aid' | 'alive';
  confirm_steps: boolean;
  wait_minutes: number;
  voice: 'baymax' | 'classic';
  intro: boolean;
  use_llm: boolean;
  subtitles: boolean;
  stock: Record<string, { count: number; since: number }>;
  low_stock_at: number;
}
