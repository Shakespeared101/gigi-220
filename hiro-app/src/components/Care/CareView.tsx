import React, { useMemo, useState } from 'react';
import { View, Text, TouchableOpacity, ScrollView, TextInput, Switch, Platform } from 'react-native';
import { styles } from '../../styles/theme';
import { ConnectionStatus } from '../../types';
import {
  CareRecord,
  CareState,
  HiroSettings,
  OUTCOME_LABELS,
  PHASE_LABELS,
  StockEntry,
  SUPPLIES,
  computeMetrics,
  recordsToCsv,
  redFlagLabel,
} from './careState';

export interface CareViewProps {
  connectionStatus: ConnectionStatus;
  connectionError: string | null;
  onConnect: () => void;
  care: CareState;
  careActive: boolean;
  otherActivity: string | null;
  isRobotCalibrated: boolean | null;
  settings: HiroSettings | null;
  voiceInstalled: boolean | null;
  records: CareRecord[];
  stock: Record<string, StockEntry> | null;
  onStartCare: () => void;
  onStopCare: () => void;
  onSay: (text: string) => void;
  onHear: (text: string) => void;
  onCancel: () => void;
  onAcknowledgeAlert: () => void;
  onRefreshLog: () => void;
  onClearLog: () => void;
  onSaveSettings: (update: Partial<HiroSettings>) => void;
  onOpenBins: () => void;
}

const RED = '#E11D48';
const INK = '#1E293B';
const MUTED = '#64748B';

const STAFF_PHRASES = [
  'A staff member is on the way.',
  'Please sit down and stay calm.',
  'You are doing great.',
  'Please wait here with me.',
];

// Typed as if the person said them: for noisy rooms, people who can't speak
// easily, and demos.
const DEMO_LINES = [
  { label: '"Hiro, help"', text: 'Hiro help' },
  { label: 'Cut finger', text: 'I cut my finger on the box cutter' },
  { label: 'Soldering burn', text: 'I burned my hand on the soldering iron' },
  { label: 'Bumped knee', text: 'I bumped my knee on the table' },
  { label: 'Where are gloves?', text: 'Hiro where are the gloves' },
  { label: '"Done"', text: 'done' },
  { label: '"Not yet"', text: 'not yet' },
  { label: '"Repeat"', text: 'repeat' },
  { label: 'Pain 3', text: 'three' },
  { label: '"Yes, satisfied"', text: 'yes I am satisfied' },
  { label: '🚨 Won\'t stop bleeding', text: "it won't stop bleeding" },
];

const pill = (bg: string, border: string) => ({
  backgroundColor: bg,
  borderWidth: 1,
  borderColor: border,
  paddingHorizontal: 12,
  paddingVertical: 8,
  borderRadius: 999,
  marginRight: 8,
  marginBottom: 8,
});

const button = (bg: string, fg = '#FFFFFF', disabled = false) => ({
  container: {
    backgroundColor: disabled ? '#CBD5E1' : bg,
    paddingHorizontal: 16,
    paddingVertical: 12,
    borderRadius: 12,
    alignItems: 'center' as const,
    justifyContent: 'center' as const,
  },
  text: { color: fg, fontWeight: '800' as const, fontSize: 14 },
});

const fmtPercent = (v: number | null) => (v === null ? '–' : `${Math.round(v * 100)}%`);
const fmtSeconds = (v: number | null) => (v === null ? '–' : `${v.toFixed(1)} s`);
const fmtTime = (unix: number) =>
  new Date(unix * 1000).toLocaleString(undefined, { month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit' });

/** Hiro's face in miniature: two eyes joined by a line. Eyes "listen" by turning blue. */
const MiniFace: React.FC<{ active: boolean; listening: boolean; alert: boolean }> = ({ active, listening, alert }) => {
  const ink = !active ? '#CBD5E1' : alert ? RED : listening ? '#2563EB' : '#111111';
  return (
    <View
      accessibilityElementsHidden
      importantForAccessibility="no-hide-descendants"
      style={{
        width: 112,
        height: 64,
        borderRadius: 18,
        backgroundColor: '#FFFFFF',
        borderWidth: 1.5,
        borderColor: '#E2E8F0',
        alignItems: 'center',
        justifyContent: 'center',
        marginRight: 16,
      }}
    >
      <View style={{ width: 80, height: 22, justifyContent: 'center' }}>
        <View style={{ position: 'absolute', left: 10, right: 10, height: 3, backgroundColor: ink }} />
        <View style={{ position: 'absolute', left: 0, width: 22, height: 22, borderRadius: 11, backgroundColor: ink }} />
        <View style={{ position: 'absolute', right: 0, width: 22, height: 22, borderRadius: 11, backgroundColor: ink }} />
      </View>
    </View>
  );
};

const Stat: React.FC<{ label: string; value: string; hint?: string }> = ({ label, value, hint }) => (
  <View
    style={{
      flexGrow: 1,
      flexBasis: 140,
      backgroundColor: '#F8FAFC',
      borderRadius: 14,
      borderWidth: 1,
      borderColor: '#E2E8F0',
      padding: 12,
      marginRight: 8,
      marginBottom: 8,
    }}
    accessible
    accessibilityLabel={`${label}: ${value}${hint ? `. ${hint}` : ''}`}
  >
    <Text style={{ fontSize: 22, fontWeight: '800', color: INK }}>{value}</Text>
    <Text style={{ fontSize: 12, fontWeight: '700', color: MUTED, marginTop: 2 }}>{label}</Text>
    {hint ? <Text style={{ fontSize: 11, color: '#94A3B8', marginTop: 2 }}>{hint}</Text> : null}
  </View>
);

const SettingRow: React.FC<{
  label: string;
  hint: string;
  value: boolean;
  onChange: (v: boolean) => void;
  disabled?: boolean;
}> = ({ label, hint, value, onChange, disabled }) => (
  <View style={{ flexDirection: 'row', alignItems: 'center', paddingVertical: 10, borderBottomWidth: 1, borderBottomColor: '#F1F5F9' }}>
    <View style={{ flex: 1, paddingRight: 12 }}>
      <Text style={{ fontSize: 14, fontWeight: '700', color: INK }}>{label}</Text>
      <Text style={{ fontSize: 12, color: MUTED, marginTop: 2 }}>{hint}</Text>
    </View>
    <Switch value={value} onValueChange={onChange} disabled={disabled} accessibilityLabel={label} />
  </View>
);

function downloadCsv(records: CareRecord[]) {
  const doc: any = (globalThis as any).document;
  if (Platform.OS !== 'web' || !doc) return;
  const blob = new Blob([recordsToCsv(records)], { type: 'text/csv' });
  const url = URL.createObjectURL(blob);
  const a = doc.createElement('a');
  a.href = url;
  a.download = `hiro-care-log-${new Date().toISOString().slice(0, 10)}.csv`;
  a.click();
  URL.revokeObjectURL(url);
}

export const CareView: React.FC<CareViewProps> = (props) => {
  const {
    connectionStatus, connectionError, onConnect, care, careActive, otherActivity, isRobotCalibrated,
    settings, voiceInstalled, records, stock,
  } = props;
  const [sayText, setSayText] = useState('');
  const [hearText, setHearText] = useState('');
  const [showDemo, setShowDemo] = useState(false);
  const [restockDraft, setRestockDraft] = useState<Record<string, string>>({});
  const [confirmClear, setConfirmClear] = useState(false);
  const metrics = useMemo(() => computeMetrics(records), [records]);

  if (connectionStatus !== 'connected') {
    return (
      <ScrollView style={styles.scrollView} contentContainerStyle={styles.scrollContent}>
        <View style={styles.card}>
          <View style={[styles.cardHeaderAccent, { backgroundColor: RED }]} />
          <View style={{ flexDirection: 'row', alignItems: 'center' }}>
            <MiniFace active={false} listening={false} alert={false} />
            <View style={{ flex: 1 }}>
              <Text accessibilityRole="header" aria-level={2} style={[styles.cardSectionTitle, { marginBottom: 4 }]}>
                Hiro Care
              </Text>
              <Text style={{ color: MUTED, fontSize: 14 }}>
                Connect to Hiro to watch over first-aid care, step in as staff, and see the care log.
              </Text>
            </View>
          </View>
          <TouchableOpacity
            onPress={onConnect}
            disabled={connectionStatus === 'connecting'}
            style={[button(RED, '#FFFFFF', connectionStatus === 'connecting').container, { marginTop: 18 }]}
            accessibilityRole="button"
          >
            <Text style={button(RED).text}>
              {connectionStatus === 'connecting' ? 'Connecting…' : '🔗 Connect to Hiro'}
            </Text>
          </TouchableOpacity>
          {connectionError ? (
            <Text style={{ color: RED, marginTop: 10, fontSize: 13 }} accessibilityLiveRegion="polite">
              {connectionError}
            </Text>
          ) : null}
          <Text style={{ color: '#94A3B8', marginTop: 10, fontSize: 12 }}>
            Uses Bluetooth through Chrome or Edge. Wi-Fi and other connection tools are in the "Robot & Connection" tab.
          </Text>
        </View>
      </ScrollView>
    );
  }

  const phase = careActive ? care.phase : 'off';
  const inInteraction = careActive && ['talking', 'pain', 'step', 'follow_up'].includes(care.phase);
  const doneSteps = care.steps.filter((s) => s.outcome && s.outcome !== 'unconfirmed').length;
  const totalSteps = care.steps.length ? care.steps[0].total : 0;
  const statusLine = !careActive
    ? otherActivity
      ? `Running "${otherActivity}" instead of care mode`
      : PHASE_LABELS.off
    : care.listening && phase === 'standby'
    ? 'Listening for "Hiro, help"…'
    : care.listening
    ? 'Listening for an answer…'
    : care.pointingAt
    ? `Pointing at the ${care.pointingAt.replace('_', ' ')} bin`
    : PHASE_LABELS[phase];

  const lowStock = stock ? SUPPLIES.filter((s) => stock[s]?.low) : [];

  return (
    <ScrollView style={styles.scrollView} contentContainerStyle={styles.scrollContent} showsVerticalScrollIndicator={false}>
      {/* Staff alert: a red flag needs a person now. */}
      {care.alert ? (
        <View
          accessibilityRole="alert"
          accessibilityLiveRegion="assertive"
          style={{
            backgroundColor: '#FFF1F2',
            borderWidth: 2,
            borderColor: RED,
            borderRadius: 18,
            padding: 18,
            marginBottom: 18,
          }}
        >
          <Text style={{ fontSize: 18, fontWeight: '900', color: RED }}>🚨 Staff needed now</Text>
          <Text style={{ fontSize: 15, fontWeight: '700', color: INK, marginTop: 6 }}>
            {care.alert.redFlags.map(redFlagLabel).join(', ') || 'Red flag'}
          </Text>
          {care.alert.heard ? (
            <Text style={{ fontSize: 14, color: MUTED, marginTop: 4 }}>Heard: "{care.alert.heard}"</Text>
          ) : null}
          <Text style={{ fontSize: 13, color: MUTED, marginTop: 4 }}>
            Hiro told them to call 911 or get a staff member, and is staying with them. {fmtTime(care.alert.time)}
          </Text>
          <View style={{ flexDirection: 'row', flexWrap: 'wrap', marginTop: 12 }}>
            <TouchableOpacity
              onPress={() => props.onSay('A staff member is on the way. Stay calm.')}
              style={[button(RED).container, { marginRight: 8, marginBottom: 8 }]}
              accessibilityRole="button"
            >
              <Text style={button(RED).text}>📣 Tell them help is coming</Text>
            </TouchableOpacity>
            <TouchableOpacity
              onPress={props.onAcknowledgeAlert}
              style={[button('#FFFFFF', RED).container, { borderWidth: 1.5, borderColor: RED, marginBottom: 8 }]}
              accessibilityRole="button"
            >
              <Text style={button('#FFFFFF', RED).text}>I'm handling it</Text>
            </TouchableOpacity>
          </View>
        </View>
      ) : null}

      {/* Care mode */}
      <View style={styles.card}>
        <View style={[styles.cardHeaderAccent, { backgroundColor: RED }]} />
        <View style={{ flexDirection: 'row', alignItems: 'center', flexWrap: 'wrap' }}>
          <MiniFace active={careActive} listening={care.listening} alert={!!care.alert} />
          <View style={{ flex: 1, minWidth: 180 }}>
            <Text accessibilityRole="header" aria-level={2} style={[styles.cardSectionTitle, { marginBottom: 4 }]}>
              🩺 Care mode {careActive ? 'on' : 'off'}
            </Text>
            <Text style={{ fontSize: 15, color: INK, fontWeight: '600' }} accessibilityLiveRegion="polite">
              {statusLine}
            </Text>
            {careActive && care.canPoint === false ? (
              <Text style={{ fontSize: 12, color: '#B45309', marginTop: 4 }}>
                Arms are uncalibrated, so Hiro says which side the bins are on instead of pointing.
              </Text>
            ) : null}
            {careActive && care.hasHearing === false ? (
              <Text style={{ fontSize: 12, color: '#B45309', marginTop: 4 }}>
                No microphone found: Hiro only reacts to typed input below.
              </Text>
            ) : null}
          </View>
        </View>
        <View style={{ flexDirection: 'row', flexWrap: 'wrap', marginTop: 16 }}>
          {careActive ? (
            <TouchableOpacity onPress={props.onStopCare} style={[button('#334155').container, { marginRight: 8 }]} accessibilityRole="button">
              <Text style={button('#334155').text}>⏹ Stop care mode</Text>
            </TouchableOpacity>
          ) : (
            <TouchableOpacity onPress={props.onStartCare} style={[button(RED).container, { marginRight: 8 }]} accessibilityRole="button">
              <Text style={button(RED).text}>▶️ Start care mode</Text>
            </TouchableOpacity>
          )}
          {inInteraction ? (
            <TouchableOpacity
              onPress={props.onCancel}
              style={[button('#FFFFFF', '#334155').container, { borderWidth: 1.5, borderColor: '#CBD5E1' }]}
              accessibilityRole="button"
              accessibilityHint="Hiro stops this conversation and goes back to standby"
            >
              <Text style={button('#FFFFFF', '#334155').text}>End this conversation</Text>
            </TouchableOpacity>
          ) : null}
        </View>
        {isRobotCalibrated === false ? (
          <TouchableOpacity onPress={props.onOpenBins} style={{ marginTop: 12 }} accessibilityRole="link">
            <Text style={{ color: '#B45309', fontSize: 13, fontWeight: '700' }}>
              ⚠️ Motors are uncalibrated. Calibrate them, then teach Hiro the bins →
            </Text>
          </TouchableOpacity>
        ) : null}
        {lowStock.length ? (
          <Text style={{ color: '#B45309', fontSize: 13, fontWeight: '700', marginTop: 12 }}>
            📦 Running low: {lowStock.join(', ')}. Restock below.
          </Text>
        ) : null}
      </View>

      {/* Live session */}
      {careActive ? (
        <View style={styles.card}>
          <View style={[styles.cardHeaderAccent, { backgroundColor: '#2563EB' }]} />
          <Text accessibilityRole="header" aria-level={2} style={styles.cardSectionTitle}>
            💬 Live conversation
          </Text>

          {care.injury ? (
            <View style={{ flexDirection: 'row', flexWrap: 'wrap', marginBottom: 12 }}>
              {care.injury.injury ? (
                <View style={pill('#EFF6FF', '#BFDBFE')}>
                  <Text style={{ fontWeight: '800', color: '#1D4ED8', textTransform: 'capitalize' }}>
                    {care.injury.injury}{care.injury.body_part ? ` · ${care.injury.body_part}` : ''}
                  </Text>
                </View>
              ) : null}
              {care.injury.bleeding ? (
                <View style={pill('#FFF1F2', '#FECDD3')}><Text style={{ fontWeight: '700', color: RED }}>Bleeding</Text></View>
              ) : null}
              {care.injury.helping_other ? (
                <View style={pill('#F5F3FF', '#DDD6FE')}><Text style={{ fontWeight: '700', color: '#6D28D9' }}>Helping someone else</Text></View>
              ) : null}
              {care.pain !== null ? (
                <View style={pill(care.pain >= 8 ? '#FFF1F2' : '#F0FDF4', care.pain >= 8 ? '#FECDD3' : '#BBF7D0')}>
                  <Text style={{ fontWeight: '800', color: care.pain >= 8 ? RED : '#15803D' }}>Pain {care.pain}/10</Text>
                </View>
              ) : null}
              {care.injury.supplies.map((s) => (
                <View key={s} style={pill('#F8FAFC', '#E2E8F0')}>
                  <Text style={{ color: INK, fontWeight: '600' }}>🧰 {s}</Text>
                </View>
              ))}
            </View>
          ) : null}

          {care.steps.length ? (
            <View style={{ marginBottom: 14 }}>
              <Text style={{ fontSize: 13, fontWeight: '800', color: MUTED, marginBottom: 6 }}>
                CARE STEPS · {doneSteps} of {totalSteps} answered
              </Text>
              {care.steps.map((step) => {
                const o = step.outcome ? OUTCOME_LABELS[step.outcome] : null;
                return (
                  <View
                    key={step.number}
                    style={{ flexDirection: 'row', paddingVertical: 6, borderBottomWidth: 1, borderBottomColor: '#F1F5F9' }}
                    accessible
                    accessibilityLabel={`Step ${step.number}: ${step.text}. ${o ? o.label : 'In progress'}`}
                  >
                    <Text style={{ width: 28, fontSize: 16 }}>{o ? o.icon : '⏳'}</Text>
                    <View style={{ flex: 1 }}>
                      <Text style={{ color: INK, fontSize: 14 }}>
                        <Text style={{ fontWeight: '800' }}>{step.number}. </Text>
                        {step.text}
                      </Text>
                      <Text style={{ color: MUTED, fontSize: 12 }}>{o ? o.label : 'Waiting for "done"…'}</Text>
                    </View>
                  </View>
                );
              })}
            </View>
          ) : null}

          <View
            style={{ backgroundColor: '#F8FAFC', borderRadius: 14, padding: 12, maxHeight: 280 }}
            accessibilityLabel="Conversation transcript"
          >
            <ScrollView nestedScrollEnabled>
              {care.transcript.length === 0 ? (
                <Text style={{ color: '#94A3B8', fontSize: 13 }}>
                  What Hiro says and hears will appear here.
                </Text>
              ) : (
                care.transcript.slice(-25).map((line) => (
                  <Text key={line.id} style={{ fontSize: 14, marginBottom: 6, color: line.who === 'system' ? RED : INK }}>
                    <Text style={{ fontWeight: '800', color: line.who === 'hiro' ? '#111' : line.who === 'staff' ? '#B45309' : line.who === 'person' ? '#2563EB' : RED }}>
                      {line.who === 'hiro' ? 'Hiro' : line.who === 'staff' ? 'Staff (via Hiro)' : line.who === 'person' ? (line.typed ? 'Typed' : 'Person') : ''}
                      {line.who === 'system' ? '' : ': '}
                    </Text>
                    {line.text}
                  </Text>
                ))
              )}
            </ScrollView>
          </View>
        </View>
      ) : null}

      {/* Staff controls (Wizard-of-Oz) */}
      {careActive ? (
        <View style={styles.card}>
          <View style={[styles.cardHeaderAccent, { backgroundColor: '#B45309' }]} />
          <Text accessibilityRole="header" aria-level={2} style={styles.cardSectionTitle}>
            🧑‍⚕️ Staff controls
          </Text>

          <Text style={[styles.inputLabel, { marginBottom: 6 }]}>Speak through Hiro</Text>
          <View style={{ flexDirection: 'row', marginBottom: 8 }}>
            <TextInput
              style={[styles.input, { flex: 1, marginRight: 8 }]}
              value={sayText}
              onChangeText={setSayText}
              placeholder="Type what Hiro should say…"
              placeholderTextColor="#94A3B8"
              accessibilityLabel="Text for Hiro to say"
              onSubmitEditing={() => { if (sayText.trim()) { props.onSay(sayText.trim()); setSayText(''); } }}
            />
            <TouchableOpacity
              onPress={() => { if (sayText.trim()) { props.onSay(sayText.trim()); setSayText(''); } }}
              disabled={!sayText.trim()}
              style={button('#B45309', '#FFFFFF', !sayText.trim()).container}
              accessibilityRole="button"
            >
              <Text style={button('#B45309').text}>Say</Text>
            </TouchableOpacity>
          </View>
          <View style={{ flexDirection: 'row', flexWrap: 'wrap', marginBottom: 12 }}>
            {STAFF_PHRASES.map((p) => (
              <TouchableOpacity key={p} onPress={() => props.onSay(p)} style={pill('#FFFBEB', '#FDE68A')} accessibilityRole="button">
                <Text style={{ color: '#92400E', fontWeight: '600', fontSize: 13 }}>{p}</Text>
              </TouchableOpacity>
            ))}
          </View>

          <Text style={[styles.inputLabel, { marginBottom: 2 }]}>Type for the person</Text>
          <Text style={{ fontSize: 12, color: MUTED, marginBottom: 6 }}>
            Hiro treats this as if it was spoken: useful in a loud shop, or for someone who can't talk easily.
          </Text>
          <View style={{ flexDirection: 'row', marginBottom: 8 }}>
            <TextInput
              style={[styles.input, { flex: 1, marginRight: 8 }]}
              value={hearText}
              onChangeText={setHearText}
              placeholder='e.g. "I cut my finger" or "done"'
              placeholderTextColor="#94A3B8"
              accessibilityLabel="What the person said"
              onSubmitEditing={() => { if (hearText.trim()) { props.onHear(hearText.trim()); setHearText(''); } }}
            />
            <TouchableOpacity
              onPress={() => { if (hearText.trim()) { props.onHear(hearText.trim()); setHearText(''); } }}
              disabled={!hearText.trim()}
              style={button('#2563EB', '#FFFFFF', !hearText.trim()).container}
              accessibilityRole="button"
            >
              <Text style={button('#2563EB').text}>Send</Text>
            </TouchableOpacity>
          </View>
          <TouchableOpacity onPress={() => setShowDemo((v) => !v)} accessibilityRole="button" accessibilityState={{ expanded: showDemo }}>
            <Text style={{ color: '#2563EB', fontWeight: '700', fontSize: 13, marginTop: 4 }}>
              {showDemo ? '▾' : '▸'} Demo scenarios
            </Text>
          </TouchableOpacity>
          {showDemo ? (
            <View style={{ flexDirection: 'row', flexWrap: 'wrap', marginTop: 8 }}>
              {DEMO_LINES.map((d) => (
                <TouchableOpacity key={d.label} onPress={() => props.onHear(d.text)} style={pill('#EFF6FF', '#BFDBFE')} accessibilityRole="button" accessibilityLabel={`Send: ${d.text}`}>
                  <Text style={{ color: '#1D4ED8', fontWeight: '600', fontSize: 13 }}>{d.label}</Text>
                </TouchableOpacity>
              ))}
            </View>
          ) : null}
          <Text style={{ fontSize: 11, color: '#94A3B8', marginTop: 8 }}>
            Typed input is picked up when Hiro's current listening window ends (up to about 10 seconds).
          </Text>
        </View>
      ) : null}

      {/* Care log and HRI metrics */}
      <View style={styles.card}>
        <View style={[styles.cardHeaderAccent, { backgroundColor: '#15803D' }]} />
        <View style={{ flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between', flexWrap: 'wrap' }}>
          <Text accessibilityRole="header" aria-level={2} style={styles.cardSectionTitle}>
            📋 Care log
          </Text>
          <View style={{ flexDirection: 'row' }}>
            <TouchableOpacity onPress={props.onRefreshLog} style={pill('#F8FAFC', '#E2E8F0')} accessibilityRole="button">
              <Text style={{ fontWeight: '700', color: INK }}>↻ Refresh</Text>
            </TouchableOpacity>
            {Platform.OS === 'web' && records.length ? (
              <TouchableOpacity onPress={() => downloadCsv(records)} style={pill('#F0FDF4', '#BBF7D0')} accessibilityRole="button">
                <Text style={{ fontWeight: '700', color: '#15803D' }}>⬇ CSV</Text>
              </TouchableOpacity>
            ) : null}
          </View>
        </View>
        <Text style={{ fontSize: 12, color: MUTED, marginBottom: 12 }}>
          Stored on Hiro only. No names, audio or images: just what happened and how the care went.
        </Text>

        <View style={{ flexDirection: 'row', flexWrap: 'wrap' }}>
          <Stat label="Interactions" value={String(metrics.interactions)} hint={`${metrics.cared} cared for, ${metrics.escalations} escalated`} />
          <Stat label="Time to supplies" value={fmtSeconds(metrics.medianSecondsToSupplies)} hint="median, from wake to last bin" />
          <Stat label="Steps done" value={fmtPercent(metrics.stepCompletionRate)} hint="of steps Hiro checked" />
          <Stat label="Satisfied" value={fmtPercent(metrics.satisfactionRate)} hint="of people who answered" />
          <Stat label="Average pain" value={metrics.averagePain === null ? '–' : metrics.averagePain.toFixed(1)} hint="out of 10" />
          <Stat label="Not understood" value={String(metrics.notUnderstood)} hint="sent to staff" />
        </View>

        {records.length ? (
          <View style={{ marginTop: 8 }}>
            {[...records].reverse().slice(0, 12).map((r, index) => {
              const injury = r.injuries[0];
              const steps = r.steps || [];
              const done = steps.filter((s) => s.outcome === 'done').length;
              return (
                <View
                  key={`${r.started}-${index}`}
                  style={{ paddingVertical: 10, borderBottomWidth: 1, borderBottomColor: '#F1F5F9' }}
                  accessible
                >
                  <Text style={{ fontSize: 14, fontWeight: '700', color: r.escalated ? RED : INK }}>
                    {r.escalated ? '🚨 ' : ''}
                    {injury?.injury ? `${injury.injury}${injury.body_part ? ` · ${injury.body_part}` : ''}` : injury?.supplies?.length ? `Asked for ${injury.supplies.join(', ')}` : 'Not understood'}
                    {r.pain !== null && r.pain !== undefined ? ` · pain ${r.pain}` : ''}
                  </Text>
                  <Text style={{ fontSize: 12, color: MUTED, marginTop: 2 }}>
                    {fmtTime(r.started)}
                    {steps.length ? ` · ${done}/${steps.length} steps done` : ''}
                    {r.satisfied === true ? ' · satisfied' : r.satisfied === false ? ' · not satisfied' : ''}
                    {typeof r.seconds === 'number' ? ` · ${Math.round(r.seconds)} s` : ''}
                    {r.outcome === 'cancelled' ? ' · ended by staff' : ''}
                  </Text>
                </View>
              );
            })}
          </View>
        ) : (
          <Text style={{ color: '#94A3B8', fontSize: 13, marginTop: 4 }}>No interactions recorded yet.</Text>
        )}

        {records.length ? (
          confirmClear ? (
            <View style={{ flexDirection: 'row', alignItems: 'center', marginTop: 12, flexWrap: 'wrap' }}>
              <Text style={{ color: RED, fontWeight: '700', marginRight: 8 }}>Delete the whole care log?</Text>
              <TouchableOpacity onPress={() => { props.onClearLog(); setConfirmClear(false); }} style={pill('#FFF1F2', '#FECDD3')} accessibilityRole="button">
                <Text style={{ color: RED, fontWeight: '800' }}>Delete</Text>
              </TouchableOpacity>
              <TouchableOpacity onPress={() => setConfirmClear(false)} style={pill('#F8FAFC', '#E2E8F0')} accessibilityRole="button">
                <Text style={{ color: INK, fontWeight: '700' }}>Keep</Text>
              </TouchableOpacity>
            </View>
          ) : (
            <TouchableOpacity onPress={() => setConfirmClear(true)} style={{ marginTop: 12 }} accessibilityRole="button">
              <Text style={{ color: MUTED, fontSize: 12, textDecorationLine: 'underline' }}>Clear care log…</Text>
            </TouchableOpacity>
          )
        ) : null}
      </View>

      {/* Supplies */}
      <View style={styles.card}>
        <View style={[styles.cardHeaderAccent, { backgroundColor: '#0EA5E9' }]} />
        <Text accessibilityRole="header" aria-level={2} style={styles.cardSectionTitle}>
          📦 Supplies
        </Text>
        <Text style={{ fontSize: 12, color: MUTED, marginBottom: 10 }}>
          Enter how many you put in a bin when you restock it. Hiro estimates what's left from the care log.
        </Text>
        {SUPPLIES.map((supply) => {
          const s = stock?.[supply];
          const draft = restockDraft[supply] ?? '';
          const n = parseInt(draft, 10);
          const valid = !isNaN(n) && n >= 0 && n <= 999;
          return (
            <View key={supply} style={{ flexDirection: 'row', alignItems: 'center', paddingVertical: 8, borderBottomWidth: 1, borderBottomColor: '#F1F5F9', flexWrap: 'wrap' }}>
              <View style={{ flex: 1, minWidth: 150 }}>
                <Text style={{ fontSize: 14, fontWeight: '700', color: s?.low ? '#B45309' : INK, textTransform: 'capitalize' }}>
                  {s?.low ? '⚠️ ' : ''}{supply}
                </Text>
                <Text style={{ fontSize: 12, color: MUTED }}>
                  {s?.left !== null && s?.left !== undefined ? `About ${s.left} left (${s.used} used since restock)` : `Not counted yet · handed out ${s?.used ?? 0} times`}
                </Text>
              </View>
              <TextInput
                style={[styles.input, { width: 72, paddingVertical: 8, marginRight: 8, fontSize: 14 }]}
                value={draft}
                onChangeText={(t) => setRestockDraft((d) => ({ ...d, [supply]: t.replace(/[^0-9]/g, '') }))}
                placeholder="#"
                placeholderTextColor="#94A3B8"
                keyboardType="number-pad"
                accessibilityLabel={`How many ${supply} are in the bin now`}
              />
              <TouchableOpacity
                disabled={!valid}
                onPress={() => {
                  props.onSaveSettings({ stock: { [supply]: { count: n, since: Date.now() / 1000 } } as any });
                  setRestockDraft((d) => ({ ...d, [supply]: '' }));
                }}
                style={pill(valid ? '#F0F9FF' : '#F8FAFC', valid ? '#BAE6FD' : '#E2E8F0')}
                accessibilityRole="button"
                accessibilityLabel={`Save restock count for ${supply}`}
              >
                <Text style={{ fontWeight: '700', color: valid ? '#0369A1' : '#94A3B8' }}>Restocked</Text>
              </TouchableOpacity>
            </View>
          );
        })}
      </View>

      {/* Behaviour */}
      <View style={styles.card}>
        <View style={[styles.cardHeaderAccent, { backgroundColor: '#7C3AED' }]} />
        <Text accessibilityRole="header" aria-level={2} style={styles.cardSectionTitle}>
          ⚙️ How Hiro behaves
        </Text>
        {!settings ? (
          <Text style={{ color: '#94A3B8' }}>Loading settings from Hiro…</Text>
        ) : (
          <>
            <SettingRow
              label="Start in care mode"
              hint="When Hiro boots or finishes another activity, it goes back to first aid. Off: the original idle 'alive' mode."
              value={settings.home_mode === 'first_aid'}
              onChange={(v) => props.onSaveSettings({ home_mode: v ? 'first_aid' : 'alive' })}
            />
            <SettingRow
              label="Check each step"
              hint={'After each care step Hiro asks "Have you done that?" and waits before going on.'}
              value={settings.confirm_steps}
              onChange={(v) => props.onSaveSettings({ confirm_steps: v })}
            />
            <SettingRow
              label="Baymax voice"
              hint={
                voiceInstalled === false
                  ? 'Not installed on Hiro yet. Run tools/install_hiro_voice.py on the robot. Until then Hiro uses the classic voice.'
                  : 'Slow, calm and even, with pauses between sentences. Off: the classic voice.'
              }
              value={settings.voice === 'baymax'}
              onChange={(v) => props.onSaveSettings({ voice: v ? 'baymax' : 'classic' })}
            />
            <SettingRow
              label="Subtitles on Hiro's screen"
              hint="Shows what Hiro says under its face."
              value={settings.subtitles}
              onChange={(v) => props.onSaveSettings({ subtitles: v })}
            />
            <SettingRow
              label="Introduce itself"
              hint="Hiro says who it is and how to call it when care mode starts."
              value={settings.intro}
              onChange={(v) => props.onSaveSettings({ intro: v })}
            />
            <SettingRow
              label="Use the on-robot language model"
              hint="Helps label injuries the built-in rules don't recognise. It only labels; it never gives its own advice."
              value={settings.use_llm}
              onChange={(v) => props.onSaveSettings({ use_llm: v })}
            />
            <View style={{ flexDirection: 'row', alignItems: 'center', paddingVertical: 10 }}>
              <View style={{ flex: 1, paddingRight: 12 }}>
                <Text style={{ fontSize: 14, fontWeight: '700', color: INK }}>Patience after "not yet"</Text>
                <Text style={{ fontSize: 12, color: MUTED, marginTop: 2 }}>
                  Minutes Hiro waits quietly before moving on. Timed steps (like 20 minutes under water) always get their full time.
                </Text>
              </View>
              <TouchableOpacity
                onPress={() => props.onSaveSettings({ wait_minutes: Math.max(1, settings.wait_minutes - 1) })}
                style={pill('#F8FAFC', '#E2E8F0')}
                accessibilityRole="button"
                accessibilityLabel="Wait one minute less"
              >
                <Text style={{ fontWeight: '800', color: INK }}>−</Text>
              </TouchableOpacity>
              <Text style={{ fontWeight: '800', color: INK, marginRight: 8, minWidth: 44, textAlign: 'center' }}>
                {settings.wait_minutes} min
              </Text>
              <TouchableOpacity
                onPress={() => props.onSaveSettings({ wait_minutes: Math.min(30, settings.wait_minutes + 1) })}
                style={pill('#F8FAFC', '#E2E8F0')}
                accessibilityRole="button"
                accessibilityLabel="Wait one minute more"
              >
                <Text style={{ fontWeight: '800', color: INK }}>+</Text>
              </TouchableOpacity>
            </View>
          </>
        )}
      </View>
    </ScrollView>
  );
};
