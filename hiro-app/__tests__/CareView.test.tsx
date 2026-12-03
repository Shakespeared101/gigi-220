/**
 * @format
 */

import React from 'react';
import ReactTestRenderer from 'react-test-renderer';
import { CareView, CareViewProps } from '../src/components/Care/CareView';
import {
  CareRecord,
  CareState,
  HiroSettings,
  clearAlert,
  computeMetrics,
  initialCareState,
  isCareActivity,
  recordsToCsv,
  reduceCareEvent,
} from '../src/components/Care/careState';

const SETTINGS: HiroSettings = {
  home_mode: 'first_aid',
  confirm_steps: true,
  wait_minutes: 3,
  voice: 'baymax',
  intro: true,
  use_llm: true,
  subtitles: true,
  stock: {},
  low_stock_at: 3,
};

const run = (events: any[], start: CareState = initialCareState) => events.reduce(reduceCareEvent, start);

const record = (overrides: Partial<CareRecord> = {}): CareRecord => ({
  started: 1_700_000_000,
  injuries: [{ injury: 'cut', body_part: 'finger', red_flags: [], supplies: ['wipes', 'bandages'] }],
  pain: 3,
  steps: [
    { number: 1, text: 'Rinse it.', outcome: 'done' },
    { number: 2, text: 'Clean it.', outcome: 'skipped' },
    { number: 3, text: "Don't pick at it.", outcome: 'heard' },
  ],
  escalated: false,
  satisfied: true,
  outcome: 'cared',
  seconds: 95,
  seconds_to_supplies: 12,
  ...overrides,
});

describe('care state reducer', () => {
  it('follows an interaction from wake to steps', () => {
    const s = run([
      { kind: 'ready', can_point: true, has_hearing: true },
      { kind: 'listening', seconds: 10 },
      { kind: 'heard', text: 'Hiro I cut my finger' },
      { kind: 'state', state: 'talking' },
      { kind: 'triage', injury: 'cut', body_part: 'finger', red_flags: [], supplies: ['wipes'] },
      { kind: 'pointing', bin: 'left_1' },
      { kind: 'said', text: 'Take the wipes from this bin.' },
      { kind: 'pain', pain: 4 },
      { kind: 'step', number: 1, total: 3, text: 'Rinse it.', outcome: null },
      { kind: 'step', number: 1, total: 3, text: 'Rinse it.', outcome: 'done' },
      { kind: 'step', number: 2, total: 3, text: 'Clean it.', outcome: null },
    ]);
    expect(s.phase).toBe('step');
    expect(s.canPoint).toBe(true);
    expect(s.injury?.injury).toBe('cut');
    expect(s.pain).toBe(4);
    expect(s.steps.map((x) => [x.number, x.outcome])).toEqual([[1, 'done'], [2, null]]);
    expect(s.transcript.map((l) => l.who)).toEqual(['person', 'hiro']);
    expect(s.listening).toBe(false);
  });

  it('a new interaction clears the last one, and step 1 restarts the list', () => {
    let s = run([
      { kind: 'triage', injury: 'burn', body_part: null, red_flags: [], supplies: [] },
      { kind: 'step', number: 2, total: 2, text: 'b', outcome: 'done' },
    ]);
    s = reduceCareEvent(s, { kind: 'step', number: 1, total: 4, text: 'a', outcome: null });
    expect(s.steps).toHaveLength(1);
    s = reduceCareEvent(s, { kind: 'state', state: 'talking' });
    expect(s.injury).toBeNull();
    expect(s.steps).toEqual([]);
  });

  it('raises and clears a staff alert', () => {
    const s = run([{ kind: 'escalated', red_flags: ['heavy_bleeding'], heard: "it won't stop bleeding" }]);
    expect(s.alert?.redFlags).toEqual(['heavy_bleeding']);
    expect(s.transcript[0].text).toContain('Heavy bleeding');
    expect(clearAlert(s).alert).toBeNull();
  });

  it('ignores junk and caps the transcript', () => {
    expect(reduceCareEvent(initialCareState, null)).toBe(initialCareState);
    expect(reduceCareEvent(initialCareState, { kind: 'mystery' })).toBe(initialCareState);
    const many = Array.from({ length: 100 }, (_, i) => ({ kind: 'said', text: `line ${i}` }));
    const s = run(many);
    expect(s.transcript).toHaveLength(60);
    expect(s.transcript[59].text).toBe('line 99');
  });

  it('stopped turns care mode off', () => {
    expect(run([{ kind: 'ready' }, { kind: 'state', state: 'stopped' }]).phase).toBe('off');
  });

  it('recognises the care activity name', () => {
    expect(isCareActivity('hiro_first_aid.py')).toBe(true);
    expect(isCareActivity('alive_mode.py')).toBe(false);
    expect(isCareActivity(null)).toBe(false);
  });
});

describe('care log metrics', () => {
  it('computes HRI measures', () => {
    const m = computeMetrics([
      record(),
      record({ escalated: true, outcome: 'escalated', steps: [], satisfied: null, pain: null, seconds_to_supplies: 20 }),
      record({ satisfied: false, pain: 9, seconds_to_supplies: 6 }),
    ]);
    expect(m.interactions).toBe(3);
    expect(m.escalations).toBe(1);
    expect(m.cared).toBe(2);
    expect(m.medianSecondsToSupplies).toBe(12);
    // Advice steps ("heard") don't count: 2 done of 4 asked.
    expect(m.stepCompletionRate).toBeCloseTo(0.5);
    expect(m.satisfactionRate).toBeCloseTo(0.5);
    expect(m.averagePain).toBeCloseTo(6);
    expect(m.injuryCounts.cut).toBe(3);
  });

  it('handles an empty log', () => {
    const m = computeMetrics([]);
    expect(m.stepCompletionRate).toBeNull();
    expect(m.medianSecondsToSupplies).toBeNull();
  });

  it('exports CSV with quoting', () => {
    const csv = recordsToCsv([record({ injuries: [{ injury: 'cut', body_part: 'finger, left', red_flags: [], supplies: ['wipes'] }] })]);
    const [header, row] = csv.split('\n');
    expect(header.split(',')[0]).toBe('started');
    expect(row).toContain('"finger, left"');
    expect(row).toContain(',yes,');
  });
});

const makeProps = (overrides: Partial<CareViewProps> = {}): CareViewProps => ({
  connectionStatus: 'connected',
  connectionError: null,
  onConnect: jest.fn(),
  care: initialCareState,
  careActive: false,
  otherActivity: null,
  isRobotCalibrated: true,
  settings: SETTINGS,
  voiceInstalled: true,
  records: [],
  stock: null,
  onStartCare: jest.fn(),
  onStopCare: jest.fn(),
  onSay: jest.fn(),
  onHear: jest.fn(),
  onCancel: jest.fn(),
  onAcknowledgeAlert: jest.fn(),
  onRefreshLog: jest.fn(),
  onClearLog: jest.fn(),
  onSaveSettings: jest.fn(),
  onOpenBins: jest.fn(),
  ...overrides,
});

const render = async (props: CareViewProps) => {
  let tree!: ReactTestRenderer.ReactTestRenderer;
  await ReactTestRenderer.act(() => {
    tree = ReactTestRenderer.create(<CareView {...props} />);
  });
  return tree;
};

const texts = (tree: ReactTestRenderer.ReactTestRenderer) =>
  tree.root
    .findAll((n) => typeof n.type === 'string' && n.type === 'Text')
    .map((n) => [].concat(n.props.children).filter((c) => typeof c === 'string' || typeof c === 'number').join(''))
    .join(' | ');

const pressByText = async (tree: ReactTestRenderer.ReactTestRenderer, label: string) => {
  const target = tree.root.findAll(
    (n) => typeof n.props.onPress === 'function' && texts({ root: n } as any).includes(label)
  )[0];
  if (!target) throw new Error(`No button "${label}"`);
  await ReactTestRenderer.act(() => target.props.onPress());
};

describe('CareView', () => {
  it('offers to connect when offline', async () => {
    const onConnect = jest.fn();
    const tree = await render(makeProps({ connectionStatus: 'disconnected', onConnect }));
    expect(texts(tree)).toContain('Connect to Hiro');
    await pressByText(tree, 'Connect to Hiro');
    expect(onConnect).toHaveBeenCalled();
  });

  it('starts care mode', async () => {
    const onStartCare = jest.fn();
    const tree = await render(makeProps({ onStartCare }));
    expect(texts(tree)).toContain('Care mode is off');
    await pressByText(tree, 'Start care mode');
    expect(onStartCare).toHaveBeenCalled();
  });

  it('shows the live session, steps and staff controls', async () => {
    const care = run([
      { kind: 'ready', can_point: true, has_hearing: true },
      { kind: 'state', state: 'talking' },
      { kind: 'triage', injury: 'burn', body_part: 'hand', red_flags: [], supplies: ['burn cream'] },
      { kind: 'pain', pain: 9 },
      { kind: 'step', number: 1, total: 2, text: 'Cool it under water.', outcome: 'done' },
      { kind: 'step', number: 2, total: 2, text: 'Spread burn cream.', outcome: null },
      { kind: 'said', text: 'Have you done that?' },
    ]);
    const onSay = jest.fn();
    const onCancel = jest.fn();
    const tree = await render(makeProps({ care, careActive: true, onSay, onCancel }));
    const all = texts(tree);
    expect(all).toContain('Pain 9/10');
    expect(all).toContain('Cool it under water.');
    expect(all).toContain('Waiting for "done"');
    expect(all).toContain('Have you done that?');
    await pressByText(tree, 'A staff member is on the way.');
    expect(onSay).toHaveBeenCalledWith('A staff member is on the way.');
    await pressByText(tree, 'End this conversation');
    expect(onCancel).toHaveBeenCalled();
  });

  it('alerts staff on a red flag', async () => {
    const care = run([{ kind: 'ready' }, { kind: 'escalated', red_flags: ['eye'], heard: 'something in my eye' }]);
    const onAcknowledgeAlert = jest.fn();
    const tree = await render(makeProps({ care, careActive: true, onAcknowledgeAlert }));
    expect(texts(tree)).toContain('Staff needed now');
    expect(texts(tree)).toContain('Eye injury');
    await pressByText(tree, "I'm handling it");
    expect(onAcknowledgeAlert).toHaveBeenCalled();
  });

  it('saves settings and restock counts', async () => {
    const onSaveSettings = jest.fn();
    const tree = await render(makeProps({ onSaveSettings, voiceInstalled: false }));
    expect(texts(tree)).toContain('Not installed on Hiro yet');
    const confirmSwitch = tree.root.findAll((n) => n.props.accessibilityLabel === 'Check each step' && n.props.onValueChange)[0];
    await ReactTestRenderer.act(() => confirmSwitch.props.onValueChange(false));
    expect(onSaveSettings).toHaveBeenCalledWith({ confirm_steps: false });

    const input = tree.root.findAll((n) => n.props.accessibilityLabel === 'How many gauze are in the bin now' && n.props.onChangeText)[0];
    await ReactTestRenderer.act(() => input.props.onChangeText('12'));
    const save = tree.root.findAll((n) => n.props.accessibilityLabel === 'Save restock count for gauze' && n.props.onPress)[0];
    await ReactTestRenderer.act(() => save.props.onPress());
    const arg = onSaveSettings.mock.calls[1][0];
    expect(arg.stock.gauze.count).toBe(12);
  });

  it('lists the care log with metrics', async () => {
    const tree = await render(makeProps({ records: [record(), record({ escalated: true, outcome: 'escalated' })] }));
    const all = texts(tree);
    expect(all).toContain('Interactions');
    expect(all).toContain('cut · finger');
  });
});
