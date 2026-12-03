/**
 * @format
 */

import React from 'react';
import ReactTestRenderer from 'react-test-renderer';
import { BinPointingView, BinPointingViewProps } from '../src/components/FirstAid/BinPointingView';
import { BinPoseMap } from '../src/types';

const POSES: BinPoseMap = {
  left_1: { side: 'left', position: 1, supply: 'wipes', calibrated: true, pose: { left_shoulder: 0.5, left_elbow: 0.1, neck: 0.3 } },
  left_2: { side: 'left', position: 2, supply: 'gauze', calibrated: false, pose: { left_shoulder: 0, left_elbow: 0, neck: 0 } },
  left_3: { side: 'left', position: 3, supply: 'bandages', calibrated: false, pose: { left_shoulder: 0, left_elbow: 0, neck: 0 } },
  right_1: { side: 'right', position: 1, supply: 'burn cream', calibrated: true, pose: { right_shoulder: -0.4, right_elbow: 0, neck: -0.3 } },
  right_2: { side: 'right', position: 2, supply: 'ice packs', calibrated: false, pose: { right_shoulder: 0, right_elbow: 0, neck: 0 } },
  right_3: { side: 'right', position: 3, supply: 'gloves', calibrated: false, pose: { right_shoulder: 0, right_elbow: 0, neck: 0 } },
};

const makeProps = (overrides: Partial<BinPointingViewProps> = {}): BinPointingViewProps => ({
  connectionStatus: 'connected',
  isRobotCalibrated: true,
  binPoses: POSES,
  binBusy: null,
  onFetchBins: jest.fn(),
  onPreviewPose: jest.fn(),
  onSavePose: jest.fn(),
  onPointAtBin: jest.fn(),
  onHomeArms: jest.fn(),
  onReleaseMotors: jest.fn(),
  ...overrides,
});

const render = async (props: BinPointingViewProps) => {
  let tree!: ReactTestRenderer.ReactTestRenderer;
  await ReactTestRenderer.act(() => {
    tree = ReactTestRenderer.create(<BinPointingView {...props} />);
  });
  return tree;
};

const press = async (tree: ReactTestRenderer.ReactTestRenderer, label: string) => {
  const node = tree.root.find((n) => n.props.accessibilityLabel === label && typeof n.props.onPress === 'function');
  await ReactTestRenderer.act(() => node.props.onPress());
};

const pressText = async (tree: ReactTestRenderer.ReactTestRenderer, text: RegExp) => {
  const node = tree.root.find(
    (n) =>
      typeof n.props.onPress === 'function' &&
      n.findAll((c) => typeof c.props.children !== 'undefined' && text.test([c.props.children].flat().join(''))).length > 0,
  );
  await ReactTestRenderer.act(() => node.props.onPress());
};

test('shows an offline message when not connected', async () => {
  const tree = await render(makeProps({ connectionStatus: 'disconnected' }));
  expect(JSON.stringify(tree.toJSON())).toContain('Hiro is Offline');
});

test('lists all six bins with their supplies', async () => {
  const tree = await render(makeProps());
  const json = JSON.stringify(tree.toJSON());
  ['wipes', 'gauze', 'bandages', 'burn cream', 'ice packs', 'gloves'].forEach((s) => expect(json).toContain(s));
  expect(json).toContain('2 of 6 bins saved');
});

test('jogging a joint previews the new pose live on the robot', async () => {
  const props = makeProps();
  const tree = await render(props);
  await press(tree, 'Left shoulder plus 0.1');
  expect(props.onPreviewPose).toHaveBeenLastCalledWith('left_1', { left_shoulder: 0.6, left_elbow: 0.1, neck: 0.3 });
});

test('selecting a right bin edits the right arm and saves it', async () => {
  const props = makeProps();
  const tree = await render(props);
  await press(tree, 'Bin right 2: ice packs, not calibrated');
  await press(tree, 'Right shoulder minus 0.02');
  await pressText(tree, /Save pose for ice packs/);
  expect(props.onSavePose).toHaveBeenCalledWith('right_2', { right_shoulder: -0.02, right_elbow: 0, neck: 0 });
});

test('jog values are clamped to the safe range', async () => {
  const props = makeProps();
  const tree = await render(props);
  for (let i = 0; i < 12; i++) {
    await press(tree, 'Left shoulder plus 0.1');
  }
  expect(props.onPreviewPose).toHaveBeenLastCalledWith('left_1', expect.objectContaining({ left_shoulder: 0.95 }));
});

test('demo run points at every saved bin in order', async () => {
  const props = makeProps();
  const tree = await render(props);
  await pressText(tree, /Point at all 2 saved bins/);
  expect((props.onPointAtBin as jest.Mock).mock.calls).toEqual([['left_1'], ['right_1']]);
});

test('does not move the robot while motors are uncalibrated', async () => {
  const props = makeProps({ isRobotCalibrated: false });
  const tree = await render(props);
  expect(JSON.stringify(tree.toJSON())).toContain('uncalibrated');
  const jog = tree.root.find((n) => n.props.accessibilityLabel === 'Left shoulder plus 0.1' && typeof n.props.onPress === 'function');
  expect(jog.props.disabled).toBe(true);
});

test('shows the robot error in the tab so failed moves are not silent', async () => {
  const tree = await render(makeProps({ binError: 'Hiro\'s robot software doesn\'t know "bin_move".' }));
  const json = JSON.stringify(tree.toJSON());
  expect(json).toContain('doesn\'t know');
  expect(json).not.toContain('No reply?');
});

describe('BinPointingView LEDs', () => {
  const LEDS = {
    left_1: { pin: 29, gpio: 'GPIO1_A4', chip: 'gpiochip1', line: 4, supply: 'wipes' },
    left_2: { pin: 31, gpio: 'GPIO1_A6', chip: 'gpiochip1', line: 6, supply: 'gauze' },
    left_3: { pin: 22, gpio: 'GPIO1_B0', chip: 'gpiochip1', line: 8, supply: 'bandages' },
    right_1: { pin: 35, gpio: 'GPIO4_A7', chip: 'gpiochip4', line: 7, supply: 'burn cream' },
    right_2: { pin: 37, gpio: 'GPIO4_A6', chip: 'gpiochip4', line: 6, supply: 'ice packs' },
    right_3: { pin: 40, gpio: 'GPIO4_A5', chip: 'gpiochip4', line: 5, supply: 'gloves' },
  };

  it('lists each bin LED pin and blinks one', async () => {
    const onTestLed = jest.fn();
    const tree = await render(makeProps({ binLeds: LEDS as any, onTestLed }));
    const rows = tree.root.findAll((n) => typeof n.props.accessibilityLabel === 'string' && n.props.accessibilityLabel.startsWith('gauze: header pin'));
    expect(rows[0].props.accessibilityLabel).toBe('gauze: header pin 31, GPIO1_A6, gpiochip1 line 6');
    const blink = tree.root.findAll((n) => n.props.accessibilityLabel === 'Blink the gauze LED' && n.props.onPress)[0];
    await ReactTestRenderer.act(() => blink.props.onPress());
    expect(onTestLed).toHaveBeenCalledWith('left_2');
  });
});
