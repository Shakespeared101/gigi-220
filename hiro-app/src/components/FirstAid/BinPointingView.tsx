import React, { useEffect, useState } from 'react';
import { View, Text, TouchableOpacity, ScrollView, Switch } from 'react-native';
import { styles } from '../../styles/theme';
import { BIN_IDS, BinId, BinLedMap, BinPose, BinPoseMap, ConnectionStatus } from '../../types';

export interface BinPointingViewProps {
  connectionStatus: ConnectionStatus;
  isRobotCalibrated: boolean | null;
  binPoses: BinPoseMap | null;
  binBusy: string | null;
  /** Last bin command error, or a note that the robot never replied. */
  binError?: string | null;
  onFetchBins: () => void;
  onPreviewPose: (bin: BinId, pose: BinPose) => void;
  onSavePose: (bin: BinId, pose: BinPose) => void;
  onPointAtBin: (bin: BinId) => void;
  onHomeArms: () => void;
  onReleaseMotors: () => void;
  /** Bin -> LED header pin, from the robot. */
  binLeds?: BinLedMap | null;
  /** Blink one bin's LED, or (no bin) light each in turn. */
  onTestLed?: (bin?: BinId) => void;
}

const POSE_LIMIT = 0.95;
const STEPS = [-0.1, -0.02, 0.02, 0.1];

const JOINTS_FOR_SIDE: Record<'left' | 'right', { key: keyof BinPose; label: string }[]> = {
  left: [
    { key: 'left_shoulder', label: 'Left shoulder' },
    { key: 'left_elbow', label: 'Left elbow' },
    { key: 'neck', label: 'Neck (look at bin)' },
  ],
  right: [
    { key: 'right_shoulder', label: 'Right shoulder' },
    { key: 'right_elbow', label: 'Right elbow' },
    { key: 'neck', label: 'Neck (look at bin)' },
  ],
};

const clamp = (v: number) => Math.round(Math.max(-POSE_LIMIT, Math.min(POSE_LIMIT, v)) * 100) / 100;

const sideOf = (bin: BinId): 'left' | 'right' => (bin.startsWith('left') ? 'left' : 'right');

const posesEqual = (a: BinPose, b: BinPose) =>
  (Object.keys({ ...a, ...b }) as (keyof BinPose)[]).every((k) => (a[k] ?? 0) === (b[k] ?? 0));

const smallButton = (bg: string, border: string) => ({
  backgroundColor: bg,
  borderWidth: 1,
  borderColor: border,
  paddingHorizontal: 12,
  paddingVertical: 8,
  borderRadius: 10,
});

export const BinPointingView: React.FC<BinPointingViewProps> = ({
  connectionStatus,
  isRobotCalibrated,
  binPoses,
  binBusy,
  binError = null,
  onFetchBins,
  onPreviewPose,
  onSavePose,
  onPointAtBin,
  onHomeArms,
  binLeds = null,
  onTestLed,
  onReleaseMotors,
}) => {
  const [selectedBin, setSelectedBin] = useState<BinId>('left_1');
  const [draft, setDraft] = useState<BinPose>({});
  const [livePreview, setLivePreview] = useState<boolean>(true);

  const savedPose: BinPose = binPoses?.[selectedBin]?.pose ?? {};

  // Load the saved pose whenever the selected bin (or the robot's data) changes.
  useEffect(() => {
    setDraft({ ...savedPose });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [selectedBin, binPoses]);

  if (connectionStatus !== 'connected') {
    return (
      <ScrollView style={styles.scrollView} contentContainerStyle={styles.scrollContent}>
        <View style={styles.card}>
          <View style={[styles.cardHeaderAccent, { backgroundColor: '#E11D48' }]} />
          <Text accessibilityRole="header" aria-level={2} style={styles.cardSectionTitle}>
            🩹 Bin Pointing Calibration
          </Text>
          <View style={styles.emptyContainer}>
            <Text style={{ fontSize: 28, marginBottom: 12, textAlign: 'center' }}>🔌</Text>
            <Text style={styles.emptyText}>Hiro is Offline</Text>
            <Text style={[styles.emptySubText, { textAlign: 'center', marginTop: 4 }]}>
              Connect to Hiro in the "Chat & Manual Control" tab first, then come back to teach it where each supply bin is.
            </Text>
          </View>
        </View>
      </ScrollView>
    );
  }

  const side = sideOf(selectedBin);
  const entry = binPoses?.[selectedBin];
  const hasUnsaved = !posesEqual(draft, savedPose);
  const calibratedCount = binPoses ? BIN_IDS.filter((b) => binPoses[b]?.calibrated).length : 0;
  const locked = isRobotCalibrated === false;

  const updateJoint = (key: keyof BinPose, value: number) => {
    const next = { ...draft, [key]: clamp(value) };
    setDraft(next);
    if (livePreview && !locked) {
      onPreviewPose(selectedBin, next);
    }
  };

  const renderBinTile = (bin: BinId) => {
    const b = binPoses?.[bin];
    const selected = bin === selectedBin;
    return (
      <TouchableOpacity
        key={bin}
        onPress={() => setSelectedBin(bin)}
        activeOpacity={0.8}
        accessibilityRole="button"
        accessibilityState={{ selected }}
        accessibilityLabel={`Bin ${bin.replace('_', ' ')}: ${b?.supply ?? ''}, ${b?.calibrated ? 'calibrated' : 'not calibrated'}`}
        style={{
          padding: 10,
          marginBottom: 8,
          borderRadius: 12,
          borderWidth: selected ? 2 : 1,
          borderColor: selected ? '#E11D48' : '#E2E8F0',
          backgroundColor: selected ? '#FFF1F2' : '#FFFFFF',
          minWidth: 120,
        }}
      >
        <Text style={{ fontSize: 13, fontWeight: '800', color: '#1E293B', textTransform: 'capitalize' }}>
          {b?.supply ?? bin}
        </Text>
        <Text style={{ fontSize: 11, color: '#64748B', marginTop: 2 }}>
          {bin.replace('_', ' #')} • {b?.calibrated ? '✅ saved' : '⚪ not set'}
        </Text>
      </TouchableOpacity>
    );
  };

  // Front view, as a person faces Hiro: the robot's RIGHT bins appear on the viewer's left.
  const viewerLeftColumn: BinId[] = ['right_3', 'right_2', 'right_1'];
  const viewerRightColumn: BinId[] = ['left_3', 'left_2', 'left_1'];

  return (
    <ScrollView style={styles.scrollView} contentContainerStyle={styles.scrollContent} showsVerticalScrollIndicator={false}>
      {/* Header */}
      <View style={styles.card}>
        <View style={[styles.cardHeaderAccent, { backgroundColor: '#E11D48' }]} />
        <View style={{ flexDirection: 'row', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: 10 }}>
          <View style={{ flex: 1, minWidth: 220 }}>
            <Text accessibilityRole="header" aria-level={2} style={[styles.cardSectionTitle, { marginBottom: 4 }]}>
              🩹 Bin Pointing Calibration
            </Text>
            <Text style={{ fontSize: 12, color: '#64748B', lineHeight: 17 }}>
              Teach Hiro where each supply bin is. The robot's left arm points at its left bins and its right arm at its right bins. Poses build on the robot's existing motor calibration.
            </Text>
          </View>
          <View style={{ flexDirection: 'row', gap: 8, flexWrap: 'wrap' }}>
            <TouchableOpacity onPress={onFetchBins} style={smallButton('#F1F5F9', '#CBD5E1')} accessibilityRole="button">
              <Text style={{ fontSize: 12, fontWeight: '700', color: '#334155' }}>🔄 Reload from Robot</Text>
            </TouchableOpacity>
            <TouchableOpacity onPress={onHomeArms} disabled={locked} style={smallButton('#EFF6FF', '#93C5FD')} accessibilityRole="button">
              <Text style={{ fontSize: 12, fontWeight: '700', color: '#1D4ED8' }}>🏠 Home Arms</Text>
            </TouchableOpacity>
            <TouchableOpacity onPress={onReleaseMotors} style={smallButton('#FFEBEF', '#FFCCD6')} accessibilityRole="button">
              <Text style={{ fontSize: 12, fontWeight: '800', color: '#DE350B' }}>🛑 Release Motors</Text>
            </TouchableOpacity>
          </View>
        </View>

        <View
          style={{
            marginTop: 14,
            padding: 12,
            borderRadius: 12,
            backgroundColor: locked ? '#FFF4E5' : '#F8FAFC',
            borderWidth: 1,
            borderColor: locked ? '#FFD8B3' : '#E2E8F0',
          }}
        >
          <Text style={{ fontSize: 13, fontWeight: '800', color: locked ? '#D97706' : '#0F172A' }}>
            {locked
              ? '⚠️ Robot motors are uncalibrated: movement is locked. Run Motor Calibration first.'
              : binPoses
              ? `${calibratedCount} of 6 bins saved`
              : 'Loading bin poses from Hiro…'}
          </Text>
          {binBusy ? <Text style={{ fontSize: 11, color: '#475569', marginTop: 2 }}>⏳ {binBusy}</Text> : null}
          {binError ? (
            <Text accessibilityRole="alert" style={{ fontSize: 12, fontWeight: '700', color: '#B91C1C', marginTop: 6, lineHeight: 17 }}>
              ⚠️ {binError}
            </Text>
          ) : null}
          {!binPoses && !binError ? (
            <Text style={{ fontSize: 11, color: '#475569', marginTop: 2 }}>
              No reply? The robot may be running older software without bin pointing. Sync the latest gigi-220 code to it.
            </Text>
          ) : null}
        </View>
      </View>

      {/* Bin map */}
      <View style={styles.card}>
        <Text accessibilityRole="header" aria-level={3} style={[styles.cardSectionTitle, { marginBottom: 2 }]}>
          Pick a bin
        </Text>
        <Text style={{ fontSize: 11, color: '#64748B', marginBottom: 10 }}>
          Front view, as you face Hiro. #1 is the bin closest to the front edge.
        </Text>
        <View style={{ flexDirection: 'row', justifyContent: 'space-between', alignItems: 'center', gap: 10 }}>
          <View style={{ flex: 1 }}>
            <Text style={{ fontSize: 11, fontWeight: '700', color: '#475569', marginBottom: 6 }}>Robot's RIGHT arm</Text>
            {viewerLeftColumn.map(renderBinTile)}
          </View>
          <View style={{ alignItems: 'center', paddingHorizontal: 6 }}>
            <Text style={{ fontSize: 40 }}>🤖</Text>
            <Text style={{ fontSize: 11, fontWeight: '800', color: '#E11D48' }}>HIRO</Text>
          </View>
          <View style={{ flex: 1 }}>
            <Text style={{ fontSize: 11, fontWeight: '700', color: '#475569', marginBottom: 6, textAlign: 'right' }}>
              Robot's LEFT arm
            </Text>
            {viewerRightColumn.map(renderBinTile)}
          </View>
        </View>
      </View>

      {/* Pose editor */}
      <View style={styles.card}>
        <View style={{ flexDirection: 'row', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: 8 }}>
          <Text accessibilityRole="header" aria-level={3} style={[styles.cardSectionTitle, { marginBottom: 0, textTransform: 'capitalize' }]}>
            {entry?.supply ?? selectedBin} • {side} arm
          </Text>
          <View style={{ flexDirection: 'row', alignItems: 'center', gap: 6 }}>
            <Text style={{ fontSize: 12, color: '#334155' }}>Move robot live</Text>
            <Switch value={livePreview} onValueChange={setLivePreview} accessibilityLabel="Move robot live while adjusting" />
          </View>
        </View>
        <Text style={{ fontSize: 11, color: '#64748B', marginTop: 4, marginBottom: 12 }}>
          {binLeds?.[selectedBin] ? `💡 LED on header pin ${binLeds[selectedBin].pin} (${binLeds[selectedBin].gpio}). ` : ''}
          Nudge each joint until the hand points squarely at the bin, then save. Values run from -0.95 to 0.95 around each joint's calibrated center.
          {entry?.calibrated_at ? ` Last saved ${entry.calibrated_at}.` : ''}
        </Text>

        {JOINTS_FOR_SIDE[side].map(({ key, label }) => {
          const value = draft[key] ?? 0;
          const pct = ((value + POSE_LIMIT) / (2 * POSE_LIMIT)) * 100;
          return (
            <View key={key} style={{ marginBottom: 14 }}>
              <View style={{ flexDirection: 'row', justifyContent: 'space-between', marginBottom: 6 }}>
                <Text style={{ fontSize: 13, fontWeight: '700', color: '#1E293B' }}>{label}</Text>
                <Text style={{ fontSize: 13, fontWeight: '800', color: '#E11D48' }}>{value.toFixed(2)}</Text>
              </View>
              <View style={{ height: 8, borderRadius: 4, backgroundColor: '#E2E8F0', marginBottom: 8 }}>
                <View style={{ position: 'absolute', left: '50%', top: -2, width: 2, height: 12, backgroundColor: '#94A3B8' }} />
                <View
                  style={{
                    position: 'absolute',
                    left: `${pct}%`,
                    top: -3,
                    width: 14,
                    height: 14,
                    marginLeft: -7,
                    borderRadius: 7,
                    backgroundColor: '#E11D48',
                  }}
                />
              </View>
              <View style={{ flexDirection: 'row', gap: 6, flexWrap: 'wrap' }}>
                {STEPS.map((step) => (
                  <TouchableOpacity
                    key={step}
                    onPress={() => updateJoint(key, value + step)}
                    disabled={locked}
                    style={smallButton('#F8FAFC', '#CBD5E1')}
                    accessibilityRole="button"
                    accessibilityLabel={`${label} ${step > 0 ? 'plus' : 'minus'} ${Math.abs(step)}`}
                  >
                    <Text style={{ fontSize: 12, fontWeight: '700', color: '#334155' }}>
                      {step > 0 ? '+' : '−'}
                      {Math.abs(step).toFixed(2)}
                    </Text>
                  </TouchableOpacity>
                ))}
                <TouchableOpacity
                  onPress={() => updateJoint(key, 0)}
                  disabled={locked}
                  style={smallButton('#F8FAFC', '#CBD5E1')}
                  accessibilityRole="button"
                  accessibilityLabel={`${label} to center`}
                >
                  <Text style={{ fontSize: 12, fontWeight: '700', color: '#334155' }}>Center</Text>
                </TouchableOpacity>
              </View>
            </View>
          );
        })}

        <View style={{ flexDirection: 'row', gap: 8, flexWrap: 'wrap', marginTop: 4 }}>
          {!livePreview ? (
            <TouchableOpacity
              onPress={() => onPreviewPose(selectedBin, draft)}
              disabled={locked}
              style={smallButton('#EFF6FF', '#93C5FD')}
              accessibilityRole="button"
            >
              <Text style={{ fontSize: 13, fontWeight: '700', color: '#1D4ED8' }}>👀 Preview on Robot</Text>
            </TouchableOpacity>
          ) : null}
          <TouchableOpacity
            onPress={() => onSavePose(selectedBin, draft)}
            disabled={locked}
            style={smallButton('#E11D48', '#BE123C')}
            accessibilityRole="button"
          >
            <Text style={{ fontSize: 13, fontWeight: '800', color: '#FFFFFF' }}>
              💾 Save pose for {entry?.supply ?? selectedBin}
              {hasUnsaved ? ' *' : ''}
            </Text>
          </TouchableOpacity>
          <TouchableOpacity
            onPress={() => onPointAtBin(selectedBin)}
            disabled={locked || hasUnsaved}
            style={[smallButton('#ECFDF5', '#6EE7B7'), hasUnsaved ? { opacity: 0.5 } : null]}
            accessibilityRole="button"
            accessibilityHint="Points at the saved pose, holds two seconds, then returns home"
          >
            <Text style={{ fontSize: 13, fontWeight: '700', color: '#047857' }}>👉 Test saved pose</Text>
          </TouchableOpacity>
          <TouchableOpacity
            onPress={() => {
              setDraft({ ...savedPose });
              if (livePreview && !locked) {
                onPreviewPose(selectedBin, savedPose);
              }
            }}
            disabled={!hasUnsaved}
            style={[smallButton('#F1F5F9', '#CBD5E1'), !hasUnsaved ? { opacity: 0.5 } : null]}
            accessibilityRole="button"
          >
            <Text style={{ fontSize: 13, fontWeight: '700', color: '#334155' }}>↩️ Revert</Text>
          </TouchableOpacity>
        </View>
        {hasUnsaved ? (
          <Text style={{ fontSize: 11, color: '#B45309', marginTop: 8 }}>Unsaved changes. Save before testing the pose.</Text>
        ) : null}
      </View>

      {/* Test all */}
      {binLeds ? (
        <View style={styles.card}>
          <Text accessibilityRole="header" aria-level={3} style={[styles.cardSectionTitle, { marginBottom: 4 }]}>
            💡 Bin LEDs
          </Text>
          <Text style={{ fontSize: 11, color: '#64748B', marginBottom: 10 }}>
            One LED per bin on the Orange Pi's 40-pin header: header pin → 330 Ω resistor → LED long leg; LED short leg → any
            GND pin (6, 9, 14, 20, 25, 30, 34, 39). Hiro lights a bin while pointing at it.
          </Text>
          {BIN_IDS.map((bin) => {
            const led = binLeds[bin];
            if (!led) return null;
            return (
              <View
                key={bin}
                style={{ flexDirection: 'row', alignItems: 'center', paddingVertical: 6, borderBottomWidth: 1, borderBottomColor: '#F1F5F9' }}
                accessible
                accessibilityLabel={`${led.supply}: header pin ${led.pin}, ${led.gpio}, ${led.chip} line ${led.line}`}
              >
                <Text style={{ flex: 1, fontSize: 13, fontWeight: '700', color: '#1E293B', textTransform: 'capitalize' }}>
                  {binPoses?.[bin]?.supply ?? led.supply}
                  <Text style={{ fontWeight: '400', color: '#64748B' }}>  {bin.replace('_', ' #')}</Text>
                </Text>
                <Text style={{ width: 64, fontSize: 13, fontWeight: '800', color: '#1E293B' }}>Pin {led.pin}</Text>
                <Text style={{ width: 150, fontSize: 12, color: '#64748B' }}>
                  {led.gpio} · {led.chip}:{led.line}
                </Text>
                {onTestLed ? (
                  <TouchableOpacity
                    onPress={() => onTestLed(bin)}
                    style={smallButton('#FFFBEB', '#FCD34D')}
                    accessibilityRole="button"
                    accessibilityLabel={`Blink the ${led.supply} LED`}
                  >
                    <Text style={{ fontSize: 12, fontWeight: '700', color: '#92400E' }}>Blink</Text>
                  </TouchableOpacity>
                ) : null}
              </View>
            );
          })}
          {onTestLed ? (
            <TouchableOpacity
              onPress={() => onTestLed()}
              style={[smallButton('#FFFBEB', '#FCD34D'), { alignSelf: 'flex-start', marginTop: 10 }]}
              accessibilityRole="button"
            >
              <Text style={{ fontSize: 13, fontWeight: '700', color: '#92400E' }}>💡 Light each bin in turn</Text>
            </TouchableOpacity>
          ) : null}
        </View>
      ) : null}

      <View style={styles.card}>
        <Text accessibilityRole="header" aria-level={3} style={[styles.cardSectionTitle, { marginBottom: 4 }]}>
          Demo run
        </Text>
        <Text style={{ fontSize: 11, color: '#64748B', marginBottom: 10 }}>
          Points at every saved bin in turn (2 seconds each), the way Hiro will during first aid.
        </Text>
        <TouchableOpacity
          onPress={() => BIN_IDS.filter((b) => binPoses?.[b]?.calibrated).forEach((b) => onPointAtBin(b))}
          disabled={locked || calibratedCount === 0}
          style={[smallButton('#ECFDF5', '#6EE7B7'), calibratedCount === 0 ? { opacity: 0.5 } : null, { alignSelf: 'flex-start' }]}
          accessibilityRole="button"
        >
          <Text style={{ fontSize: 13, fontWeight: '700', color: '#047857' }}>▶️ Point at all {calibratedCount} saved bins</Text>
        </TouchableOpacity>
      </View>
    </ScrollView>
  );
};
