export type ActivityType = 'core' | 'plan' | 'custom' | 'demo' | 'script' | 'zhennan';

export type ActivityCategory =
  | 'all'
  | 'core'
  | 'learning'
  | 'social'
  | 'scripted'
  | 'autonomous'
  | 'plan'
  | 'custom'
  | 'utility';

export interface ScriptItem {
  name: string;
  type: ActivityType;
  category?: ActivityCategory;
  displayName: string;
  description?: string;
  icon?: string;
  badge?: string;
  module?: string;
}

export interface LogEntry {
  id: string;
  timestamp: string;
  text: string;
  type: 'info' | 'success' | 'error' | 'output' | 'raw';
}

export interface IssuedToken {
  username: string;
  token: string;
  expiration: string;
  generationCount: number;
  createdAt: string;
}

export type UserRole = 'admin' | 'user' | null;

export type ActiveTab = 'console' | 'activities' | 'calibration' | 'bins' | 'planner' | 'interaction' | 'manager';

// Hiro first-aid supply bins: 3 per side, from the ROBOT's point of view.
// Position 1 is the bin closest to the front edge of the base.
export type BinId = 'left_1' | 'left_2' | 'left_3' | 'right_1' | 'right_2' | 'right_3';

export const BIN_IDS: BinId[] = ['left_1', 'left_2', 'left_3', 'right_1', 'right_2', 'right_3'];

// Normalized joint values in [-0.95, 0.95], mapped onto the robot's own motor calibration.
export type BinPose = Partial<Record<'left_shoulder' | 'left_elbow' | 'right_shoulder' | 'right_elbow' | 'neck', number>>;

export interface BinEntry {
  side: 'left' | 'right';
  position: number;
  supply: string;
  calibrated: boolean;
  calibrated_at?: string;
  pose: BinPose;
}

export type BinPoseMap = Record<BinId, BinEntry>;

// Each bin's LED on the Orange Pi 5 Pro 40-pin header (see gigi.firstaid.leds).
export interface BinLed {
  pin: number; // physical header pin
  gpio: string; // Rockchip name, e.g. GPIO1_A4
  chip: string; // gpiochip device
  line: number; // line offset on that chip
  supply: string;
}

export type BinLedMap = Record<BinId, BinLed>;

export type MotorJointName =
  | 'neck'
  | 'torso'
  | 'left_shoulder'
  | 'right_shoulder'
  | 'left_elbow'
  | 'right_elbow';

export interface MotorJointConfig {
  channel: number;
  min: number;
  max: number;
  center: number;
  calibrated: boolean;
  direction?: string;
}

export type MotorCalibrationMap = Record<MotorJointName, MotorJointConfig>;

export interface CalibrationStatusInfo {
  calibrated: boolean;
  reason?: string;
  local_file_exists?: boolean;
  active_path?: string | null;
  calibrated_at?: string | null;
}

export interface ChannelScanRecord {
  channel: number;
  active: boolean;
  max_diff: number;
  mean_diff: number;
  dx: number;
  dy: number;
  score: number;
  suggested_joint?: MotorJointName | null;
}

export interface ArmPairInfo {
  side: 'left' | 'right';
  shoulder: number;
  elbow: number;
  side_source?: string;
}

export interface ChannelScanResult {
  active_channels: number[];
  channels: ChannelScanRecord[];
  suggested_assignments: Partial<Record<MotorJointName, number>>;
  arm_pairs?: ArmPairInfo[];
  message?: string;
}

export type TransportMode = 'serial' | 'bluetooth' | 'websocket';

export type ConnectionStatus = 'disconnected' | 'connecting' | 'connected' | 'error';

export interface PlanSubStep {
  facial?: string;
  text?: string;
  image_filename?: string;
  image_path?: string;
  image_url?: string;
  movement?: string;
}

export interface PlanStep {
  title?: string;
  text?: string;
  question?: string;
  options?: string[];
  image_prompt?: string;
  image_filename?: string;
  image_path?: string;
  image_url?: string;
  sub_steps?: PlanSubStep[];
}

export interface ActivityPlan {
  activity_title: string;
  target_audience: string;
  approximate_duration: string;
  number_of_students: string;
  steps: PlanStep[];
}

export interface CustomInteraction {
  interaction_title: string;
  target_audience?: string;
  description?: string;
  scenes: any[];
}

export interface WifiStatus {
  connected: boolean;
  ssid: string;
  ip: string;
  hostname?: string;
  hotspot_active?: boolean;
  hotspot_ssid?: string;
  hotspot_ip?: string;
  hotspot_password?: string;
  ssh_command?: string;
}

export interface WifiNetwork {
  ssid: string;
  signal: number;
  security: string;
}

export interface BtSshStatus {
  enabled: boolean;
  channel?: number;
  active_sessions?: number;
  bt_name?: string;
  bt_mac?: string;
  ssh_command?: string;
  shell_cwd?: string;
  shell_prompt?: string;
  shell_running?: boolean;
}

export interface BtShellEntry {
  id: string;
  prompt: string;
  command: string;
  output: string;
  returncode?: number | null;
  running?: boolean;
  error?: string;
  timestamp: string;
}
