import {
  POLICY_LABELS,
  RARITIES,
  RARITY_ORDER,
  STAT_KEYS,
  STAT_NAMES,
  TYPE_ORDER,
  TYPES,
  rarityMeta,
  typeMeta
} from "./data.js?v=20261203-53";
import { iconPath } from "./icons.js?v=20261203-53";
import { store } from "./store.js?v=20261203-53";

const $ = (selector, root = document) => root.querySelector(selector);
const $$ = (selector, root = document) => [...root.querySelectorAll(selector)];
const sleep = (milliseconds) => new Promise((resolve) => setTimeout(resolve, milliseconds));
const BINDER_CACHE_TTL = 12000;
const BINDER_CACHE_LIMIT = 6;
const BINDER_PAGE_SIZE = window.matchMedia("(max-width: 720px)").matches
  ? 60
  : 120;
const CARD_ART_PRELOAD_TIMEOUT = 700;
const CARD_ART_RENDER_GRACE = 160;
const AUDIO_MASTER_GAIN = 3.35;
const afterNextPaint = () => new Promise((resolve) => {
  requestAnimationFrame(() => requestAnimationFrame(resolve));
});

function scheduleBackgroundTask(task, timeout = 500) {
  if ("requestIdleCallback" in window) {
    window.requestIdleCallback(task, { timeout });
    return;
  }
  window.setTimeout(task, 32);
}

const audioFx = {
  context: null,
  noiseBuffer: null,
  output: null
};

function audioContext() {
  if (!store.state.soundEnabled) return null;
  const AudioContextClass = window.AudioContext || window.webkitAudioContext;
  if (!AudioContextClass) return null;
  if (!audioFx.context) {
    audioFx.context = new AudioContextClass();
  }
  if (audioFx.context.state === "suspended") {
    audioFx.context.resume().catch(() => {});
  }
  return audioFx.context;
}

function unlockAudio() {
  const context = audioContext();
  if (context?.state === "suspended") {
    context.resume().catch(() => {});
  }
}

function audioOutput(context) {
  if (audioFx.output) return audioFx.output;
  const gain = context.createGain();
  const compressor = context.createDynamicsCompressor();
  gain.gain.value = AUDIO_MASTER_GAIN;
  compressor.threshold.value = -12;
  compressor.knee.value = 16;
  compressor.ratio.value = 10;
  compressor.attack.value = 0.003;
  compressor.release.value = 0.25;
  gain.connect(compressor).connect(context.destination);
  audioFx.output = gain;
  return gain;
}

function noiseBuffer(context) {
  if (audioFx.noiseBuffer) return audioFx.noiseBuffer;
  const length = Math.floor(context.sampleRate * 0.7);
  const buffer = context.createBuffer(1, length, context.sampleRate);
  const data = buffer.getChannelData(0);
  for (let index = 0; index < length; index += 1) {
    data[index] = Math.random() * 2 - 1;
  }
  audioFx.noiseBuffer = buffer;
  return buffer;
}

function scheduleNoiseSweep(context, {
  start = 0,
  duration = 0.5,
  volume = 0.03,
  from = 1200,
  to = 9000,
  type = "highpass",
  q = 0.7
}) {
  const source = context.createBufferSource();
  const filter = context.createBiquadFilter();
  const gain = context.createGain();
  const at = context.currentTime + start;
  source.buffer = noiseBuffer(context);
  source.loop = duration > source.buffer.duration;
  filter.type = type;
  filter.Q.value = q;
  filter.frequency.setValueAtTime(from, at);
  filter.frequency.exponentialRampToValueAtTime(to, at + duration);
  gain.gain.setValueAtTime(0.0001, at);
  gain.gain.exponentialRampToValueAtTime(volume, at + 0.028);
  gain.gain.exponentialRampToValueAtTime(0.0001, at + duration);
  source.connect(filter).connect(gain).connect(audioOutput(context));
  source.start(at);
  source.stop(at + duration + 0.03);
}

function scheduleTone(context, {
  frequency,
  start = 0,
  duration = 0.18,
  volume = 0.035,
  type = "sine",
  endFrequency = null
}) {
  const oscillator = context.createOscillator();
  const gain = context.createGain();
  const at = context.currentTime + start;
  oscillator.type = type;
  oscillator.frequency.setValueAtTime(frequency, at);
  if (endFrequency) {
    oscillator.frequency.exponentialRampToValueAtTime(endFrequency, at + duration);
  }
  gain.gain.setValueAtTime(0.0001, at);
  gain.gain.exponentialRampToValueAtTime(volume, at + 0.012);
  gain.gain.exponentialRampToValueAtTime(0.0001, at + duration);
  oscillator.connect(gain).connect(audioOutput(context));
  oscillator.start(at);
  oscillator.stop(at + duration + 0.03);
}

function playSfx(kind, options = {}) {
  const context = audioContext();
  if (!context) return;
  if (kind === "tear") {
    const source = context.createBufferSource();
    const filter = context.createBiquadFilter();
    const gain = context.createGain();
    const at = context.currentTime;
    source.buffer = noiseBuffer(context);
    filter.type = "bandpass";
    filter.Q.value = 0.7;
    filter.frequency.setValueAtTime(1900, at);
    filter.frequency.exponentialRampToValueAtTime(360, at + 0.38);
    gain.gain.setValueAtTime(0.0001, at);
    gain.gain.exponentialRampToValueAtTime(0.08, at + 0.025);
    gain.gain.exponentialRampToValueAtTime(0.0001, at + 0.42);
    source.connect(filter).connect(gain).connect(audioOutput(context));
    source.start(at);
    source.stop(at + 0.45);
    scheduleTone(context, { frequency: 190, endFrequency: 105, duration: 0.28, volume: 0.025, type: "triangle" });
    return;
  }
  if (kind === "deal") {
    scheduleTone(context, { frequency: 680, duration: 0.08, volume: 0.022, type: "triangle" });
    scheduleTone(context, { frequency: 940, start: 0.05, duration: 0.12, volume: 0.018 });
    return;
  }
  if (kind === "level") {
    [523.25, 659.25, 783.99, 1046.5].forEach((frequency, index) => {
      scheduleTone(context, {
        frequency,
        start: index * 0.11,
        duration: 0.38,
        volume: 0.034,
        type: index === 3 ? "sine" : "triangle"
      });
    });
    return;
  }
  const rarity = options.rarity || "C";
  const baseSequences = {
    C: [392, 523],
    R: [440, 660],
    SR: [493.88, 739.99, 880],
    EVENT: [523.25, 783.99, 1046.5]
  };
  const highRarityFx = {
    SSR: {
      sequence: [523.25, 659.25, 783.99, 1046.5],
      noteStart: 0,
      noteStep: 0.064,
      noteDuration: 0.22,
      noteVolume: 0.028,
      noteLayers: [1],
      noteTypes: ["triangle"],
      impact: 92.5,
      impactAt: 0.32,
      impactVolume: 0.04,
      impactDuration: 0.38,
      chordAt: 0.3,
      chord: [261.63, 392, 523.25],
      chordVolume: 0.014,
      bellAt: 0.35,
      bells: [1046.5, 1318.51, 1568, 2093],
      bellStep: 0.046,
      bellDuration: 0.44,
      bellVolume: 0.032,
      shimmer: 0.028,
      shimmerAt: 0.28,
      shimmerDuration: 0.58,
      echoDelays: [],
      impactPulses: [],
      riser: { start: 0.01, duration: 0.25, volume: 0.013, from: 680, to: 3400, type: "triangle" },
      postlude: [],
      noise: { start: 0.24, duration: 0.5, volume: 0.021, from: 1900, to: 9400 }
    },
    UR: {
      sequence: [440, 554.37, 659.25, 880, 1174.66],
      noteStart: 0.02,
      noteStep: 0.076,
      noteDuration: 0.29,
      noteVolume: 0.029,
      noteLayers: [1, 1.5],
      noteTypes: ["sine", "triangle"],
      impact: 82.41,
      impactAt: 0.46,
      impactVolume: 0.072,
      impactDuration: 0.72,
      chordAt: 0.47,
      chord: [293.66, 440, 587.33, 880],
      chordVolume: 0.021,
      bellAt: 0.54,
      bells: [1174.66, 1396.91, 1760, 2093, 2349.32],
      bellStep: 0.058,
      bellDuration: 0.58,
      bellVolume: 0.034,
      shimmer: 0.037,
      shimmerAt: 0.48,
      shimmerDuration: 0.86,
      echoDelays: [1.08, 1.36],
      impactPulses: [
        { start: 0.94, frequency: 164.81, duration: 0.4, volume: 0.025 },
        { start: 1.34, frequency: 329.63, duration: 0.32, volume: 0.019 }
      ],
      riser: { start: 0.02, duration: 0.44, volume: 0.021, from: 220, to: 1760, type: "sawtooth" },
      postlude: [],
      noise: { start: 0.04, duration: 0.86, volume: 0.032, from: 1200, to: 10200 }
    },
    XR: {
      sequence: [493.88, 622.25, 739.99, 987.77, 1244.51, 1479.98],
      noteStart: 0.8,
      noteStep: 0.09,
      noteDuration: 0.37,
      noteVolume: 0.032,
      noteLayers: [1, 1.006, 1.5, 2],
      noteTypes: ["sine", "triangle", "sine", "triangle"],
      impact: 49,
      impactAt: 0.69,
      impactVolume: 0.096,
      impactDuration: 0.98,
      chordAt: 0.74,
      chord: [311.13, 466.16, 622.25, 932.33],
      chordVolume: 0.024,
      bellAt: 0.82,
      bells: [1318.51, 1567.98, 1975.53, 2349.32, 2793.83, 3135.96],
      bellStep: 0.064,
      bellDuration: 0.66,
      bellVolume: 0.037,
      shimmer: 0.046,
      shimmerAt: 0.73,
      shimmerDuration: 1.14,
      echoDelays: [1.32, 1.62, 1.94],
      impactPulses: [
        { start: 0.74, frequency: 49, duration: 0.74, volume: 0.036 },
        { start: 1.28, frequency: 98, duration: 0.52, volume: 0.027 },
        { start: 1.84, frequency: 196, duration: 0.42, volume: 0.022 }
      ],
      riser: { start: 0, duration: 0.7, volume: 0.035, from: 61.74, to: 1975.53, type: "sawtooth" },
      postlude: [
        { start: 1.46, frequency: 987.77, duration: 0.3, volume: 0.027, type: "triangle" },
        { start: 1.58, frequency: 739.99, duration: 0.34, volume: 0.026, type: "triangle" },
        { start: 1.72, frequency: 493.88, duration: 0.42, volume: 0.025, type: "sine" },
        { start: 1.86, frequency: 246.94, duration: 0.72, volume: 0.029, type: "sine" }
      ],
      noise: { start: 0, duration: 1.3, volume: 0.048, from: 620, to: 12600 }
    },
    PR: {
      sequence: [
        523.25,
        587.33,
        659.25,
        698.46,
        783.99,
        880,
        987.77,
        1046.5,
        1174.66,
        1318.51,
        1567.98
      ],
      noteStart: 0.06,
      noteStep: 0.074,
      noteDuration: 0.48,
      noteVolume: 0.035,
      noteLayers: [1, 1.004, 1.25, 1.5, 2],
      noteTypes: ["sine", "triangle", "sine", "triangle", "sine"],
      impact: 41.2,
      impactAt: 0.82,
      impactVolume: 0.11,
      impactDuration: 1.22,
      chordAt: 0.84,
      chord: [329.63, 493.88, 659.25, 987.77, 1318.51],
      chordVolume: 0.027,
      bellAt: 0.86,
      bells: [1396.91, 1760, 2093, 2637.02, 3135.96, 3520, 4186.01],
      bellStep: 0.052,
      bellDuration: 0.86,
      bellVolume: 0.04,
      shimmer: 0.058,
      shimmerAt: 0.76,
      shimmerDuration: 1.78,
      echoDelays: [1.18, 1.46, 1.78, 2.12],
      impactPulses: [
        { start: 0.84, frequency: 41.2, duration: 0.88, volume: 0.038 },
        { start: 1.4, frequency: 82.41, duration: 0.7, volume: 0.031 },
        { start: 1.92, frequency: 164.81, duration: 0.58, volume: 0.026 },
        { start: 2.36, frequency: 659.25, duration: 0.5, volume: 0.022 }
      ],
      riser: { start: 0, duration: 0.82, volume: 0.039, from: 98, to: 2637.02, type: "sawtooth" },
      postlude: [
        { start: 1.58, frequency: 783.99, duration: 0.42, volume: 0.03, type: "sine" },
        { start: 1.7, frequency: 987.77, duration: 0.44, volume: 0.031, type: "sine" },
        { start: 1.82, frequency: 1174.66, duration: 0.46, volume: 0.032, type: "triangle" },
        { start: 1.94, frequency: 1567.98, duration: 0.54, volume: 0.033, type: "sine" },
        { start: 2.08, frequency: 2093, duration: 0.78, volume: 0.035, type: "sine" }
      ],
      noise: { start: 0, duration: 1.72, volume: 0.06, from: 520, to: 14200 }
    }
  }[rarity];
  const notes = highRarityFx?.sequence || baseSequences[rarity] || baseSequences.C;
  const noteStep = highRarityFx?.noteStep || 0.075;
  const noteDuration = highRarityFx?.noteDuration || 0.34;
  const noteVolume = highRarityFx?.noteVolume || 0.028;
  const noteLayers = highRarityFx?.noteLayers || [1];
  const noteTypes = highRarityFx?.noteTypes
    || [["XR", "PR"].includes(rarity) ? "sine" : "triangle"];
  notes.forEach((frequency, index) => {
    noteLayers.forEach((ratio, layerIndex) => {
      scheduleTone(context, {
        frequency: frequency * ratio,
        start: (highRarityFx?.noteStart || 0) + index * noteStep + layerIndex * 0.003,
        duration: Math.max(0.14, noteDuration - layerIndex * 0.018),
        volume: noteVolume * (layerIndex === 0 ? 1 : 0.56 / layerIndex),
        type: noteTypes[layerIndex % noteTypes.length]
      });
    });
  });

  if (highRarityFx) {
    scheduleNoiseSweep(context, highRarityFx.noise);
    scheduleTone(context, {
      frequency: highRarityFx.riser.from,
      endFrequency: highRarityFx.riser.to,
      start: highRarityFx.riser.start,
      duration: highRarityFx.riser.duration,
      volume: highRarityFx.riser.volume,
      type: highRarityFx.riser.type
    });
    highRarityFx.chord.forEach((frequency, index) => {
      scheduleTone(context, {
        frequency,
        start: highRarityFx.chordAt + index * 0.018,
        duration: 1.08 + highRarityFx.echoDelays.length * 0.14 - index * 0.06,
        volume: highRarityFx.chordVolume + index * 0.0015,
        type: index === 0 ? "triangle" : "sine"
      });
    });
    scheduleTone(context, {
      frequency: highRarityFx.impact,
      endFrequency: Math.max(30, highRarityFx.impact * 0.3),
      start: highRarityFx.impactAt,
      duration: highRarityFx.impactDuration,
      volume: highRarityFx.impactVolume,
      type: "sine"
    });
    scheduleTone(context, {
      frequency: highRarityFx.impact * 2.02,
      endFrequency: highRarityFx.impact * 0.62,
      start: highRarityFx.impactAt + 0.02,
      duration: 0.46 + highRarityFx.echoDelays.length * 0.05,
      volume: 0.022 + highRarityFx.echoDelays.length * 0.003,
      type: "triangle"
    });
    highRarityFx.bells.forEach((frequency, index) => {
      scheduleTone(context, {
        frequency,
        start: highRarityFx.bellAt + index * highRarityFx.bellStep,
        duration: Math.max(0.24, highRarityFx.bellDuration - index * 0.035),
        volume: highRarityFx.bellVolume + index * 0.001,
        type: "sine"
      });
    });
    scheduleTone(context, {
      frequency: highRarityFx.bells.at(-1) * 1.5,
      start: highRarityFx.bellAt + 0.5 + highRarityFx.echoDelays.length * 0.05,
      duration: 0.78 + highRarityFx.echoDelays.length * 0.18,
      volume: highRarityFx.bellVolume * 0.72,
      type: "sine"
    });
    highRarityFx.impactPulses.forEach((pulse) => {
      scheduleTone(context, {
        frequency: pulse.frequency,
        endFrequency: Math.max(28, pulse.frequency * 0.44),
        start: pulse.start,
        duration: pulse.duration,
        volume: pulse.volume,
        type: "sine"
      });
    });
    highRarityFx.postlude.forEach((tone) => {
      scheduleTone(context, {
        frequency: tone.frequency,
        start: tone.start,
        duration: tone.duration,
        volume: tone.volume,
        type: tone.type
      });
    });
    highRarityFx.echoDelays.forEach((delay, index) => {
      scheduleTone(context, {
        frequency: highRarityFx.bells[(index + 1) % highRarityFx.bells.length]
          * (1.12 + index * 0.16),
        start: delay,
        duration: 0.58 + index * 0.12,
        volume: highRarityFx.bellVolume * (0.58 - index * 0.08),
        type: index % 2 ? "triangle" : "sine"
      });
    });
    scheduleNoiseSweep(context, {
      start: highRarityFx.shimmerAt,
      duration: highRarityFx.shimmerDuration,
      volume: highRarityFx.shimmer,
      from: 1800,
      to: 10800 + highRarityFx.echoDelays.length * 900,
      q: 0.9
    });
  }
}

const ui = {
  route: "home",
  isDrawing: false,
  suppressPackClick: false,
  searchTimer: null,
  binderFilters: {
    search: "",
    type: "",
    rarity: "",
    favorite: false,
    shiny: false,
    foil: false
  },
  cards: new Map(),
  lastFocus: null,
  resultCards: [],
  resultCardIndex: 0,
  resultViewedCards: new Set(),
  resultCeremonyPlayed: new Set(),
  resultHoldPending: false,
  resultPendingLevelReward: null,
  resultProgression: null,
  resultRevealTimer: null,
  resultRevealTimers: [],
  resultDetailCancel: null,
  resultRadarFrame: 0,
  resultCardNodeCache: new Map(),
  cardArtworkPreloads: new Map(),
  binderCache: new Map(),
  binderRequestId: 0,
  binderView: {
    key: "",
    cards: [],
    total: 0,
    offset: 0,
    hasMore: false,
    loading: false
  },
  levelRewardTimer: null,
  shopClaimPending: new Set(),
  shopRefreshPending: false,
  packSelectorDirty: false,
  packSelectorScrollId: null,
  suppressPackChipClick: false,
  packDrag: null
};
const stageParticleController = {
  setActive: () => {}
};

const ROUTE_META = {
  home: { eyebrow: "TODAY'S DRAW", title: "开包" },
  result: { eyebrow: "CARD RESULT", title: "抽卡结果" },
  binder: { eyebrow: "PERSONAL COLLECTION", title: "卡牌图鉴" },
  trophies: { eyebrow: "COLLECTION MILESTONES", title: "探索勋章" },
  market: { eyebrow: "DAILY SUPPLY", title: "卡包补给站" }
};

const PACK_TIER_META = {
  poke: { label: "精灵球级", en: "POKÉ BALL", ball: "pokeball" },
  great: { label: "超级球级", en: "GREAT BALL", ball: "greatball" },
  ultra: { label: "高级球级", en: "ULTRA BALL", ball: "ultraball" },
  master: { label: "大师球级", en: "MASTER BALL", ball: "masterball" },
  cherish: { label: "纪念球级", en: "CHERISH BALL", ball: "cherishball" },
  beast: { label: "究极球级", en: "BEAST BALL", ball: "beastball" }
};

const REGION_ICON_BODIES = {
  kanto: `
    <circle cx="47" cy="17" r="7" class="pack-icon__fill"/>
    <path d="M8 49 24 25l8 12 8-17 17 29H8Z"/>
    <path d="m27 36 5-8 5 7" class="pack-icon__detail"/>
  `,
  johto: `
    <path d="M13 23h38M18 17h28M25 11h14M18 35h28M22 29h20M25 49h14M29 41v8"/>
    <path d="M15 23v12M49 23v12M20 35v13M44 35v13"/>
    <circle cx="19" cy="17" r="2.5" class="pack-icon__fill"/>
    <circle cx="45" cy="17" r="2.5" class="pack-icon__fill"/>
  `,
  hoenn: `
    <circle cx="45" cy="17" r="7" class="pack-icon__fill"/>
    <path d="M9 43c7-6 13-6 20 0s14 6 26 0M8 51c7-5 14-5 23 0s17 5 25 0"/>
    <path d="m20 40 9-20 7 11 5-8 8 17H20Z"/>
  `,
  sinnoh: `
    <path d="M7 48 24 16l8 12 7-17 18 37H7Z"/>
    <path d="m17 49 7-15 7 8 5-9 11 16"/>
    <ellipse cx="32" cy="35" rx="27" ry="9" class="pack-icon__orbit"/>
    <circle cx="52" cy="28" r="3" class="pack-icon__fill"/>
  `,
  unova: `
    <path d="M12 49V31h9v18M22 49V21h10v28M34 49V27h8v22M44 49V35h9v14M8 49h48"/>
    <path d="M38 15v-5M38 10l-3 3M38 10l3 3M38 6l1.8 3.2L43 11l-3.2 1.8L38 16l-1.8-3.2L33 11l3.2-1.8Z" class="pack-icon__fill"/>
  `,
  kalos: `
    <path d="m32 7 4 15 9 6-7 6 3 17H23l3-17-7-6 9-6 4-15Z"/>
    <path d="M23 28h18M20 45h24M17 50h30M28 34h8"/>
    <path d="M13 13v8M9 17h8M51 11v7M47.5 14.5h7" class="pack-icon__detail"/>
  `,
  alola: `
    <circle cx="32" cy="26" r="12" class="pack-icon__fill"/>
    <path d="M32 7v5M32 40v5M13 26h5M46 26h5M19 13l4 4M41 35l4 4M45 13l-4 4M23 35l-4 4"/>
    <path d="M7 47c8-7 17-7 25 0s17 7 25 0M7 55c8-7 17-7 25 0s17 7 25 0"/>
  `,
  galar: `
    <path d="m12 28 6-13 9 7 5-12 5 12 9-7 6 13-7 5H19l-7-5Z"/>
    <path d="M20 34h24l-3 7H23l-3-7ZM24 41v8M40 41v8M22 49h20"/>
    <circle cx="32" cy="18" r="2.5" class="pack-icon__fill"/>
  `,
  paldea: `
    <path d="M32 7 46 19l-3 27-11 11-11-11-3-27L32 7Z"/>
    <path d="m32 7 3 29-3 21M18 19l17 17 11-17M20 38l12-2 11 2"/>
    <ellipse cx="32" cy="32" rx="27" ry="10" class="pack-icon__orbit"/>
    <circle cx="54" cy="24" r="3" class="pack-icon__fill"/>
  `
};

const TYPE_ICON_BODIES = {
  normal: `
    <path d="m32 8 6.8 17.2L56 32l-17.2 6.8L32 56l-6.8-17.2L8 32l17.2-6.8L32 8Z"/>
    <circle cx="32" cy="32" r="5" class="pack-icon__fill"/>
  `,
  fire: `
    <path d="M34 7c2 10-8 13-7 22 1 5 6 7 10 3 2-2 3-5 2-8 7 5 11 11 9 19-2 9-10 14-19 12-10-2-16-11-14-21 2-8 8-13 13-18 2-3 4-6 6-9Z"/>
    <path d="M34 37c1 5-2 8-6 7-3-1-4-4-3-7 1-2 3-4 5-6 0 3 1 5 4 6Z" class="pack-icon__detail"/>
  `,
  water: `
    <path d="M32 7C25 18 15 28 15 39a17 17 0 0 0 34 0C49 28 39 18 32 7Z"/>
    <path d="M23 40c1 6 5 9 11 9M20 34c-2 3-3 6-3 9"/>
  `,
  grass: `
    <path d="M51 12C31 13 15 22 14 38c-1 8 5 14 13 14 16 0 23-17 24-40Z"/>
    <path d="M17 49c8-11 16-17 28-24M28 34l-1-9M33 30l9 1"/>
  `,
  electric: `
    <path d="M36 6 16 35h14l-4 23 22-31H34l2-21Z" class="pack-icon__fill"/>
    <path d="M36 6 16 35h14l-4 23 22-31H34l2-21Z"/>
  `,
  ice: `
    <path d="M32 7v50M10 19l44 26M54 19 10 45"/>
    <path d="m25 11 7 7 7-7M25 53l7-7 7 7M11 27l9 1-1-9M53 37l-9-1 1 9M53 27l-9 1 1-9M11 37l9-1-1 9"/>
  `,
  fighting: `
    <path d="M18 30V17a4 4 0 0 1 8 0v11-16a4 4 0 0 1 8 0v16-14a4 4 0 0 1 8 0v15-9a4 4 0 0 1 8 0v18c0 11-6 18-17 18-9 0-15-5-19-13l-6-11c-2-4 4-7 7-4l3 4Z"/>
    <path d="M30 43c4 4 10 5 15 2" class="pack-icon__detail"/>
  `,
  poison: `
    <circle cx="24" cy="21" r="9"/>
    <circle cx="42" cy="31" r="12"/>
    <circle cx="25" cy="45" r="7"/>
    <circle cx="22" cy="18" r="2.5" class="pack-icon__fill"/>
    <circle cx="38" cy="27" r="3" class="pack-icon__fill"/>
  `,
  ground: `
    <path d="M7 48 22 25l7 10 7-17 20 30H7Z"/>
    <path d="M8 52h21M34 52h22M17 57h31" class="pack-icon__detail"/>
  `,
  flying: `
    <path d="M7 24c14 1 21 7 25 19 4-16 11-24 25-27-4 16-13 29-25 34C20 46 11 37 7 24Z"/>
    <path d="M18 30c7 2 11 6 14 13M46 22c-6 4-10 9-14 21" class="pack-icon__detail"/>
  `,
  psychic: `
    <path d="M7 32c7-12 15-18 25-18s18 6 25 18c-7 12-15 18-25 18S14 44 7 32Z"/>
    <circle cx="32" cy="32" r="10"/>
    <circle cx="32" cy="32" r="4" class="pack-icon__fill"/>
    <path d="M10 12v8M6 16h8M54 46v7M50.5 49.5h7" class="pack-icon__detail"/>
  `,
  bug: `
    <ellipse cx="32" cy="34" rx="8" ry="18"/>
    <path d="M24 24C14 15 9 27 14 35c3 5 7 6 10 3M40 24c10-9 15 3 10 11-3 5-7 6-10 3M24 34c-9-3-13 2-10 8 2 4 7 5 10 1M40 34c9-3 13 2 10 8-2 4-7 5-10 1M32 16v37"/>
    <circle cx="32" cy="17" r="4" class="pack-icon__fill"/>
  `,
  rock: `
    <path d="m19 12 21-5 16 15-5 25-18 11-20-9-7-22 13-15Z"/>
    <path d="m19 12 9 18-2 29M28 30l28-8M28 30l10 28M7 27l21 3 28-8" class="pack-icon__detail"/>
  `,
  ghost: `
    <path d="M14 52V30C14 18 22 10 32 10s18 8 18 18v24l-6-5-6 5-6-5-6 5-6-5-6 5Z"/>
    <circle cx="25" cy="29" r="4" class="pack-icon__fill"/>
    <circle cx="39" cy="29" r="4" class="pack-icon__fill"/>
    <path d="M26 41c4 3 8 3 12 0" class="pack-icon__detail"/>
  `,
  dragon: `
    <path d="m12 48 4-18 10-5-4-9 15 5 5-13 6 14 11 3-9 9 1 12-11-2-8 8-3-11-9 1-8 6Z"/>
    <path d="m25 27 7 2M42 21l3 5M33 43l4-8 8 4" class="pack-icon__detail"/>
    <circle cx="45" cy="25" r="2.5" class="pack-icon__fill"/>
  `,
  dark: `
    <path d="M45 8C29 11 20 22 20 35c0 10 7 17 17 20-4-7-3-14 2-19 5-6 13-9 22-7-2-10-8-17-16-21Z"/>
    <path d="M34 29c4 2 6 6 5 10M24 48l6-4" class="pack-icon__detail"/>
  `,
  steel: `
    <path d="m32 7 7 4 8-1 4 7 7 3-1 8 4 7-4 7 1 8-7 3-4 7-8-1-7 4-7-4-8 1-4-7-7-3 1-8-4-7 4-7-1-8 7-3 4-7 8 1 7-4Z"/>
    <circle cx="32" cy="32" r="10"/>
    <circle cx="32" cy="32" r="3" class="pack-icon__fill"/>
  `,
  fairy: `
    <path d="m32 6 6 16 16 6-16 6-6 16-6-16-16-6 16-6 6-16Z" class="pack-icon__fill"/>
    <path d="m32 6 6 16 16 6-16 6-6 16-6-16-16-6 16-6 6-16Z"/>
    <path d="M48 9v8M44 13h8M14 43v8M10 47h8" class="pack-icon__detail"/>
  `
};

const FIXED_STAT_NAMES = {
  ...STAT_NAMES,
  spAttack: "特攻",
  spDefense: "特防"
};

function escapeHtml(value) {
  return String(value ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#039;");
}

function cleanPokedexText(value) {
  return String(value ?? "")
    .replace(/<!--.*?(?:-->|$)/gs, "")
    .replace(/\{\|[\s\S]*?\|\}/g, "")
    .replace(/\{\{tt\|([^|}]+)(?:\|[^{}]*)?\}\}/gi, "$1")
    .replace(/\{\{[^{}]*\}\}/g, "")
    .replace(/\[\[(?:File|Image|文件|檔案|图像|圖像|Category|分类|分類):[^\]]*\]\]/gi, "")
    .replace(/\[\[[^|\]]+\|([^\]]+)\]\]/g, "$1")
    .replace(/\[\[([^\]]+)\]\]/g, "$1")
    .replace(/<br\s*\/?>/gi, " ")
    .replace(/<[^>]+>/g, "")
    .replace(/^[|!]\S*/gm, "")
    .replace(/\s+/g, " ")
    .trim();
}

function formatNumber(value) {
  return new Intl.NumberFormat("zh-CN").format(Number(value) || 0);
}

function formatCountdown(totalSeconds) {
  const seconds = Math.max(0, Number(totalSeconds) || 0);
  const minutes = Math.floor(seconds / 60);
  const remainingSeconds = Math.floor(seconds % 60);
  return [
    String(minutes).padStart(2, "0"),
    String(remainingSeconds).padStart(2, "0")
  ].join(":");
}

function dexLabel(card) {
  return `NO.${String(card.nationalDex || 0).padStart(4, "0")}`;
}

function cardName(card) {
  return card.cardTitle || card.name || card.names?.zh || "未知宝可梦";
}

const FORM_CODE_REGIONS = {
  alola: "阿罗拉",
  galar: "伽勒尔",
  hisui: "洗翠",
  paldea: "帕底亚"
};
const POKEMON_IMAGE_CACHE_VERSION = "thumb-4";

function normalizeFormText(value) {
  return String(value || "")
    .trim()
    .replace(/亞/g, "亚")
    .replace(/羅/g, "罗")
    .replace(/爾/g, "尔")
    .replace(/歐/g, "欧")
    .replace(/鎧/g, "铠")
    .replace(/島/g, "岛")
    .replace(/樣子/g, "样子")
    .replace(/\s+/g, " ");
}

function cardFormLabel(card) {
  if (card?.isGigantamax) {
    const style = normalizeFormText(card.form)
      .match(/[（(]([^）)]+)[）)]/)?.[1]
      ?.trim();
    return style ? `超极巨化 · ${style}` : "超极巨化";
  }
  if (card?.isMegaEvolution) return "超级进化";
  const formCode = normalizeFormText(card?.formCode);
  const form = normalizeFormText(card?.form);
  if (!formCode || formCode === "default" || !form || form === "默认") {
    return "";
  }
  const formRegion = normalizeFormText(
    card?.formRegion || FORM_CODE_REGIONS[formCode]
  );
  if (!formRegion) return form;
  const detail = form
    .replace(formRegion, "")
    .replace(/^的?样子$/, "")
    .replace(/^[（(](.+?)[）)]$/, "$1")
    .replace(/^一般形态$/, "")
    .trim();
  const regionalDetail = detail ? `（${detail}）` : "";
  return `${formRegion}的样子${regionalDetail}`;
}

function cardDisplayName(card) {
  if (card?.isGigantamax || card?.isMegaEvolution) {
    return cardName(card);
  }
  const formLabel = cardFormLabel(card);
  return formLabel ? `${cardName(card)}（${formLabel}）` : cardName(card);
}

function pokemonArtworkSource(card) {
  if (card?.shiny && card?.shinyImage) return card.shinyImage;
  return card?.homeImage || card?.image || null;
}

function versionedPokemonImageUrl(value) {
  const raw = String(value || "").trim();
  if (!raw) return "";
  try {
    const url = new URL(raw, window.location.href);
    if (
      url.origin !== window.location.origin
      || !url.pathname.startsWith("/api/pokemon-images/")
    ) {
      return raw;
    }
    if (!url.searchParams.has("v")) {
      url.searchParams.set("v", POKEMON_IMAGE_CACHE_VERSION);
    }
    return `${url.pathname}${url.search}${url.hash}`;
  } catch {
    return raw;
  }
}

function pokemonImage(card, { full = false } = {}) {
  const source = pokemonArtworkSource(card);
  return versionedPokemonImageUrl(
    (full ? source?.url : source?.thumbUrl || source?.url) || ""
  );
}

function pokemonImageIsPixelArt(card) {
  const source = pokemonArtworkSource(card);
  const sourceType = String(source?.source || "").toLowerCase();
  const gallery = String(source?.gallery || "");
  return sourceType.includes("sprite") || /游戏形象|游戏精灵/.test(gallery);
}

function pokemonImageClassName(card, baseClass) {
  return `${baseClass}${pokemonImageIsPixelArt(card) ? " is-pixel-art" : ""}`;
}

function cardArtworkMeta(card) {
  const source = card?.shiny && card?.shinyImage
    ? card.shinyImage
    : card?.homeImage || card?.image;
  const artwork = card?.artwork || {};
  const generationLabel =
    card?.artGenerationLabel ||
    artwork.generationLabel ||
    source?.artGenerationLabel ||
    "未标注";
  const gallery =
    card?.artGallery ||
    artwork.gallery ||
    source?.gallery ||
    "52poke";
  const explicitLabel = card?.artworkLabel || artwork.label;
  return {
    generation: Number(card?.artGeneration ?? artwork.generation ?? source?.artGeneration) || null,
    generationLabel,
    gallery,
    label: explicitLabel || `${gallery} · ${generationLabel}`,
    shortLabel: card?.artworkId === "home" || gallery === "Pokémon HOME"
      ? "HOME 跨世代"
      : (artwork.shortLabel || generationLabel)
  };
}

function packTierMeta(pack) {
  const tierId = PACK_TIER_META[pack?.packTier]
    ? pack.packTier
    : pack?.minimumRarity
      ? "great"
      : "poke";
  return { id: tierId, ...PACK_TIER_META[tierId] };
}

function packCoverMode(pack) {
  if (pack?.kind === "region") return "region";
  if (pack?.kind === "type") return "type";
  return "ball";
}

function ballIconMarkup(tier) {
  return `
    <span class="ball-icon ball-icon--${tier.ball}" aria-hidden="true">
      <span class="ball-icon__band"></span>
      <span class="ball-icon__mark"></span>
      <span class="ball-icon__core"></span>
      <span class="ball-icon__shine"></span>
    </span>
  `;
}

function packIconMarkup(kind, id) {
  const bodies = kind === "region" ? REGION_ICON_BODIES : TYPE_ICON_BODIES;
  const safeId = bodies[id] ? id : kind === "region" ? "kanto" : "normal";
  return `
    <svg class="pack-icon pack-icon--${kind} pack-icon--${safeId}"
      viewBox="0 0 64 64" fill="none" stroke="currentColor" stroke-width="3"
      stroke-linecap="round" stroke-linejoin="round"
      aria-hidden="true" focusable="false">
      ${bodies[safeId]}
    </svg>
  `;
}

function packCoverMarkup(pack, variant = "stage") {
  const mode = packCoverMode(pack);
  const tier = packTierMeta(pack);
  const tierClass = mode === "ball" ? ` pack-cover--tier-${tier.id}` : "";
  const coverUrl = ["theme", "event"].includes(pack.kind) ? pokemonImage(pack.cover) : "";
  const featureClass = coverUrl ? " pack-cover--feature" : "";
  let inner = "";

  if (mode === "region") {
    const regionId = pack.filters?.regions?.[0] || pack.id.replace(/^region-/, "");
    inner = `
      <span class="pack-cover__halo" aria-hidden="true"></span>
      <span class="region-emblem" style="--cover-accent:${pack.accent};--cover-glow:${pack.glow}">
        ${packIconMarkup("region", regionId)}
      </span>
    `;
  } else if (mode === "type") {
    const typeId = pack.filters?.types?.[0] || "normal";
    const type = typeMeta(typeId);
    inner = `
      <span class="pack-cover__halo" aria-hidden="true"></span>
      <span class="type-emblem" style="--cover-accent:${type.color};--cover-type-ink:${type.ink};--cover-glow:${pack.glow}">
        ${packIconMarkup("type", typeId)}
      </span>
    `;
  } else {
    inner = `
      <span class="pack-cover__halo" aria-hidden="true"></span>
      ${coverUrl ? `
        <img class="${pokemonImageClassName(pack.cover, "pack-cover__mascot")}" src="${escapeHtml(coverUrl)}"
          alt="" data-pokemon-image loading="${["market", "tray"].includes(variant) ? "lazy" : "eager"}"
          fetchpriority="${["market", "tray"].includes(variant) ? "low" : "high"}" decoding="async">
      ` : ""}
      ${ballIconMarkup(tier)}
    `;
  }

  return `
    <span class="pack-cover pack-cover--${variant} pack-cover--${mode}${tierClass}${featureClass}" aria-hidden="true">
      ${inner}
    </span>
  `;
}

function revealTier(rarity) {
  if (["UR", "XR", "PR"].includes(rarity)) return "nova";
  if (["SSR", "EVENT"].includes(rarity)) return "bloom";
  if (rarity === "SR") return "flip";
  return "rise";
}

const RESULT_CEREMONIES = {
  SSR: { theme: "gold", duration: 3000, cardDelay: 720, holdReadyDelay: 2450 },
  UR: { theme: "holo", duration: 3300, cardDelay: 840, holdReadyDelay: 2750 },
  XR: { theme: "holo", duration: 3700, cardDelay: 1020, holdReadyDelay: 3150 },
  PR: { theme: "prism", duration: 4050, cardDelay: 1140, holdReadyDelay: 3500 }
};

function resultCeremonyMeta(rarity) {
  return RESULT_CEREMONIES[rarity] || null;
}

function resultCeremonyCardMarkup(rarity) {
  if (!resultCeremonyMeta(rarity)) return "";
  return `
    <span class="result-card-backface" aria-hidden="true">
      <span>POKÉMON</span>
      <b>${escapeHtml(rarity)}</b>
      <small>CARD PACKS</small>
    </span>
    <span class="result-foil-skin" aria-hidden="true"><i></i></span>
    <span class="result-twinkles" aria-hidden="true">${"<i></i>".repeat(16)}</span>
  `;
}

function clearResultCeremony() {
  clearTimeout(ui.resultRevealTimer);
  ui.resultRevealTimers.forEach((timer) => clearTimeout(timer));
  ui.resultRevealTimers = [];
  ui.resultHoldPending = false;
  cancelResultDetails();
  const resultPage = $('[data-page="result"]');
  resultPage?.classList.remove(
    "is-revealing",
    "is-high-ceremony",
    "is-ceremony-holding"
  );
  const ceremony = $("#resultCeremony");
  if (ceremony) ceremony.className = "result-ceremony";
  const mount = $("#resultCardMount");
  mount?.classList.remove(
    "is-awaiting-ceremony",
    "is-card-live",
    "is-ceremony-holding"
  );
  mount?.querySelector(".result-card-backface")?.remove();
  mount?.querySelector(".result-foil-skin")?.remove();
  mount?.querySelector(".result-twinkles")?.remove();
  const holdHint = $("#resultCardHoldHint");
  const holdSurface = $("#resultCardHoldSurface");
  if (holdHint) holdHint.hidden = true;
  if (holdSurface) holdSurface.hidden = true;
  const againButton = $("#againButton");
  if (againButton) againButton.disabled = false;
  const pendingReward = ui.resultPendingLevelReward;
  ui.resultPendingLevelReward = null;
  if (pendingReward) {
    scheduleLevelRewardPopup(pendingReward, 120);
  }
}

function cancelResultDetails() {
  if (typeof ui.resultDetailCancel === "function") {
    ui.resultDetailCancel();
  }
  ui.resultDetailCancel = null;
}

function resultDetailsPlaceholderMarkup() {
  return `
    <div class="result-details-placeholder" aria-live="polite">
      <span></span><span></span><span></span>
      <small>正在整理六维数据</small>
    </div>
  `;
}

function scheduleResultDetails(card, { delay = 0 } = {}) {
  cancelResultDetails();
  const instanceId = card.instanceId;
  let frame = 0;
  let idle = 0;
  let delayTimer = 0;
  let timeout = 0;
  let settled = false;
  const render = () => {
    if (
      settled
      || store.state.currentCard?.instanceId !== instanceId
      || ui.resultCards[ui.resultCardIndex]?.instanceId !== instanceId
    ) {
      return;
    }
    settled = true;
    ui.resultDetailCancel = null;
    $("#resultIvPanel").innerHTML = resultStatRadarsMarkup(card);
    $("#resultFacts").innerHTML = resultBriefMarkup(card);
    scheduleResultRadarPaint();
  };
  const onIdle = () => {
    idle = 0;
    frame = requestAnimationFrame(render);
  };
  const schedule = () => {
    if ("requestIdleCallback" in window) {
      idle = window.requestIdleCallback(onIdle, { timeout: 180 });
    } else {
      timeout = window.setTimeout(onIdle, 32);
    }
  };
  ui.resultDetailCancel = () => {
    settled = true;
    if (delayTimer) clearTimeout(delayTimer);
    if (frame) cancelAnimationFrame(frame);
    if (idle && "cancelIdleCallback" in window) {
      window.cancelIdleCallback(idle);
    }
    if (timeout) clearTimeout(timeout);
  };
  if (delay > 0) {
    delayTimer = window.setTimeout(schedule, delay);
  } else {
    schedule();
  }
}

function rarityBadge(code) {
  const rarity = rarityMeta(code);
  return `
    <span class="rarity-badge rarity-badge--${escapeHtml(code)}"
      style="--rarity:${rarity.accent};--rarity-glow:${rarity.glow}">
      <b>${escapeHtml(code)}</b>
      <small>${escapeHtml(rarity.name)}</small>
    </span>
  `;
}

function typeBadges(card) {
  return (card.types || []).map((typeId) => {
    const meta = typeMeta(typeId);
    return `<span class="type-badge" style="--type-color:${meta.color};--type-ink:${meta.ink}">${escapeHtml(meta.name)}</span>`;
  }).join("");
}

function cardNatureName(card) {
  return card.natureName || card.nature?.name || "—";
}

function cardAbilityName(card) {
  if (card.abilityName) return card.abilityName;
  if (typeof card.ability === "string") return card.ability;
  return card.ability?.name || "—";
}

function variantSealsMarkup(card) {
  return [
    card.shiny
      ? '<span class="variant-seal variant-seal--shiny">异色</span>'
      : "",
    card.foil
      ? '<span class="variant-seal variant-seal--foil">闪光</span>'
      : ""
  ].join("");
}

function typeIconMarkup(card) {
  const types = card.types?.length ? card.types : [card.type || "normal"];
  return `
    <span class="card-type-icons" aria-label="${escapeHtml(
      types.map((typeId) => typeMeta(typeId).name).join(" / ")
    )}">
      ${types.map((typeId) => {
        const meta = typeMeta(typeId);
        const shortName = meta.name.length > 2 ? meta.name.slice(0, 1) : meta.name;
        return `
          <span class="card-type-icon" title="${escapeHtml(meta.name)}"
            style="--type-color:${meta.color};--type-ink:${meta.ink}">
            ${escapeHtml(shortName)}
          </span>
        `;
      }).join("")}
    </span>
  `;
}

function perfectDots(count) {
  if (count === null || count === undefined) {
    return '<span class="perfect-dots perfect-dots--unknown">VI 来源未公开</span>';
  }
  return `
    <span class="perfect-dots" aria-label="${count} 项满个体值">
      ${[0, 1, 2, 3, 4, 5].map((index) =>
        `<i class="${index < count ? "is-filled" : ""}"></i>`
      ).join("")}
    </span>
  `;
}

function hydrateIcons(root = document) {
  $$("[data-icon]", root).forEach((element) => {
    if (element.querySelector("svg")) return;
    element.innerHTML = `
      <svg viewBox="0 0 24 24" fill="none" stroke="currentColor"
        stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"
        aria-hidden="true">${iconPath(element.dataset.icon)}</svg>
    `;
  });
}

function showToast(message, tone = "default", duration = 2600) {
  const toast = $("#toast");
  toast.textContent = message;
  toast.dataset.tone = tone;
  toast.classList.add("is-visible");
  clearTimeout(showToast.timer);
  showToast.timer = setTimeout(
    () => toast.classList.remove("is-visible"),
    duration
  );
}

function cacheCards(cards) {
  for (const card of cards || []) {
    if (card?.instanceId) ui.cards.set(card.instanceId, card);
  }
}

function preloadCardArtwork(card) {
  const source = pokemonImage(card);
  if (!source) return Promise.resolve();
  const cached = ui.cardArtworkPreloads.get(source);
  if (cached) return cached;
  const preload = new Promise((resolve) => {
    const image = new Image();
    let settled = false;
    const complete = () => {
      if (settled) return;
      settled = true;
      clearTimeout(timer);
      resolve();
    };
    const finish = () => {
      if (settled) return;
      try {
        const decoded = image.decode?.();
        if (decoded?.then) {
          decoded.then(complete, complete);
        } else {
          complete();
        }
      } catch {
        complete();
      }
    };
    const timer = setTimeout(complete, CARD_ART_PRELOAD_TIMEOUT);
    image.decoding = "async";
    image.onload = finish;
    image.onerror = finish;
    image.src = source;
  });
  ui.cardArtworkPreloads.set(source, preload);
  if (ui.cardArtworkPreloads.size > 80) {
    ui.cardArtworkPreloads.delete(ui.cardArtworkPreloads.keys().next().value);
  }
  return preload;
}

function cardMarkup(card, options = {}) {
  cacheCards([card]);
  const rarity = rarityMeta(card.rarity);
  const type = typeMeta(card.types?.[0] || card.type);
  const mini = Boolean(options.mini);
  const staticCard = Boolean(options.static);
  const tag = staticCard ? "div" : "button";
  const isMega = Boolean(card.isMegaEvolution);
  const isGigantamax = Boolean(card.isGigantamax);
  const artwork = cardArtworkMeta(card);
  const showArtworkGeneration = Boolean(options.showArtworkGeneration);
  const variantClasses = [
    card.shiny ? "is-shiny" : "",
    card.foil ? "is-foil" : "",
    isMega ? "is-mega" : "",
    isGigantamax ? "is-gigantamax" : ""
  ].filter(Boolean).join(" ");
  const interaction = staticCard
    ? `class="collector-card collector-card--${mini ? "mini" : "full"} rarity-${escapeHtml(card.rarity)} ${variantClasses}"`
    : `class="collector-card collector-card--${mini ? "mini" : "full"} rarity-${escapeHtml(card.rarity)} ${variantClasses}"
      type="button" data-card-open="${escapeHtml(card.instanceId)}"`;
  const isNew = card.isNew ? '<span class="new-stamp">NEW</span>' : "";
  const eventSystem = card.fixedStats?.system === "champions-training-points"
    ? `能力点 ${card.fixedStats.total}`
    : null;
  const statPrimary = card.finalStats
    ? `能力值 ${formatNumber(card.finalStatTotal)}`
    : eventSystem || "来源固定卡牌";
  const levelCopy = card.level
    ? `Lv.${card.level}`
    : card.fixedLevel
      ? `Lv.${card.fixedLevel}`
      : card.levelText && card.levelText !== "--"
        ? `Lv.${escapeHtml(card.levelText)}`
        : "活动记录";
  const imageUrl = pokemonImage(card);
  const imageMarkup = imageUrl
    ? `<img class="${pokemonImageClassName(card, "card-photo")}" src="${escapeHtml(imageUrl)}"
        alt="${escapeHtml(cardName(card))}${card.shiny && card.shinyImage ? "异色" : ""}官方形象" data-pokemon-image
        loading="${mini ? "lazy" : "eager"}"
        fetchpriority="${mini ? "low" : "high"}" decoding="async">`
    : "";

  return `
    <${tag} ${interaction}
      style="--rarity:${rarity.accent};--rarity-glow:${rarity.glow};--type:${type.color};--type-ink:${type.ink}">
      <span class="card-grain" aria-hidden="true"></span>
      <span class="card-sheen" aria-hidden="true"></span>
      <span class="card-topline">
        <span>${dexLabel(card)}</span>
        ${rarityBadge(card.rarity)}
      </span>
      <span class="card-art">
        ${showArtworkGeneration ? `
          <span class="card-artwork-generation" title="立绘来源：${escapeHtml(artwork.label)}">
            ${escapeHtml(artwork.shortLabel)}
          </span>
        ` : ""}
        ${imageMarkup}
        ${typeIconMarkup(card)}
        ${isNew}
        <span class="card-variant-seals">${variantSealsMarkup(card)}</span>
        ${isMega ? '<span class="card-mega-mark"><b>MEGA</b><small>EVOLUTION</small></span>' : ""}
        ${isGigantamax ? '<span class="card-gigantamax-mark"><b>G-MAX</b><small>GIGANTAMAX</small></span>' : ""}
      </span>
      <span class="card-copy">
        <span class="card-title-row">
          <span>
            <small>${escapeHtml(card.names?.en || "")}</small>
            <strong>${escapeHtml(cardName(card))}</strong>
          </span>
          <span class="card-form">${escapeHtml(cardFormLabel(card) || card.region || "")}</span>
        </span>
        <span class="card-tags">${typeBadges(card)}</span>
        <span class="card-companion-line">
          <span>性格 ${escapeHtml(cardNatureName(card))}</span>
          <span>特性 ${escapeHtml(cardAbilityName(card))}</span>
          ${showArtworkGeneration ? "" : `<span>立绘 ${escapeHtml(artwork.shortLabel)}</span>`}
        </span>
        <span class="card-quick-stats">
          <span><b>${levelCopy}</b><small>等级</small></span>
          <span><b>${escapeHtml(card.rarity)}</b><small>稀有度</small></span>
          <span><b>${formatNumber(card.potentialScore || 0).replace(/^0$/, "—")}</b><small>潜力</small></span>
        </span>
        <span class="card-footline">
          <span>${perfectDots(card.perfectIVCount)}</span>
          <small>${escapeHtml(statPrimary)}</small>
          ${options.showFavorite && card.instanceId ? `
            <button class="card-inline-favorite ${card.favorite ? "is-active" : ""}"
              type="button" id="favoriteButton" data-favorite-toggle="${escapeHtml(card.instanceId)}"
              aria-label="${card.favorite ? "取消收藏这张卡" : "收藏这张卡"}"
              aria-pressed="${Boolean(card.favorite)}">
              <span data-icon="heart"></span>
              <b>${card.favorite ? "已收藏" : "收藏"}</b>
            </button>
          ` : ""}
        </span>
      </span>
    </${tag}>
  `;
}

function settingStyle(pack) {
  return `--pack-accent:${pack.accent};--pack-deep:${pack.accentDeep};--pack-glow:${pack.glow}`;
}

function packChipStructure(pack) {
  const cover = pack.cover || {};
  return [
    pack.id,
    pack.kind,
    pack.packTier,
    pack.filters?.regions?.[0] || "",
    pack.filters?.types?.[0] || "",
    pack.accent,
    pack.glow,
    cover.artworkId || cover.cardId || cover.speciesId || cover.thumbUrl || ""
  ].join(":");
}

function packChipMarkup(pack) {
  const active = pack.id === store.state.activePackId;
  return `
    <button class="pack-chip ${active ? "is-active" : ""}"
      type="button" data-select-pack="${escapeHtml(pack.id)}"
      data-pack-structure="${escapeHtml(packChipStructure(pack))}"
      style="${settingStyle(pack)}"
      aria-pressed="${active}"
      aria-label="选择${escapeHtml(pack.name)}，${pack.unlimited ? "无限开启" : `持有 ${pack.inventory} 包`}"
      title="${escapeHtml(pack.name)}">
      <span class="pack-chip__art">
        ${packCoverMarkup(pack, "tray")}
        <b class="pack-chip__count">${pack.unlimited ? "∞" : formatNumber(pack.inventory)}</b>
      </span>
      <span class="pack-chip__copy">
        <strong>${escapeHtml(pack.name)}</strong>
        <small>${pack.unlimited ? "常驻开放" : `持有 ${formatNumber(pack.inventory)} 包`}</small>
      </span>
    </button>
  `;
}

function syncPackChip(chip, pack) {
  const active = pack.id === store.state.activePackId;
  chip.classList.toggle("is-active", active);
  chip.setAttribute("aria-pressed", String(active));
  chip.setAttribute(
    "aria-label",
    `选择${pack.name}，${pack.unlimited ? "无限开启" : `持有 ${pack.inventory} 包`}`
  );
  chip.title = pack.name;
  chip.style.cssText = settingStyle(pack);
  const count = chip.querySelector(".pack-chip__count");
  if (count) {
    count.textContent = pack.unlimited ? "∞" : formatNumber(pack.inventory);
  }
  const name = chip.querySelector(".pack-chip__copy strong");
  if (name) name.textContent = pack.name;
  const inventory = chip.querySelector(".pack-chip__copy small");
  if (inventory) {
    inventory.textContent = pack.unlimited
      ? "常驻开放"
      : `持有 ${formatNumber(pack.inventory)} 包`;
  }
}

function scrollToPackChip(chip, { animate = true } = {}) {
  const container = $("#packSelector");
  if (!container || !chip) return;
  const left = chip.offsetLeft
    - (container.clientWidth - chip.offsetWidth) / 2;
  const maximum = Math.max(0, container.scrollWidth - container.clientWidth);
  container.scrollTo({
    left: Math.max(0, Math.min(maximum, left)),
    behavior: animate && !window.matchMedia("(prefers-reduced-motion: reduce)").matches
      ? "smooth"
      : "auto"
  });
}

function renderPackSelector() {
  const selectable = store.selectablePacks();
  const container = $("#packSelector");
  const existing = new Map(
    [...container.children].map((chip) => [
      chip.dataset.selectPack,
      chip
    ])
  );
  const nextChips = [];
  let structureChanged = false;

  for (const pack of selectable) {
    const signature = packChipStructure(pack);
    let chip = existing.get(pack.id);
    existing.delete(pack.id);
    if (!chip || chip.dataset.packStructure !== signature) {
      const template = document.createElement("template");
      template.innerHTML = packChipMarkup(pack).trim();
      chip = template.content.firstElementChild;
      structureChanged = true;
    }
    syncPackChip(chip, pack);
    nextChips.push(chip);
  }

  const nextOrder = selectable.map((pack) => pack.id).join("|");
  const orderChanged = container.dataset.packOrder !== nextOrder;
  if (structureChanged || existing.size || orderChanged) {
    const fragment = document.createDocumentFragment();
    nextChips.forEach((chip) => fragment.append(chip));
    const previousScroll = container.scrollLeft;
    container.replaceChildren(fragment);
    container.dataset.packOrder = nextOrder;
    container.scrollLeft = Math.min(
      previousScroll,
      Math.max(0, container.scrollWidth - container.clientWidth)
    );
  }
  requestAnimationFrame(updatePackScrollControls);

  const activeChip = container.querySelector(".pack-chip.is-active");
  if (!activeChip) {
    ui.packSelectorScrollId = null;
    return;
  }
  if (ui.packSelectorScrollId !== store.state.activePackId || structureChanged) {
    const shouldAnimate = ui.packSelectorScrollId !== null;
    ui.packSelectorScrollId = store.state.activePackId;
    requestAnimationFrame(() => {
      scrollToPackChip(activeChip, { animate: shouldAnimate });
    });
  }
}

function renderActivePack() {
  const pack = store.activePack;
  if (!pack) return;
  const object = $("#packObject");
  object.style.cssText = settingStyle(pack);
  $("#packSeries").textContent = pack.series;
  $("#packEdition").textContent = pack.edition;
  $("#packKicker").textContent = pack.kicker;
  $("#packName").textContent = pack.name;
  $("#packTagline").textContent = pack.tagline;
  $("#packPrice").textContent = pack.unlimited
    ? "基础卡包 · 无限开启"
    : `持有 ${formatNumber(pack.inventory)} 包`;
  $("#openPackLabel").textContent = pack.unlimited
    ? "开启基础卡包"
    : `撕开封条 · ${formatNumber(pack.inventory)}`;
  $("#packHint").textContent = "从卡包顶端向下拖动，或直接点击开包";
  $("#openPackButton").disabled = !pack.unlimited && pack.inventory <= 0;
  $("#packCoverMount").innerHTML = packCoverMarkup(pack);
}

function renderPersistentChrome() {
  const user = store.user;
  const stats = store.stats;
  const levelNeed = user.xpNeeded || 10;
  $("#levelValue").textContent = `Lv.${user.level}`;
  $("#levelNumber").textContent = user.level;
  $("#levelProgressText").textContent = `${formatNumber(user.xp)} / ${formatNumber(levelNeed)} XP`;
  $("#levelProgressBar").style.width = `${Math.min(100, (user.xp / levelNeed) * 100)}%`;
  $("#topLevelValue").textContent = `Lv.${user.level}`;
  $("#topLevelXp").textContent = `${formatNumber(user.xp)} / ${formatNumber(levelNeed)} XP`;
  const recordTarget = Number(store.state.bootstrap?.source?.speciesRecords) || 1025;
  $("#sidebarDexCount").textContent = `${formatNumber(stats.uniqueSpecies)} / ${formatNumber(recordTarget)}`;
  $("#sidebarDexBar").style.width = `${Math.min(100, (stats.uniqueSpecies / recordTarget) * 100)}%`;
  $("#sidebarRarest").textContent = stats.bestRarity
    ? `最高稀有度 ${stats.bestRarity} · ${rarityMeta(stats.bestRarity).name}`
    : "等待第一张卡牌";
  $("#soundButton").dataset.sound = store.state.soundEnabled ? "on" : "off";
  $("#soundButton").setAttribute(
    "aria-label",
    store.state.soundEnabled ? "关闭音效" : "开启音效"
  );
  $("#soundButton").innerHTML = `<span data-icon="${store.state.soundEnabled ? "sound" : "mute"}"></span>`;
  hydrateIcons($("#soundButton"));
}

function renderChrome() {
  renderPersistentChrome();
  renderPackSelector();
  renderActivePack();
}

function renderShopCountdown() {
  const shop = store.state.bootstrap?.shop;
  if (!shop) return;
  $("#shopTimer").textContent = formatCountdown(shop.secondsUntilReset);
  $("#dailyTimer").textContent =
    `领取 ${shop.claimedCount} / ${shop.offers.length} · 下次刷新 ${formatCountdown(shop.secondsUntilReset)}`;
}

function renderMarketSummary() {
  const shop = store.state.bootstrap.shop;
  const packs = store.state.bootstrap.packs;
  const ownedCount = packs.reduce((total, pack) => total + pack.inventory, 0);
  renderShopCountdown();
  $("#ownedPackSummary").textContent =
    `领取 ${shop.claimedCount} / ${shop.offers.length} · 库存 ${formatNumber(ownedCount)} 包`;
}

function shopOfferCard(packId) {
  return $$("[data-shop-offer-card]").find(
    (card) => card.dataset.shopOfferCard === packId
  ) || null;
}

function syncShopOfferCard(offer) {
  if (!offer) return;
  const card = shopOfferCard(offer.packId);
  if (!card) return;
  const pending = ui.shopClaimPending.has(offer.packId);
  card.querySelector(".market-pack__meta span").textContent =
    `持有 ${formatNumber(offer.pack.inventory)} 包`;
  const button = card.querySelector("[data-claim-shop-offer]");
  if (!button) return;
  button.disabled = Boolean(
    offer.claimed || pending
  );
  if (pending) {
    button.setAttribute("aria-busy", "true");
    button.innerHTML = "<span>已加入库存</span><small>正在同步</small>";
  } else {
    button.removeAttribute("aria-busy");
    button.innerHTML = offer.claimed
      ? "<span>本期已领取</span><small>已加入库存</small>"
      : `<span>免费领取</span><small>+${formatNumber(offer.quantity || 1)} 包</small>`;
  }
}

function renderMarket() {
  const shop = store.state.bootstrap.shop;
  renderMarketSummary();
  $("#marketGrid").innerHTML = `
    <div class="market-pack-grid shop-offer-grid">
      ${shop.offers.map((offer) => {
        const pack = offer.pack;
        const tier = packTierMeta(pack);
        return `
          <article class="market-pack" style="${settingStyle(pack)}"
            data-shop-offer-card="${escapeHtml(pack.id)}">
            <div class="market-pack__art">
              ${packCoverMarkup(pack, "market")}
              <i class="market-pack__edition">${escapeHtml(pack.edition)}</i>
            </div>
            <div class="market-pack__copy">
              <span>${escapeHtml(offer.reason)} · ${escapeHtml(tier.label)}</span>
              <h4>${escapeHtml(pack.name)}</h4>
              <p>${escapeHtml(pack.description)}</p>
            </div>
            <div class="market-pack__meta">
              <span>持有 ${formatNumber(pack.inventory)} 包</span>
            </div>
            <button class="market-buy-button" type="button"
              data-claim-shop-offer="${escapeHtml(pack.id)}"
              ${offer.claimed ? "disabled" : ""}>
              <span>${offer.claimed ? "本期已领取" : "免费领取"}</span>
              <small>${offer.claimed ? "已加入库存" : `+${formatNumber(offer.quantity || 1)} 包`}</small>
            </button>
          </article>
        `;
      }).join("")}
    </div>
  `;
}

function renderTrophies() {
  const stats = store.stats;
  const trophies = store.state.bootstrap.trophies;
  const unlocked = trophies.filter((trophy) => trophy.unlocked).length;
  const maxed = trophies.filter((trophy) => trophy.maxed).length;
  $("#trophyUnlocked").textContent = `${unlocked} / ${trophies.length}`;
  $("#trophyUnlockSummary").textContent = `已解锁勋章 · ${maxed} 项满阶`;
  $("#totalPulls").textContent = formatNumber(stats.totalPulls);
  $("#totalCards").textContent = formatNumber(stats.totalCards);
  $("#bestRarity").textContent = stats.bestRarity || "—";
  $("#currentStreak").textContent = formatNumber(store.user.streak);
  $("#trophyList").innerHTML = trophies.map((trophy) => {
    const percentage = Number(trophy.tierProgress || 0);
    const levelLabel = trophy.maxed ? "MAX" : `Lv.${trophy.level}`;
    const statusLabel = trophy.maxed
      ? "MAX LEVEL"
      : trophy.level
        ? `LEVEL ${trophy.level} / ${trophy.maxLevel}`
        : `LOCKED · ${trophy.maxLevel} TIERS`;
    const tierHint = trophy.maxed
      ? "已达最高阶"
      : `下一阶 ${formatNumber(trophy.target)}`;
    return `
      <article class="trophy-card ${trophy.unlocked ? "is-unlocked" : ""} ${trophy.maxed ? "is-maxed" : ""}">
        <div class="trophy-medallion">
          <span data-icon="${escapeHtml(trophy.icon)}"></span>
          <i>${escapeHtml(levelLabel)}</i>
        </div>
        <div class="trophy-card__copy">
          <span>${statusLabel}</span>
          <h3>${escapeHtml(trophy.name)}</h3>
          <p>${escapeHtml(trophy.description)}</p>
          <div class="trophy-progress">
            <i style="width:${percentage}%"></i>
          </div>
          <small class="trophy-tier-copy">${tierHint}</small>
        </div>
        <strong>${formatNumber(trophy.progress)}<small> / ${formatNumber(trophy.target)}</small></strong>
      </article>
    `;
  }).join("");
  hydrateIcons($("#trophyList"));
}

function renderBinderFilters() {
  const typeContainer = $("#typeFilters");
  const rarityContainer = $("#rarityFilters");
  if (!typeContainer.children.length) {
    const typeButtons = [
      { id: "", name: "全部属性" },
      ...TYPE_ORDER.map((typeId) => ({ id: typeId, name: TYPES[typeId].name }))
    ];
    typeContainer.innerHTML = typeButtons.map((type) => `
      <button type="button" class="filter-chip"
        data-type-filter="${escapeHtml(type.id)}"
        aria-pressed="false">
        ${type.id ? `<i style="background:${TYPES[type.id].color}"></i>` : ""}
        ${escapeHtml(type.name)}
      </button>
    `).join("");
  }
  if (!rarityContainer.children.length) {
    const rarityButtons = [
      { id: "", name: "全部稀有度" },
      ...RARITY_ORDER.map((code) => ({ id: code, name: code }))
    ];
    rarityContainer.innerHTML = rarityButtons.map((rarity) => `
      <button type="button" class="filter-chip"
        data-rarity-filter="${escapeHtml(rarity.id)}"
        aria-pressed="false">
        ${escapeHtml(rarity.name)}
      </button>
    `).join("");
  }
  $$("[data-type-filter]", typeContainer).forEach((button) => {
    const active = button.dataset.typeFilter === ui.binderFilters.type;
    button.classList.toggle("is-active", active);
    button.setAttribute("aria-pressed", String(active));
  });
  $$("[data-rarity-filter]", rarityContainer).forEach((button) => {
    const active = button.dataset.rarityFilter === ui.binderFilters.rarity;
    button.classList.toggle("is-active", active);
    button.setAttribute("aria-pressed", String(active));
  });
}

function invalidateBinderCache() {
  ui.binderCache.clear();
  ui.binderRequestId += 1;
  ui.binderView.key = "";
}

function binderFilterKey(filters = ui.binderFilters) {
  return JSON.stringify(filters);
}

function bindCollectionFilterButtons() {
  const activeFilter = ui.binderFilters.favorite
    ? "favorites"
    : ui.binderFilters.shiny
      ? "shiny"
      : ui.binderFilters.foil
        ? "foil"
        : "all";
  $$("[data-collection-filter]").forEach((button) => {
    const active = button.dataset.collectionFilter === activeFilter;
    button.classList.toggle("is-active", active);
    button.setAttribute("aria-pressed", String(active));
  });
}

function resetBinderFilters() {
  clearTimeout(ui.searchTimer);
  ui.binderFilters = {
    search: "",
    type: "",
    rarity: "",
    favorite: false,
    shiny: false,
    foil: false
  };
  $("#binderSearch").value = "";
  renderBinderFilters();
  bindCollectionFilterButtons();
}

function mergeBinderCards(existing, incoming) {
  const merged = [];
  const seen = new Set();
  for (const card of [...existing, ...incoming]) {
    const instanceId = card?.instanceId;
    if (!instanceId || seen.has(instanceId)) continue;
    seen.add(instanceId);
    merged.push(card);
  }
  return merged;
}

function updateBinderPagination() {
  const footer = $("#binderPagination");
  if (!footer) return;
  const view = ui.binderView;
  footer.hidden = !view.total;
  $("#binderLoadedCount").textContent = view.total
    ? `已显示 ${formatNumber(view.cards.length)} / ${formatNumber(view.total)} 张`
    : "";
  const button = $("#binderLoadMore");
  button.hidden = !view.hasMore;
  button.disabled = view.loading;
  button.textContent = view.loading ? "读取中…" : "加载更多卡牌";
}

function emptyBinderMarkup(title, copy, action = "home") {
  const hasFilters = Boolean(
    ui.binderFilters.search
    || ui.binderFilters.type
    || ui.binderFilters.rarity
    || ui.binderFilters.favorite
    || ui.binderFilters.shiny
    || ui.binderFilters.foil
  );
  return `
    <div class="empty-state">
      <span data-icon="collection"></span>
      <h3>${escapeHtml(title)}</h3>
      <p>${escapeHtml(copy)}</p>
      <button class="secondary-action" type="button"
        ${hasFilters ? 'data-clear-binder-filters' : `data-route="${action}"`}>
        ${hasFilters ? "清除筛选" : "前往开包"}
      </button>
    </div>
  `;
}

function renderBinderLoading({ append = false } = {}) {
  if (!append) {
    $("#binderGrid").innerHTML = emptyBinderMarkup(
      "正在读取卡包记录",
      "图鉴数据会按页加载，请稍候。"
    );
    hydrateIcons($("#binderGrid"));
  }
  updateBinderPagination();
}

function renderBinderPayload(payload, { append = false, filtersKey = "" } = {}) {
  const stats = payload.stats || store.stats;
  const key = filtersKey || binderFilterKey();
  const incoming = Array.isArray(payload.cards) ? payload.cards : [];
  const cards = append && ui.binderView.key === key
    ? mergeBinderCards(ui.binderView.cards, incoming)
    : mergeBinderCards([], incoming);
  ui.binderView = {
    key,
    cards,
    total: Number(payload.total) || 0,
    offset: Number(payload.nextOffset) || cards.length,
    hasMore: Boolean(payload.hasMore),
    loading: false
  };
  $("#binderCount").textContent = formatNumber(stats.uniqueSpecies);
  $("#binderSubtitle").textContent = ui.binderView.total
    ? `共 ${formatNumber(ui.binderView.total)} 张符合条件的卡牌，来自 ${formatNumber(stats.uniqueSpecies)} 种宝可梦。`
    : "每一张卡，都是一次相遇留下的证据。";
  const renderedCards = [];
  for (const card of cards) {
    if (!card?.instanceId || !card?.rarity) {
      console.warn("Skipped malformed binder card", card);
      continue;
    }
    try {
      renderedCards.push(cardMarkup(card, { mini: true }));
    } catch (error) {
      console.error("Failed to render binder card", card.instanceId, error);
    }
  }
  $("#binderGrid").innerHTML = renderedCards.length
    ? renderedCards.join("")
    : emptyBinderMarkup(
      "还没有符合条件的卡牌",
      "调整筛选条件，或回到开包页面完成一次抽取。"
    );
  hydrateIcons($("#binderGrid"));
  updateBinderPagination();
}

async function loadBinder({ force = false, append = false } = {}) {
  renderBinderFilters();
  bindCollectionFilterButtons();
  const filters = { ...ui.binderFilters };
  const filtersKey = binderFilterKey(filters);
  if (append) {
    if (ui.binderView.loading || !ui.binderView.hasMore) return;
    if (ui.binderView.key !== filtersKey) {
      append = false;
    }
  }
  if (!append && ui.binderView.key !== filtersKey) {
    ui.binderView = {
      key: filtersKey,
      cards: [],
      total: 0,
      offset: 0,
      hasMore: false,
      loading: true
    };
    renderBinderLoading();
  }
  const requestId = ++ui.binderRequestId;
  const query = {
    ...filters,
    limit: BINDER_PAGE_SIZE,
    offset: append ? ui.binderView.offset : 0
  };
  const cacheKey = filtersKey;
  const cached = ui.binderCache.get(cacheKey);
  if (!append && !force && cached && Date.now() - cached.at < BINDER_CACHE_TTL) {
    cacheCards(cached.payload.cards);
    renderBinderPayload(cached.payload, { filtersKey });
    return;
  }
  ui.binderView.loading = true;
  updateBinderPagination();
  try {
    const payload = await store.loadCollection(query, {
      includeStats: false,
      append
    });
    if (requestId !== ui.binderRequestId || ui.route !== "binder") return;
    if (!append) {
      ui.binderCache.delete(cacheKey);
      ui.binderCache.set(cacheKey, { at: Date.now(), payload });
      while (ui.binderCache.size > BINDER_CACHE_LIMIT) {
        ui.binderCache.delete(ui.binderCache.keys().next().value);
      }
    }
    cacheCards(payload.cards);
    renderBinderPayload(payload, { append, filtersKey });
  } catch (error) {
    if (requestId === ui.binderRequestId && ui.route === "binder") {
      ui.binderView.loading = false;
      if (!ui.binderView.cards.length) {
        $("#binderGrid").innerHTML = emptyBinderMarkup(
          "图鉴读取失败",
          "服务暂时没有返回数据，请检查网络后重试。"
        );
        hydrateIcons($("#binderGrid"));
      }
      updateBinderPagination();
    }
    throw error;
  } finally {
    if (requestId === ui.binderRequestId) {
      ui.binderView.loading = false;
      updateBinderPagination();
    }
  }
}

function navigate(route, { updateHash = true } = {}) {
  if (!ROUTE_META[route]) route = "home";
  if (route !== "result") {
    clearResultCeremony();
    clearTimeout(ui.levelRewardTimer);
    ui.levelRewardTimer = null;
    const levelDialog = $("#levelRewardDialog");
    if (levelDialog?.open) levelDialog.close();
    $("#resultPackCards").hidden = true;
  }
  ui.route = route;
  document.body.dataset.activeRoute = route;
  stageParticleController.setActive(route === "home" && !document.hidden);
  $$(".page").forEach((page) => {
    const active = page.dataset.page === route;
    page.hidden = !active;
    page.classList.toggle("is-active", active);
  });
  $$("[data-route]").forEach((button) => {
    const active = button.dataset.route === route;
    button.classList.toggle("is-active", active);
    if (active) button.setAttribute("aria-current", "page");
    else button.removeAttribute("aria-current");
  });
  const meta = ROUTE_META[route];
  $("#routeEyebrow").textContent = meta.eyebrow;
  $("#routeTitle").textContent = meta.title;
  if (updateHash) {
    const nextHash = route === "home" ? "" : `#${route}`;
    history.pushState({ route }, "", `${location.pathname}${nextHash}`);
  }
  if (route === "home" && ui.packSelectorDirty) {
    renderChrome();
    ui.packSelectorDirty = false;
  }
  if (route === "binder") {
    loadBinder().catch(handleError);
  }
  if (route === "market") renderMarket();
  if (route === "trophies") renderTrophies();
  window.scrollTo({
    top: 0,
    behavior: route === "result" ? "auto" : "smooth"
  });
}

function detailSection(card, options = {}) {
  const rarity = rarityMeta(card.rarity);
  const sourceLabel =
    card.packName ||
    store.state.bootstrap?.packs.find((pack) => pack.id === card.packId)?.name ||
    POLICY_LABELS[card.generationPolicy] ||
    "卡包记录";
  const profile = card.profile || {};
  const type = typeMeta(card.types?.[0] || card.type);
  const stats = card.finalStats || {};
  const ivs = card.ivs || {};
  const evs = card.evs || {};
  const fixedStats = card.fixedStats?.values || {};
  const baseStats = card.baseStats || profile.baseStats?.values || {};
  const baseStatTotal = profile.baseStats?.total
    || Object.values(baseStats).reduce((total, value) => total + Number(value || 0), 0);
  const abilities = (profile.abilities || []).map((ability) => ability.name).join(" / ") || "未记录";
  const selectedAbility = cardAbilityName(card);
  const selectedNature = cardNatureName(card);
  const shinyLabel = card.shiny ? "异色" : "普通色";
  const foilLabel = card.foil ? "闪光卡面" : "标准卡面";
  const artwork = cardArtworkMeta(card);
  const imageUrl = pokemonImage(card);
  const fullImageUrl = pokemonImage(card, { full: true });
  const obtainedDate = card.obtainedAt && !Number.isNaN(new Date(card.obtainedAt).getTime())
    ? new Intl.DateTimeFormat("zh-CN", {
      year: "numeric",
      month: "2-digit",
      day: "2-digit"
    }).format(new Date(card.obtainedAt))
    : "—";
  const hasGeneratedStats = Boolean(card.finalStats);
  const fixedStatLabel = card.fixedStats?.system === "champions-training-points"
    ? "Champions 能力点"
    : "活动固定能力值";
  const ivTotalCopy = card.ivTotal == null
    ? "—"
    : `${formatNumber(card.ivTotal)} / 186`;
  const evTotalCopy = card.evTotal == null
    ? "—"
    : `${formatNumber(card.evTotal)} / 510`;
  const profileSummary = cleanPokedexText(card.profile?.summary);
  const profileFlavor = cleanPokedexText(card.profile?.flavor);
  return `
    <div class="detail-layout">
      <section class="detail-summary-card rarity-${escapeHtml(card.rarity)} ${card.shiny ? "is-shiny" : ""} ${card.foil ? "is-foil" : ""} ${card.isMegaEvolution ? "is-mega" : ""} ${card.isGigantamax ? "is-gigantamax" : ""}"
        style="--detail-type:${type.color};--detail-type-ink:${type.ink};--detail-rarity:${rarity.accent}">
        <div class="detail-hero">
          ${options.includeCard === false ? "" : `
            <div class="detail-portrait">
              <span class="detail-portrait__dex">${dexLabel(card)}</span>
              ${imageUrl ? `
                <button class="detail-portrait__image-button" type="button"
                  data-image-preview
                  data-image-url="${escapeHtml(fullImageUrl)}"
                  data-image-title="${escapeHtml(cardDisplayName(card))}"
                  data-image-meta="${escapeHtml(`${dexLabel(card)} · ${cardFormLabel(card) || "默认形态"} · ${shinyLabel} · ${foilLabel}`)}"
                  data-image-pixelated="${pokemonImageIsPixelArt(card)}"
                  data-image-shiny="${Boolean(card.shiny && card.shinyImage)}"
                  data-image-foil="${Boolean(card.foil)}"
                  aria-label="查看${escapeHtml(cardDisplayName(card))}大图">
                  <img class="${pokemonImageClassName(card, "detail-portrait__image")}" src="${escapeHtml(imageUrl)}"
                    alt="${escapeHtml(cardDisplayName(card))}${card.shiny && card.shinyImage ? "异色" : ""}官方形象" data-pokemon-image loading="eager" decoding="async">
                  <span class="detail-portrait__zoom" aria-hidden="true">
                    <span data-icon="search"></span>
                  </span>
                </button>
              ` : `<span class="detail-portrait__fallback">${escapeHtml(type.name)}</span>`}
              ${typeIconMarkup(card)}
            </div>
          `}
          <div class="detail-heading detail-identity">
            <div class="detail-titleline">
              <span class="section-kicker">${escapeHtml(sourceLabel)}</span>
              ${card.isMegaEvolution ? '<span class="detail-mega-label">MEGA EVOLUTION</span>' : ""}
              ${card.isGigantamax ? '<span class="detail-gigantamax-label">GIGANTAMAX</span>' : ""}
              ${rarityBadge(card.rarity)}
            </div>
            <h3>${escapeHtml(cardName(card))}</h3>
            <p>${dexLabel(card)} · ${escapeHtml(card.region || "")} · ${escapeHtml(cardFormLabel(card) || "默认形态")}</p>
            ${card.isGigantamax && card.gigantamaxMove ? `
              <p class="detail-gigantamax-move">超极巨招式：${escapeHtml(card.gigantamaxMove)}${card.gigantamaxMoveTypeName ? ` · ${escapeHtml(card.gigantamaxMoveTypeName)}属性` : ""}</p>
            ` : ""}
            <div class="detail-tags">
              ${typeBadges(card)}
              ${(card.tags || []).slice(0, 4).map((tag) =>
                `<span class="record-badge">${escapeHtml(tag)}</span>`
              ).join("")}
            </div>
            ${card.instanceId ? `
              <button class="detail-favorite-button ${card.favorite ? "is-active" : ""}"
                type="button" data-favorite-toggle="${escapeHtml(card.instanceId)}"
                aria-pressed="${Boolean(card.favorite)}">
                <span data-icon="heart"></span>
                <span>${card.favorite ? "已收藏" : "加入收藏"}</span>
              </button>
            ` : ""}
          </div>
        </div>
        <div class="detail-profile-facts">
          <div><span>分类</span><strong>${escapeHtml(profile.category || "未记录")}</strong></div>
          <div><span>身高</span><strong>${escapeHtml(profile.heightM ?? "—")} m</strong></div>
          <div><span>体重</span><strong>${escapeHtml(profile.weightKg ?? "—")} kg</strong></div>
          <div><span>当前特性</span><strong title="可选特性：${escapeHtml(abilities)}">${escapeHtml(selectedAbility)}</strong></div>
        </div>
        <div class="detail-metrics">
          <div><span>等级</span><strong>${card.level || card.fixedLevel || "—"}</strong></div>
          <div><span>满个体项</span><strong>${card.perfectIVCount ?? "—"}</strong></div>
          <div><span>个体值总量</span><strong>${ivTotalCopy}</strong></div>
          <div><span>努力值总量</span><strong>${evTotalCopy}</strong></div>
          <div><span>潜力</span><strong>${card.potentialScore ?? "—"}</strong></div>
          <div><span>能力总值</span><strong>${card.finalStatTotal ?? "—"}</strong></div>
          <div><span>性格</span><strong>${escapeHtml(selectedNature)}</strong></div>
          <div><span>卡面</span><strong>${escapeHtml(`${shinyLabel} · ${foilLabel}`)}</strong></div>
          <div><span>立绘来源</span><strong>${escapeHtml(artwork.label)}</strong></div>
        </div>
        <p class="detail-metrics-note">个体值总量为六项个体值之和，上限 186；努力值总量为六项基础点数之和，上限 510。</p>
        <div class="detail-record-meta">
          <span>获得日期 <strong>${escapeHtml(obtainedDate)}</strong></span>
          <span>卡牌编号 <strong>${escapeHtml(card.serialNo || "—")}</strong></span>
        </div>
      </section>
      <div class="detail-record">
        <section class="detail-table-block detail-base-stats">
          <div class="detail-block-head">
            <h4>种族能力</h4>
            <span>当前 ${formatNumber(baseStatTotal)} · 家族最终 ${formatNumber(card.familyFinalBaseStatTotal || baseStatTotal)}</span>
          </div>
          <div class="base-stat-grid">
            ${STAT_KEYS.map((key) => {
              const value = Number(baseStats[key] || 0);
              return `
                <div class="base-stat">
                  <span>${STAT_NAMES[key]}</span>
                  <strong>${value || "—"}</strong>
                  <i style="--base-fill:${Math.min(100, (value / 150) * 100)}%"></i>
                </div>
              `;
            }).join("")}
          </div>
          <p class="detail-note">性格：${escapeHtml(selectedNature)} · 当前特性：${escapeHtml(selectedAbility)} · 判定：${escapeHtml(card.rarityName || "")} · ${escapeHtml(shinyLabel)} · ${escapeHtml(foilLabel)}</p>
        </section>
        ${hasGeneratedStats ? `
          <section class="detail-table-block">
            <div class="detail-block-head">
              <h4>培育与能力数据</h4>
              <span>最终值 / 个体值 / 努力值</span>
            </div>
            <div class="stat-table">
              <div class="stat-table__head">
                <span>能力</span><span>最终值</span><span>个体值</span><span>努力值</span>
              </div>
              ${STAT_KEYS.map((key) => `
                <div class="stat-table__row">
                  <span>${STAT_NAMES[key]}</span>
                  <strong>${stats[key] ?? "—"}</strong>
                  <span>${ivs[key] ?? "—"}</span>
                  <span>${evs[key] ?? "—"}</span>
                </div>
              `).join("")}
            </div>
          </section>
        ` : ""}
        ${Object.keys(fixedStats).length ? `
          <section class="detail-table-block">
            <h4>${escapeHtml(fixedStatLabel)}</h4>
            <div class="fixed-stat-grid">
              ${Object.entries(fixedStats).map(([key, value]) => `
                <div><span>${escapeHtml(FIXED_STAT_NAMES[key] || key)}</span><strong>${escapeHtml(value)}</strong></div>
              `).join("")}
            </div>
            <p class="detail-note">来源未公开的活动个体值不会随机补齐。</p>
          </section>
        ` : ""}
        ${card.moves?.length ? `
          <section class="detail-table-block">
            <h4>配信招式</h4>
            <div class="move-list">
              ${card.moves.map((move) => `
                <span>
                  <i style="--move-type:${typeMeta(move.type).color}"></i>
                  <strong>${escapeHtml(move.name)}</strong>
                  <small>${escapeHtml(move.typeName || "")} · ${escapeHtml(move.categoryName || "")}</small>
                </span>
              `).join("")}
            </div>
          </section>
        ` : ""}
        ${card.distribution?.title ? `
          <section class="event-record">
            <span>EVENT RECORD</span>
            <h4>${escapeHtml(card.distribution.title)}</h4>
            <p>${escapeHtml(card.distribution.games || "")} · ${escapeHtml(card.distribution.period || "")}</p>
            <p>${escapeHtml(card.obtainMethod || "领取方式未公开")}</p>
          </section>
        ` : ""}
        ${profileSummary || profileFlavor ? `
          <section class="pokedex-record">
            <div class="pokedex-record__head">
              <span>POKÉDEX RECORD</span>
              <strong>${escapeHtml(card.profile.category || "宝可梦资料")}</strong>
            </div>
            ${profileSummary ? `<p class="pokedex-record__summary">${escapeHtml(profileSummary)}</p>` : ""}
            ${profileFlavor ? `<p class="pokedex-record__flavor">“${escapeHtml(profileFlavor)}”</p>` : ""}
            <div class="pokedex-record__meta">
              <span>身高 ${escapeHtml(card.profile.heightM ?? "—")} m</span>
              <span>体重 ${escapeHtml(card.profile.weightKg ?? "—")} kg</span>
              <span>特性 ${escapeHtml((card.profile.abilities || []).map((ability) => ability.name).join(" / ") || "未记录")}</span>
            </div>
          </section>
        ` : ""}
        <p class="source-line">数据来源：${escapeHtml(card.profile?.source?.site || "52poke")} · 立绘：${escapeHtml(artwork.label)} · 卡牌编号 ${escapeHtml(card.serialNo || "")}</p>
      </div>
    </div>
  `;
}

function resultBriefMarkup(card) {
  const ivCopy = card.perfectIVCount === null || card.perfectIVCount === undefined
    ? "固定记录"
    : `${card.perfectIVCount}V`;
  const levelCopy = card.level || card.fixedLevel || "—";
  const artwork = cardArtworkMeta(card);
  const sourceCopy =
    card.packName ||
    store.state.bootstrap?.packs.find((pack) => pack.id === card.packId)?.name ||
    POLICY_LABELS[card.generationPolicy] ||
    "卡包记录";
  const finishCopy = [
    card.shiny ? "异色" : "",
    card.foil ? "闪光卡面" : ""
  ].filter(Boolean).join(" · ") || "标准";
  return `
    <div class="result-brief">
      <div><span>等级</span><strong>${escapeHtml(levelCopy)}</strong></div>
      <div><span>个体值</span><strong>${escapeHtml(ivCopy)}</strong></div>
      <div><span>潜力</span><strong>${escapeHtml(card.potentialScore ?? "—")}</strong></div>
      <div><span>性格</span><strong>${escapeHtml(cardNatureName(card))}</strong></div>
      <div><span>特性</span><strong>${escapeHtml(cardAbilityName(card))}</strong></div>
      <div><span>卡面</span><strong>${escapeHtml(finishCopy)}</strong></div>
      <div><span>立绘来源</span><strong>${escapeHtml(artwork.shortLabel)}</strong></div>
      <div class="result-brief__source"><span>卡包</span><strong>${escapeHtml(sourceCopy)}</strong></div>
    </div>
  `;
}

function statRadarMarkup({
  sectionId,
  eyebrow,
  title,
  values,
  scaleMax,
  summary,
  emptySummary,
  emptyCopy,
  ariaSummary,
  accent,
  highlight = () => false,
  highlightClass = "",
  showStats = true
}) {
  const hasData = values.every(Number.isFinite);
  const chartMax = hasData ? Math.max(1, Number(scaleMax) || 0) : 1;
  const safeValues = values.map((value) => (
    hasData ? Math.max(0, Math.min(chartMax, value)) : 0
  ));
  const statItems = !showStats
    ? ""
    : hasData
    ? `
      <div class="iv-stat-grid">
        ${STAT_KEYS.map((key, index) => `
          <span class="iv-stat ${highlight(safeValues[index]) ? highlightClass : ""}">
            <small>${escapeHtml(STAT_NAMES[key])}</small>
            <strong>${safeValues[index]}</strong>
            <i style="--iv-fill:${(safeValues[index] / chartMax) * 100}%"></i>
          </span>
        `).join("")}
      </div>
    `
    : `
      <p class="iv-radar__empty-copy">
        ${escapeHtml(emptyCopy)}
      </p>
    `;

  return `
    <section class="iv-radar ${hasData ? "" : "iv-radar--empty"}"
      id="${escapeHtml(sectionId)}"
      style="--radar-accent:${escapeHtml(accent)}"
      aria-labelledby="${escapeHtml(sectionId)}Title">
      <div class="iv-radar__head">
        <div>
          <span>${escapeHtml(eyebrow)}</span>
          <strong id="${escapeHtml(sectionId)}Title">${escapeHtml(title)}</strong>
        </div>
        <em>${escapeHtml(hasData ? summary : emptySummary)}</em>
      </div>
      <div class="iv-radar__chart-wrap">
        <canvas class="iv-radar__chart" role="img"
          data-stat-radar
          data-values="${escapeHtml(JSON.stringify(safeValues))}"
          data-max="${chartMax}"
          data-has-data="${hasData}"
          data-accent="${escapeHtml(accent)}"
          data-empty-label="${escapeHtml(emptySummary)}"
          aria-label="${escapeHtml(hasData
            ? ariaSummary
            : `${title}${emptySummary}`)}"></canvas>
      </div>
      ${statItems}
    </section>
  `;
}

function paintResultRadars() {
  const canvases = $$("#resultIvPanel canvas[data-stat-radar]");
  for (const canvas of canvases) {
    const rect = canvas.getBoundingClientRect();
    if (!rect.width || !rect.height) continue;
    const dpr = Math.min(2, window.devicePixelRatio || 1);
    const pixelWidth = Math.max(1, Math.round(rect.width * dpr));
    const pixelHeight = Math.max(1, Math.round(rect.height * dpr));
    if (canvas.width !== pixelWidth) canvas.width = pixelWidth;
    if (canvas.height !== pixelHeight) canvas.height = pixelHeight;

    const context = canvas.getContext("2d");
    if (!context) continue;
    context.setTransform(dpr, 0, 0, dpr, 0, 0);
    context.clearRect(0, 0, rect.width, rect.height);

    const values = JSON.parse(canvas.dataset.values || "[]");
    const hasData = canvas.dataset.hasData === "true";
    const chartMax = Math.max(1, Number(canvas.dataset.max) || 1);
    const accent = canvas.dataset.accent || "#8e806e";
    const centerX = rect.width / 2;
    const centerY = rect.height / 2 + 1;
    const radius = Math.max(
      14,
      Math.min(rect.width * 0.29, rect.height * 0.31)
    );
    const angleAt = (index) => (
      -Math.PI / 2 + (Math.PI * 2 * index) / STAT_KEYS.length
    );
    const pointAt = (index, ratio) => [
      centerX + Math.cos(angleAt(index)) * radius * ratio,
      centerY + Math.sin(angleAt(index)) * radius * ratio
    ];
    const tracePolygon = (ratio) => {
      context.beginPath();
      STAT_KEYS.forEach((_, index) => {
        const [x, y] = pointAt(index, ratio);
        if (index === 0) context.moveTo(x, y);
        else context.lineTo(x, y);
      });
      context.closePath();
    };

    context.lineWidth = 1;
    context.strokeStyle = "rgba(55, 48, 40, .16)";
    [0.34, 0.67, 1].forEach((ratio) => {
      tracePolygon(ratio);
      context.stroke();
    });
    context.strokeStyle = "rgba(55, 48, 40, .12)";
    STAT_KEYS.forEach((_, index) => {
      const [x, y] = pointAt(index, 1);
      context.beginPath();
      context.moveTo(centerX, centerY);
      context.lineTo(x, y);
      context.stroke();
    });

    if (hasData) {
      context.beginPath();
      values.forEach((value, index) => {
        const [x, y] = pointAt(
          index,
          Math.max(0, Math.min(1, Number(value) / chartMax))
        );
        if (index === 0) context.moveTo(x, y);
        else context.lineTo(x, y);
      });
      context.closePath();
      context.globalAlpha = 0.22;
      context.fillStyle = accent;
      context.fill();
      context.globalAlpha = 1;
      context.strokeStyle = accent;
      context.lineWidth = 1.5;
      context.stroke();
      values.forEach((value, index) => {
        const [x, y] = pointAt(
          index,
          Math.max(0, Math.min(1, Number(value) / chartMax))
        );
        context.beginPath();
        context.arc(x, y, 2, 0, Math.PI * 2);
        context.fillStyle = "#fffaf0";
        context.fill();
        context.lineWidth = 1.4;
        context.strokeStyle = accent;
        context.stroke();
      });
    } else {
      context.beginPath();
      context.arc(centerX, centerY, radius * 0.42, 0, Math.PI * 2);
      context.fillStyle = "rgba(55, 48, 40, .035)";
      context.fill();
      context.setLineDash([3, 4]);
      context.strokeStyle = "rgba(55, 48, 40, .18)";
      context.stroke();
      context.setLineDash([]);
    }

    context.font = `700 ${rect.width < 130 ? 6.5 : 7.5}px ${getComputedStyle(canvas).fontFamily}`;
    context.fillStyle = "rgba(55, 48, 40, .72)";
    STAT_KEYS.forEach((key, index) => {
      const angle = angleAt(index);
      const x = centerX + Math.cos(angle) * (radius + 10);
      const y = centerY + Math.sin(angle) * (radius + 8);
      context.textAlign = Math.cos(angle) < -0.25
        ? "right"
        : Math.cos(angle) > 0.25
          ? "left"
          : "center";
      context.textBaseline = Math.sin(angle) < -0.25
        ? "bottom"
        : Math.sin(angle) > 0.25
          ? "top"
          : "middle";
      context.fillText(STAT_NAMES[key], x, y);
    });

    if (!hasData) {
      context.font = `700 ${rect.width < 130 ? 7 : 8}px ${getComputedStyle(canvas).fontFamily}`;
      context.fillStyle = "rgba(55, 48, 40, .56)";
      context.textAlign = "center";
      context.textBaseline = "middle";
      context.fillText(canvas.dataset.emptyLabel || "未公开", centerX, centerY);
    }
  }
}

function scheduleResultRadarPaint() {
  cancelAnimationFrame(ui.resultRadarFrame);
  ui.resultRadarFrame = requestAnimationFrame(() => {
    ui.resultRadarFrame = 0;
    if (ui.route === "result") paintResultRadars();
  });
}

function ivRadarMarkup(card, { showStats = true } = {}) {
  const values = STAT_KEYS.map((key) => Number(card.ivs?.[key]));
  const hasIV = values.every(Number.isFinite);
  const perfectCount = hasIV
    ? values.filter((value) => value === 31).length
    : Number(card.perfectIVCount || 0);
  const ivTotal = hasIV
    ? values.reduce((total, value) => total + value, 0)
    : Number(card.ivTotal || 0);
  return statRadarMarkup({
    sectionId: "ivRadar",
    eyebrow: "IV DISTRIBUTION",
    title: "个体值六维分布",
    values,
    scaleMax: 31,
    summary: `${perfectCount}V · ${ivTotal}/186`,
    emptySummary: "未公开",
    emptyCopy: card.fixedStats
      ? "此活动卡记录的是固定能力数据，原始个体值未公开。"
      : "该卡牌的个体值数据未公开，未使用随机值补齐。",
    ariaSummary: hasIV
      ? STAT_KEYS.map((key, index) => `${STAT_NAMES[key]} ${values[index]}`).join("，")
      : "个体值未公开",
    accent: rarityMeta(card.rarity).accent,
    highlight: (value) => value === 31,
    highlightClass: "is-perfect",
    showStats
  });
}

function abilityRadarMarkup(card, { showStats = true } = {}) {
  const values = STAT_KEYS.map((key) => Number(card.finalStats?.[key]));
  const hasAbilityStats = values.every(Number.isFinite);
  const total = hasAbilityStats
    ? values.reduce((sum, value) => sum + value, 0)
    : Number(card.finalStatTotal || 0);
  const peak = hasAbilityStats ? Math.max(...values) : 0;
  const type = typeMeta(card.types?.[0] || card.type);
  return statRadarMarkup({
    sectionId: "abilityRadar",
    eyebrow: "STAT DISTRIBUTION",
    title: "能力值六维分布",
    values,
    scaleMax: peak,
    summary: `${formatNumber(total)} / 峰 ${formatNumber(peak)}`,
    emptySummary: "未公开",
    emptyCopy: card.fixedStats
      ? "固定能力点已单独记录，来源未公开最终六维能力值。"
      : "该卡牌的最终能力值数据未公开。",
    ariaSummary: hasAbilityStats
      ? STAT_KEYS.map((key, index) => `${STAT_NAMES[key]} ${values[index]}`).join("，")
      : "最终能力值未公开",
    accent: type.color,
    highlight: (value) => value === peak,
    highlightClass: "is-peak",
    showStats
  });
}

function resultStatTableMarkup(card) {
  const ivValues = STAT_KEYS.map((key) => Number(card.ivs?.[key]));
  const abilityValues = STAT_KEYS.map((key) => Number(card.finalStats?.[key]));
  const hasIV = ivValues.every(Number.isFinite);
  const hasAbility = abilityValues.every(Number.isFinite);
  const abilityPeak = hasAbility ? Math.max(...abilityValues) : null;
  const ivAccent = rarityMeta(card.rarity).accent;
  const abilityAccent = typeMeta(card.types?.[0] || card.type).color;
  const valueCopy = (values, index, available) => (
    available ? formatNumber(values[index]) : "—"
  );
  return `
    <div class="result-stat-table" role="table" aria-label="宝可梦六项个体值和能力值">
      <div class="result-stat-table__row result-stat-table__header" role="row">
        <span class="result-stat-table__corner" role="columnheader">六维</span>
        ${STAT_KEYS.map((key) => `
          <span class="result-stat-table__name" role="columnheader">${escapeHtml(STAT_NAMES[key])}</span>
        `).join("")}
      </div>
      <div class="result-stat-table__row" role="row" style="--stat-accent:${ivAccent}">
        <span class="result-stat-table__row-label" role="rowheader">个体值</span>
        ${STAT_KEYS.map((key, index) => `
          <span class="result-stat-table__value ${hasIV && ivValues[index] === 31 ? "is-perfect" : ""}"
            role="cell">${escapeHtml(valueCopy(ivValues, index, hasIV))}</span>
        `).join("")}
      </div>
      <div class="result-stat-table__row" role="row" style="--stat-accent:${abilityAccent}">
        <span class="result-stat-table__row-label" role="rowheader">能力值</span>
        ${STAT_KEYS.map((key, index) => `
          <span class="result-stat-table__value ${hasAbility && abilityValues[index] === abilityPeak ? "is-peak" : ""}"
            role="cell">${escapeHtml(valueCopy(abilityValues, index, hasAbility))}</span>
        `).join("")}
      </div>
    </div>
  `;
}

function resultStatRadarsMarkup(card) {
  return `
    <div class="result-stat-block">
      <div class="result-stat-radars">
        ${ivRadarMarkup(card, { showStats: false })}
        ${abilityRadarMarkup(card, { showStats: false })}
      </div>
      ${resultStatTableMarkup(card)}
    </div>
  `;
}

function resultRevealDuration(card, { ceremony = true } = {}) {
  if (window.matchMedia("(prefers-reduced-motion: reduce)").matches) return 260;
  const ceremonyMeta = resultCeremonyMeta(card.rarity);
  if (ceremonyMeta && ceremony) return ceremonyMeta.duration;
  const tier = revealTier(card.rarity);
  if (tier === "nova") return 900;
  if (tier === "bloom") return 780;
  if (tier === "flip") return 640;
  return 480;
}

function activeResultCard() {
  return ui.resultCards[ui.resultCardIndex] || null;
}

function rewardQuantity(reward) {
  return Math.max(1, Number(reward?.quantity) || 1);
}

function resultProgressMarkup(progression) {
  if (!progression) return "";
  const rewardCopy = progression.rewards?.length
    ? progression.rewards.map((reward) =>
      `${reward.guaranteed ? "固定稀有奖励" : "随机奖励"} · ${escapeHtml(reward.name)} ×${formatNumber(rewardQuantity(reward))}`
    ).join(" / ")
    : "";
  return `
    <span>本包 ${formatNumber(ui.resultCards.length)} 张 · +${formatNumber(progression.xpGain)} XP</span>
    <strong>${formatNumber(progression.xpAfter)} / ${formatNumber(progression.xpPerLevel)} XP</strong>
    ${progression.levelsGained
      ? `<b>升级至 Lv.${formatNumber(progression.levelAfter)}</b><small>${rewardCopy}</small>`
      : '<small>每累计 10 XP 提升一级并获得卡包</small>'}
  `;
}

function resultPackCardsMarkup(cards, activeIndex) {
  if (cards.length <= 1) return "";
  return `
    <div class="result-pack-cards__head">
      <span>本包卡牌</span>
      <small>${formatNumber(activeIndex + 1)} / ${formatNumber(cards.length)}</small>
    </div>
    <div class="result-pack-cards__track">
      ${cards.map((card, index) => {
        const rarity = rarityMeta(card.rarity);
        const viewed = ui.resultViewedCards.has(card.instanceId);
        const imageUrl = pokemonImage(card);
        const active = index === activeIndex;
        const cardAccent = viewed ? rarity.accent : "#8b8175";
        const cardGlow = viewed ? rarity.glow : "rgba(139, 129, 117, .18)";
        return `
          <button class="result-pack-card ${active ? "is-active" : ""} ${viewed ? "is-viewed" : "is-unseen"}"
            type="button" data-result-card="${index}"
            style="--result-card-rarity:${cardAccent};--result-card-glow:${cardGlow}"
            aria-label="查看本包第 ${index + 1} 张卡牌${viewed ? `，${cardName(card)}` : "，尚未揭晓"}"
            aria-pressed="${active}">
            <span class="result-pack-card__art">
              ${viewed && imageUrl
                ? `<img class="${pokemonImageIsPixelArt(card) ? "is-pixel-art" : ""}" src="${escapeHtml(imageUrl)}" alt="" data-pokemon-image loading="${active ? "eager" : "lazy"}" fetchpriority="${active ? "high" : "low"}" decoding="async">`
                : `<span class="result-pack-card__back"><b>?</b><small>SEALED</small></span>`}
              <i>${viewed ? escapeHtml(card.rarity) : "?"}</i>
            </span>
            <span class="result-pack-card__copy">
              <strong>${viewed ? escapeHtml(cardName(card)) : `第 ${index + 1} 张`}</strong>
              <small>${viewed ? escapeHtml(rarity.name) : "待揭晓"}</small>
            </span>
          </button>
        `;
      }).join("")}
    </div>
  `;
}

function resultPackCardsKey(cards) {
  return cards.map((card) => card.instanceId).join("|");
}

function syncResultPackCards() {
  const container = $("#resultPackCards");
  if (container.hidden) return;
  $$("[data-result-card]", container).forEach((button) => {
    const index = Number(button.dataset.resultCard);
    const card = ui.resultCards[index];
    if (!card) return;
    const rarity = rarityMeta(card.rarity);
    const viewed = ui.resultViewedCards.has(card.instanceId);
    const active = index === ui.resultCardIndex;
    button.classList.toggle("is-active", active);
    button.classList.toggle("is-viewed", viewed);
    button.classList.toggle("is-unseen", !viewed);
    button.style.setProperty("--result-card-rarity", viewed ? rarity.accent : "#8b8175");
    button.style.setProperty("--result-card-glow", viewed ? rarity.glow : "rgba(139, 129, 117, .18)");
    button.setAttribute(
      "aria-label",
      `查看本包第 ${index + 1} 张卡牌${viewed ? `，${cardName(card)}` : "，尚未揭晓"}`
    );
    button.setAttribute("aria-pressed", String(active));
    if (!viewed) return;
    const imageUrl = pokemonImage(card);
    const art = $(".result-pack-card__art", button);
    if (art?.querySelector(".result-pack-card__back")) {
      art.innerHTML = `
        ${imageUrl
          ? `<img class="${pokemonImageIsPixelArt(card) ? "is-pixel-art" : ""}" src="${escapeHtml(imageUrl)}" alt="" data-pokemon-image loading="lazy" fetchpriority="low" decoding="async">`
          : ""}
        <i>${escapeHtml(card.rarity)}</i>
      `;
    }
    const copy = $(".result-pack-card__copy", button);
    if (copy) {
      copy.innerHTML = `
        <strong>${escapeHtml(cardName(card))}</strong>
        <small>${escapeHtml(rarity.name)}</small>
      `;
    }
  });
}

function renderResultPackCards() {
  const container = $("#resultPackCards");
  const show = ui.resultCards.length > 1;
  container.hidden = !show;
  if (!show) {
    container.innerHTML = "";
    delete container.dataset.cardsKey;
    return;
  }
  const cardsKey = resultPackCardsKey(ui.resultCards);
  if (container.dataset.cardsKey === cardsKey) {
    syncResultPackCards();
    return;
  }
  container.innerHTML = resultPackCardsMarkup(ui.resultCards, ui.resultCardIndex);
  container.dataset.cardsKey = cardsKey;
}

function showLevelRewardDialog(progression) {
  const rewards = progression?.rewards || [];
  if (!rewards.length) return;
  const packs = store.state.bootstrap?.packs || [];
  const totalPacks = rewards.reduce(
    (total, reward) => total + rewardQuantity(reward),
    0
  );
  $("#levelRewardCopy").textContent =
    `已达到 Lv.${formatNumber(progression.levelAfter)}，获得 ${formatNumber(totalPacks)} 个卡包。卡包已直接加入开包库存。`;
  $("#levelRewardPacks").innerHTML = rewards.map((reward) => {
    const pack = packs.find((item) => item.id === reward.packId);
    if (!pack) {
      return `
        <article class="level-reward-pack">
          <span class="level-reward-pack__fallback" data-icon="gift"></span>
          <span class="level-reward-pack__copy">
            <strong>${escapeHtml(reward.name)}</strong>
            <small>已加入库存</small>
          </span>
        </article>
      `;
    }
    const tier = packTierMeta(pack);
    return `
      <article class="level-reward-pack" style="${settingStyle(pack)}">
        <span class="level-reward-pack__art">${packCoverMarkup(pack, "market")}</span>
        <span class="level-reward-pack__copy">
          <em>${reward.guaranteed ? "固定稀有奖励" : "随机奖励"}</em>
          <strong>${escapeHtml(pack.name)}</strong>
          <small>${escapeHtml(tier.label)} · ×${formatNumber(rewardQuantity(reward))} · 已加入库存</small>
        </span>
      </article>
    `;
  }).join("");
  hydrateIcons($("#levelRewardPacks"));
  const dialog = $("#levelRewardDialog");
  if (!dialog.open) dialog.showModal();
  playSfx("level");
}

function resultCardCacheKey(card) {
  return `${card.instanceId}:${card.favorite ? "favorite" : "standard"}`;
}

function resultCardNodeFor(card) {
  const markupKey = resultCardCacheKey(card);
  let cardNode = ui.resultCardNodeCache.get(markupKey);
  if (cardNode) return cardNode;
  const template = document.createElement("template");
  template.innerHTML = cardMarkup(card, {
    showArtworkGeneration: true,
    static: true,
    showFavorite: true
  });
  cardNode = template.content.firstElementChild;
  hydrateIcons(cardNode);
  ui.resultCardNodeCache.set(markupKey, cardNode);
  return cardNode;
}

function prewarmResultCardNodes(cards) {
  if (cards.length <= 1) return;
  scheduleBackgroundTask(() => {
    for (const card of cards.slice(1)) {
      resultCardNodeFor(card);
    }
  }, 900);
}

function scheduleLevelRewardPopup(progression, delay) {
  clearTimeout(ui.levelRewardTimer);
  ui.levelRewardTimer = null;
  if (!progression?.levelsGained || !progression.rewards?.length) return;
  ui.levelRewardTimer = setTimeout(() => {
    showLevelRewardDialog(progression);
  }, Math.max(0, delay));
}

function finishResultReveal(card) {
  if (ui.resultCards[ui.resultCardIndex]?.instanceId !== card.instanceId) {
    return;
  }
  clearTimeout(ui.resultRevealTimer);
  ui.resultRevealTimers.forEach((timer) => clearTimeout(timer));
  ui.resultRevealTimers = [];
  ui.resultHoldPending = false;

  const resultPage = $('[data-page="result"]');
  const ceremony = $("#resultCeremony");
  const mount = $("#resultCardMount");
  const holdHint = $("#resultCardHoldHint");
  const holdSurface = $("#resultCardHoldSurface");
  resultPage.classList.remove(
    "is-revealing",
    "is-high-ceremony",
    "is-ceremony-holding"
  );
  ceremony.className = "result-ceremony";
  mount.classList.remove(
    "is-awaiting-ceremony",
    "is-card-live",
    "is-ceremony-holding"
  );
  mount.querySelectorAll(
    ".result-card-backface, .result-foil-skin, .result-twinkles"
  ).forEach((node) => node.remove());
  if (holdHint) holdHint.hidden = true;
  if (holdSurface) holdSurface.hidden = true;
  $("#againButton").disabled = false;
  renderResultPackCards();
  scheduleResultDetails(card, { delay: 80 });

  const pendingReward = ui.resultPendingLevelReward;
  ui.resultPendingLevelReward = null;
  if (pendingReward) {
    scheduleLevelRewardPopup(pendingReward, 320);
  }
}

function armHighRarityHold(card, ceremonyMeta) {
  const holdHint = $("#resultCardHoldHint");
  const holdSurface = $("#resultCardHoldSurface");
  ui.resultRevealTimers.push(setTimeout(() => {
    if (ui.resultCards[ui.resultCardIndex]?.instanceId !== card.instanceId) {
      return;
    }
    ui.resultHoldPending = true;
    $('[data-page="result"]').classList.add("is-ceremony-holding");
    $("#resultCardMount").classList.add("is-ceremony-holding");
    $("#resultCeremony").classList.add("is-holding");
    if (holdHint) holdHint.hidden = false;
    if (holdSurface) holdSurface.hidden = false;
  }, ceremonyMeta.holdReadyDelay));
}

function renderResultCard(index, { animate = true } = {}) {
  const card = ui.resultCards[index];
  if (!card) return;
  clearResultCeremony();
  ui.resultCardIndex = index;
  const firstView = !ui.resultViewedCards.has(card.instanceId);
  ui.resultViewedCards.add(card.instanceId);
  store.state.currentCard = card;
  cacheCards([card]);
  const rarity = rarityMeta(card.rarity);
  $("#resultRarityLabel").textContent = `${card.rarity} · ${rarity.name}`;
  $("#resultRarityLabel").style.setProperty("--rarity", rarity.accent);
  $("#resultTitle").textContent = card.isNew
    ? `${cardDisplayName(card)}加入了卡牌收藏`
    : `再次遇见${cardDisplayName(card)}`;
  $("#resultFlavor").textContent = card.isNew
    ? "这一次相遇已被写入个人收藏，属性与能力值均来自服务端结算。"
    : "相同的名字，也可能留下完全不同的属性记录。";
  $("#resultFlavor").textContent += ` ${card.shiny ? "异色" : "普通色"} · ${card.foil ? "闪光卡面" : "标准卡面"} · 性格${cardNatureName(card)} · 特性${cardAbilityName(card)}。`;
  $("#resultCounter").innerHTML = `
    <span>${card.isNew ? "NEW" : "COLLECTION"}</span>
    <b>第 ${formatNumber(index + 1)} / ${formatNumber(ui.resultCards.length)} 张 · ${escapeHtml(card.rarity)} · ${escapeHtml(rarity.name)}</b>
  `;
  $("#resultCounter").style.setProperty("--rarity", rarity.accent);
  $("#resultProgress").innerHTML = resultProgressMarkup(ui.resultProgression);
  const ceremonyMeta = resultCeremonyMeta(card.rarity);
  const reducedMotion = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  const playCeremony = Boolean(
    ceremonyMeta
    && firstView
    && !ui.resultCeremonyPlayed.has(card.instanceId)
    && !reducedMotion
  );
  if (playCeremony) ui.resultCeremonyPlayed.add(card.instanceId);
  const mount = $("#resultCardMount");
  mount.querySelector(":scope > .collector-card")?.remove();
  const cardNode = resultCardNodeFor(card);
  mount.append(cardNode);
  if (playCeremony) {
    const ceremonyCardTemplate = document.createElement("template");
    ceremonyCardTemplate.innerHTML = resultCeremonyCardMarkup(card.rarity);
    mount.append(ceremonyCardTemplate.content);
  }
  mount.className =
    `card-mount reveal-${revealTier(card.rarity)}`
    + `${playCeremony ? " is-awaiting-ceremony" : ""}`
    + `${card.foil ? " is-foil-variant" : ""}`
    + `${card.shiny ? " is-shiny-variant" : ""}`;
  $("#resultCardStage").className =
    `result-card-stage rarity-tier-${revealTier(card.rarity)} rarity-${card.rarity}`;
  $("#resultCardStage").style.setProperty("--result-rarity", rarityMeta(card.rarity).accent);
  $("#resultDetailButton").style.setProperty("--rarity", rarity.accent);
  $("#resultIvPanel").innerHTML = resultDetailsPlaceholderMarkup();
  $("#favoriteButton").classList.toggle("is-active", Boolean(card.favorite));
  $("#favoriteButton").setAttribute("aria-pressed", String(Boolean(card.favorite)));
  $("#favoriteButton").setAttribute(
    "aria-label",
    card.favorite ? "取消收藏这张卡" : "收藏这张卡"
  );
  $("#resultFacts").innerHTML = resultDetailsPlaceholderMarkup();
  const resultPage = $('[data-page="result"]');
  const againButton = $("#againButton");
  const revealDuration = resultRevealDuration(card, { ceremony: playCeremony });
  const lastCard = index === ui.resultCards.length - 1;
  $("#againLabel").textContent = lastCard ? "再来一包" : "查看下一张";
  renderResultPackCards();
  resultPage.classList.toggle("has-multi-result", ui.resultCards.length > 1);
  resultPage.classList.add("is-revealing");
  resultPage.classList.toggle("is-high-ceremony", playCeremony);
  againButton.disabled = true;
  playSfx(firstView ? "reveal" : "deal", { rarity: card.rarity });
  if (playCeremony) {
    const ceremony = $("#resultCeremony");
    ceremony.className = [
      "result-ceremony",
      `result-ceremony--${ceremonyMeta.theme}`,
      `result-ceremony--${card.rarity.toLowerCase()}`
    ].join(" ");
    $("#resultCeremonySplashWord").textContent = card.rarity;
    $("#resultCeremonySplashLabel").textContent = rarity.name;
    requestAnimationFrame(() => {
      if (ui.resultCards[ui.resultCardIndex]?.instanceId !== card.instanceId) return;
      ceremony.classList.add("is-active");
      requestAnimationFrame(() => {
        if (ui.resultCards[ui.resultCardIndex]?.instanceId !== card.instanceId) return;
        ceremony.classList.add("is-burst");
      });
    });
    ui.resultRevealTimers.push(setTimeout(() => {
      $("#resultCardMount").classList.remove("is-awaiting-ceremony");
      $("#resultCardMount").classList.add("is-card-live");
      ceremony.classList.add("is-card-live");
    }, ceremonyMeta.cardDelay));
    armHighRarityHold(card, ceremonyMeta);
  }
  navigate("result", { updateHash: false });
  if (!playCeremony) {
    ui.resultRevealTimer = setTimeout(() => {
      finishResultReveal(card);
    }, revealDuration);
  }
}

function renderResult(cards, progression = null) {
  const resultCards = Array.isArray(cards) ? cards.filter(Boolean) : [];
  if (!resultCards.length) throw new Error("开包结果为空");
  clearTimeout(ui.levelRewardTimer);
  ui.levelRewardTimer = null;
  ui.resultCardNodeCache.clear();
  $("#resultPackCards").innerHTML = "";
  delete $("#resultPackCards").dataset.cardsKey;
  ui.resultCards = resultCards;
  ui.resultCardIndex = 0;
  ui.resultViewedCards = new Set();
  ui.resultCeremonyPlayed = new Set();
  ui.resultHoldPending = false;
  ui.resultPendingLevelReward = null;
  ui.resultProgression = progression;
  renderResultCard(0);
  prewarmResultCardNodes(resultCards);
  if (progression?.levelsGained && progression.rewards?.length) {
    const initialCeremony = Boolean(
      resultCeremonyMeta(resultCards[0].rarity)
      && !window.matchMedia("(prefers-reduced-motion: reduce)").matches
    );
    if (initialCeremony) {
      ui.resultPendingLevelReward = progression;
    } else {
      scheduleLevelRewardPopup(
        progression,
        resultRevealDuration(resultCards[0]) + 420
      );
    }
  }
}

async function performDraw({ preserveTear = false } = {}) {
  if (ui.isDrawing) return;
  const pack = store.activePack;
  if (!pack) {
    showToast("请先选择一个卡包", "error");
    return;
  }
  if (!pack.unlimited && pack.inventory <= 0) {
    showToast("这个卡包已经用完，请通过升级或补给站获取", "error");
    navigate("market");
    return;
  }
  ui.isDrawing = true;
  unlockAudio();
  playSfx("tear");
  stageParticleController.setActive(false);
  const packObject = $("#packObject");
  const flash = $("#drawFlash");
  packObject.classList.remove(
    "is-opened",
    "is-gripped",
    "is-pulling-top",
    "is-torn"
  );
  packObject.classList.toggle("is-gesture-opening", preserveTear);
  packObject.classList.add("is-opening");
  if (!preserveTear) {
    packObject.style.setProperty("--tear", "0%");
    packObject.style.setProperty("--tear-ratio", "0");
  }
  flash.className = "draw-flash";
  let openingPromise = Promise.resolve();
  try {
    const drawPromise = store.draw(pack.id);
    openingPromise = (async () => {
      await afterNextPaint();
      flash.classList.add("is-active");
      await sleep(150);
      packObject.classList.add("is-opened");
      await sleep(170);
    })();
    const payload = await drawPromise;
    invalidateBinderCache();
    ui.packSelectorDirty = true;
    const cards = payload.cards || (payload.card ? [payload.card] : []);
    if (!cards.length) throw new Error("开包结果为空");
    const artworkPreloads = cards.map(preloadCardArtwork);
    const bestCard = [...cards].sort(
      (left, right) => RARITY_ORDER.indexOf(right.rarity) - RARITY_ORDER.indexOf(left.rarity)
    )[0];
    await Promise.all([
      openingPromise,
      Promise.race([
        artworkPreloads[0] || Promise.resolve(),
        sleep(CARD_ART_RENDER_GRACE)
      ])
    ]);
    packObject.classList.remove("is-opening");
    renderResult(cards, payload.progression);
    scheduleBackgroundTask(renderPersistentChrome);
    if (["SSR", "UR", "XR", "PR"].includes(bestCard.rarity)) {
      navigator.vibrate?.(
        bestCard.rarity === "SSR" ? [22, 35, 32] : [28, 38, 28, 38, 54]
      );
    }
    const firstReward = payload.progression?.rewards?.[0];
    const rewardName = firstReward
      ? `「${firstReward.name}」×${formatNumber(rewardQuantity(firstReward))}`
      : "";
    const progressCopy = payload.progression
      ? payload.progression.levelsGained
        ? ` +${payload.progression.xpGain} XP，升级并获得${rewardName || "卡包"}`
        : ` +${payload.progression.xpGain} XP`
      : "";
    showToast(
      cards.length > 1
        ? `本包 ${formatNumber(cards.length)} 张 · 最高 ${bestCard.rarity}${progressCopy}`
        : `${bestCard.rarity} · ${cardName(bestCard)}${progressCopy}`,
      cards.some((card) => card.isNew) || payload.progression?.levelsGained ? "success" : "default"
    );
  } catch (error) {
    await openingPromise.catch(() => {});
    handleError(error);
  } finally {
    ui.isDrawing = false;
    flash.classList.remove("is-active");
    if (ui.route === "home") {
      stageParticleController.setActive(!document.hidden);
    }
    setTimeout(() => {
      packObject.classList.remove("is-opened", "is-gesture-opening");
      packObject.style.setProperty("--tear", "0%");
      packObject.style.setProperty("--tear-ratio", "0");
    }, 700);
  }
}

async function openCardDetail(instanceId) {
  try {
    const card = await store.loadCard(instanceId);
    cacheCards([card]);
    $("#cardDialogTitle").textContent = cardName(card);
    $("#cardDialogBody").innerHTML = detailSection(card);
    hydrateIcons($("#cardDialogBody"));
    const dialog = $("#cardDialog");
    dialog.showModal();
  } catch (error) {
    handleError(error);
  }
}

async function toggleFavorite(instanceId, forceValue) {
  const card =
    store.state.currentCard?.instanceId === instanceId
      ? store.state.currentCard
      : ui.cards.get(instanceId);
  const nextValue = forceValue ?? !card?.favorite;
  try {
    await store.setFavorite(instanceId, nextValue);
    if (store.state.currentCard?.instanceId === instanceId) {
      $("#favoriteButton").classList.toggle("is-active", nextValue);
      $("#favoriteButton").setAttribute("aria-pressed", String(nextValue));
      $("#favoriteButton").setAttribute(
        "aria-label",
        nextValue ? "取消收藏这张卡" : "收藏这张卡"
      );
      const inlineLabel = $("#favoriteButton b");
      if (inlineLabel) inlineLabel.textContent = nextValue ? "已收藏" : "收藏";
    }
    const cachedCard = ui.cards.get(instanceId);
    if (cachedCard) ui.cards.set(instanceId, { ...cachedCard, favorite: nextValue });
    $$("[data-favorite-toggle]").forEach((button) => {
      if (button.dataset.favoriteToggle !== instanceId) return;
      button.classList.toggle("is-active", nextValue);
      button.setAttribute("aria-pressed", String(nextValue));
      const buttonLabel = button.querySelector("b");
      if (buttonLabel) buttonLabel.textContent = nextValue ? "已收藏" : "收藏";
      const label = button.querySelector("span:last-child");
      if (label) label.textContent = nextValue ? "已收藏" : "加入收藏";
    });
    ui.resultCards = ui.resultCards.map((card) =>
      card.instanceId === instanceId ? { ...card, favorite: nextValue } : card
    );
    store.state.currentCards = store.state.currentCards.map((card) =>
      card.instanceId === instanceId ? { ...card, favorite: nextValue } : card
    );
    cacheCards(ui.resultCards);
    invalidateBinderCache();
    if (ui.route === "binder" && ui.binderFilters.favorite) {
      await loadBinder({ force: true });
    }
    showToast(nextValue ? "已加入收藏" : "已取消收藏", "success");
  } catch (error) {
    handleError(error);
  }
}

async function claimShopOffer(packId) {
  if (ui.shopClaimPending.has(packId)) return;
  const card = shopOfferCard(packId);
  const button = card?.querySelector("[data-claim-shop-offer]");
  const shop = store.state.bootstrap?.shop;
  const offer = shop?.offers.find((item) => item.packId === packId);
  const inventory = store.state.bootstrap?.packs.find((pack) => pack.id === packId);
  if (!offer || offer.claimed) return;
  const quantity = Math.max(1, Number(offer.quantity) || 1);
  const inventoryBefore = Number(offer.pack?.inventory) || 0;
  const packInventoryBefore = Number(inventory?.inventory) || 0;

  // Apply the local claim immediately; the API response only confirms it.
  offer.claimed = true;
  offer.claimedAt = null;
  if (offer.pack) offer.pack.inventory = inventoryBefore + quantity;
  if (inventory) inventory.inventory = packInventoryBefore + quantity;
  shop.claimedCount = shop.offers.filter((item) => item.claimed).length;
  ui.shopClaimPending.add(packId);
  syncShopOfferCard(offer);
  renderMarketSummary();
  try {
    const result = await store.claimShopOffer(packId);
    ui.packSelectorDirty = true;
    ui.shopClaimPending.delete(packId);
    const confirmedOffer = store.state.bootstrap.shop.offers.find(
      (item) => item.packId === packId
    );
    syncShopOfferCard(confirmedOffer);
    renderMarketSummary();
    showToast(
      `「${result.pack.name}」×${formatNumber(result.quantity || 1)} 已加入库存`,
      "success",
      3200
    );
  } catch (error) {
    ui.shopClaimPending.delete(packId);
    offer.claimed = false;
    offer.claimedAt = null;
    if (offer.pack) offer.pack.inventory = inventoryBefore;
    if (inventory) inventory.inventory = packInventoryBefore;
    shop.claimedCount = shop.offers.filter((item) => item.claimed).length;
    syncShopOfferCard(offer);
    renderMarketSummary();
    handleError(error);
  } finally {
    ui.shopClaimPending.delete(packId);
    const currentOffer = store.state.bootstrap?.shop?.offers.find(
      (item) => item.packId === packId
    );
    syncShopOfferCard(currentOffer);
  }
}

function handleError(error) {
  console.error(error);
  const message = error?.message || "操作失败，请稍后重试";
  showToast(message, "error");
}

function showInfoDialog(kind) {
  const policy = store.state.bootstrap?.rarityPolicy;
  const randomPolicy = store.state.bootstrap?.randomSpecimenPolicy;
  $("#infoDialogTitle").textContent = kind === "about" ? "关于这个原型" : "抽取概率";
  if (kind === "about") {
    $("#infoDialogBody").innerHTML = `
      <div class="dialog-copy">
        <p>这是一个非官方宝可梦卡包抽取与个人收藏原型。数据来自 52poke 全国图鉴、宝可梦详情页与活动赠送页面。</p>
        <div class="info-grid">
          <div><span>图鉴记录</span><strong>${formatNumber(store.state.bootstrap.source.speciesRecords)}</strong></div>
          <div><span>可抽取主体</span><strong>${formatNumber(store.state.bootstrap.source.cardPoolEntries)}</strong></div>
          <div><span>普通随机</span><strong>985</strong></div>
          <div><span>活动记录</span><strong>1,416</strong></div>
        </div>
        <p>普通宝可梦在抽中后会随机生成等级、六项个体值、0-510 的努力值总量、性格、种族特性、异色与闪光卡面；传说与幻兽使用每项至少 24 的精英样本，并以 4V、5V、6V 分布结算稀有度；活动赠送保留来源固定数据。</p>
        <p>基础卡包始终可以开启。其他卡包来自等级奖励、固定稀有里程碑与每 5 分钟刷新的免费补给站。</p>
        <p class="dialog-source">来源站点：${escapeHtml(store.state.bootstrap.source.site)}。宝可梦图片从百科页面解析，经本地代理按需缓存，不使用自绘替代图。</p>
      </div>
    `;
  } else {
    $("#infoDialogBody").innerHTML = `
      <div class="dialog-copy">
        <p>稀有度严格由潜力分所在的区间决定。潜力分包含等级 23%、当前种族值 12%、家族最终形态种族值 8%、六项个体值 19%、努力值 6%、最终能力值 22%、异色 6% 与闪光卡面 4%；Mega 形态额外加 10 分，请假王家族减 5 分。标准卡不会在潜力分之外强制改档，活动赠送仍使用独立的 EVENT 分类。</p>
        <div class="rarity-scale">
          ${RARITY_ORDER.map((code) => {
            const band = policy.bands.find((item) => item.code === code);
            const scoreRange = band
              ? `${band.minimumScore} - ${band.maximumScore}`
              : "按来源固定";
            return `
              <div style="--rarity:${rarityMeta(code).accent}">
                <span>${code}</span>
                <strong>${escapeHtml(rarityMeta(code).name)}</strong>
                <small>${scoreRange}</small>
              </div>
            `;
          }).join("")}
        </div>
        <p>等级范围 ${randomPolicy.level.minimum}-${randomPolicy.level.maximum}；六项个体值各自 ${randomPolicy.individualValues.minimumPerStat}-${randomPolicy.individualValues.maximumPerStat}；六项努力值合计 ${randomPolicy.effortValues.minimumTotal}-${randomPolicy.effortValues.maximumTotal}，单项最多 ${randomPolicy.effortValues.maximumPerStat}；性格和特性均从该宝可梦可用数据中随机选择。</p>
        <p>HP 能力值 = ⌊(种族值 × 2 + 个体值 + ⌊努力值 ÷ 4⌋) × 等级 ÷ 100⌋ + 10 + 等级；其他能力值 = (⌊(种族值 × 2 + 个体值 + ⌊努力值 ÷ 4⌋) × 等级 ÷ 100⌋ + 5) × 性格修正。</p>
        <p>活动固定卡显示 EVENT 分类，其来源没有公开的 IV/EV 会保持未知；Champions 的 ST 字段按能力点原样保存。活动赠送不生成异色，闪光卡面单独判定。</p>
        <div class="xp-rule-list">
          ${Object.entries(store.state.bootstrap.progression.xpByRarity).map(([code, xp]) => `
            <span style="--rarity:${rarityMeta(code).accent}"><b>${escapeHtml(code)}</b>+${formatNumber(xp)} XP</span>
          `).join("")}
        </div>
        <p>每累计 ${store.state.bootstrap.progression.xpPerLevel} XP 提升一级。普通等级发放随机地区或属性包；每逢 5 级固定发放 ${formatNumber(store.state.bootstrap.progression.rareMilestonePackQuantity || 2)} 个稀有主题包。</p>
      </div>
    `;
  }
  const dialog = $("#infoDialog");
  dialog.showModal();
}

function setupParticles() {
  const canvas = $("#stageParticles");
  const context = canvas.getContext("2d");
  const particles = [];
  let frame = 0;
  let frameTimer = 0;
  let active = false;
  let lastFrame = 0;
  let width = 0;
  let height = 0;
  const reducedMotion = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  const compactViewport = window.matchMedia("(max-width: 720px)").matches;
  const frameInterval = compactViewport ? 1000 / 24 : 1000 / 30;

  function resize() {
    const rect = canvas.getBoundingClientRect();
    const dpr = Math.min(
      compactViewport ? 1.25 : 1.6,
      window.devicePixelRatio || 1
    );
    width = rect.width;
    height = rect.height;
    const pixelWidth = Math.max(1, Math.round(width * dpr));
    const pixelHeight = Math.max(1, Math.round(height * dpr));
    if (canvas.width !== pixelWidth) canvas.width = pixelWidth;
    if (canvas.height !== pixelHeight) canvas.height = pixelHeight;
    context.setTransform(dpr, 0, 0, dpr, 0, 0);
    if (!particles.length) {
      const count = Math.max(
        compactViewport ? 14 : 20,
        Math.floor(width / (compactViewport ? 24 : 20))
      );
      for (let index = 0; index < count; index += 1) {
        particles.push({
          x: Math.random() * width,
          y: Math.random() * height,
          speed: 0.08 + Math.random() * 0.28,
          radius: 0.5 + Math.random() * 1.5,
          phase: Math.random() * Math.PI * 2
        });
      }
    }
  }

  function paint(time = 0, advance = true) {
    if (!width || !height) return;
    context.clearRect(0, 0, width, height);
    for (const particle of particles) {
      if (advance && !reducedMotion) {
        particle.y -= particle.speed;
        if (particle.y < -4) particle.y = height + 4;
      }
      const shimmer = 0.35 + Math.sin(time * 0.001 + particle.phase) * 0.25;
      context.fillStyle = `rgba(247, 222, 151, ${shimmer})`;
      context.beginPath();
      context.arc(
        particle.x + Math.sin(time * 0.0004 + particle.phase) * 4,
        particle.y,
        particle.radius,
        0,
        Math.PI * 2
      );
      context.fill();
    }
  }

  function schedule() {
    if (!active || frame || frameTimer) return;
    frameTimer = window.setTimeout(() => {
      frameTimer = 0;
      frame = requestAnimationFrame(draw);
    }, frameInterval);
  }

  function draw(time = 0) {
    frame = 0;
    if (!active) return;
    if (time - lastFrame < frameInterval) return schedule();
    lastFrame = time;
    paint(time);
    schedule();
  }

  function setActive(nextActive) {
    const shouldRun = Boolean(nextActive) && !reducedMotion;
    if (active === shouldRun) {
      if (active && !frame && !frameTimer) schedule();
      return;
    }
    active = shouldRun;
    cancelAnimationFrame(frame);
    clearTimeout(frameTimer);
    frame = 0;
    frameTimer = 0;
    lastFrame = 0;
    if (active) {
      frame = requestAnimationFrame(draw);
    }
  }

  stageParticleController.setActive = (nextActive) => {
    setActive(nextActive && document.visibilityState !== "hidden");
  };
  document.addEventListener("visibilitychange", () => {
    stageParticleController.setActive(
      ui.route === "home" && document.visibilityState !== "hidden"
    );
  });
  resize();
  paint(performance.now(), false);
  new ResizeObserver(() => {
    resize();
    if (!active) paint(performance.now(), false);
  }).observe(canvas);
  stageParticleController.setActive(ui.route === "home");
  window.addEventListener("beforeunload", () => {
    cancelAnimationFrame(frame);
    clearTimeout(frameTimer);
  }, { once: true });
}

function setupPackTear() {
  const pack = $("#packObject");
  let drag = null;

  const resetTear = ({ immediate = false } = {}) => {
    pack.classList.remove("is-gripped", "is-pulling-top", "is-torn");
    if (immediate) pack.classList.add("is-tear-resetting");
    pack.style.setProperty("--tear", "0%");
    pack.style.setProperty("--tear-ratio", "0");
    if (immediate) {
      requestAnimationFrame(() => pack.classList.remove("is-tear-resetting"));
    }
    drag = null;
  };

  pack.addEventListener("pointerdown", (event) => {
    if (ui.isDrawing || event.button !== 0) return;
    const rect = pack.getBoundingClientRect();
    if (event.clientY - rect.top > rect.height * 0.32) return;
    drag = {
      pointerId: event.pointerId,
      startY: event.clientY,
      progress: 0
    };
    pack.setPointerCapture(event.pointerId);
    pack.classList.add("is-gripped", "is-pulling-top");
    event.preventDefault();
  });

  pack.addEventListener("pointermove", (event) => {
    if (!drag || drag.pointerId !== event.pointerId) return;
    const progress = Math.max(
      0,
      Math.min(1, (event.clientY - drag.startY) / (pack.clientHeight * 0.3))
    );
    drag.progress = progress;
    pack.style.setProperty("--tear", `${Math.round(progress * 100)}%`);
    pack.style.setProperty("--tear-ratio", progress.toFixed(3));
    pack.classList.toggle("is-torn", progress > 0.42);
    event.preventDefault();
  });

  const finishDrag = (event, cancelled = false) => {
    if (!drag || drag.pointerId !== event.pointerId) return;
    const pointerProgress = drag.progress;
    const shouldOpen = !cancelled && pointerProgress >= 0.52;
    const isTap = !cancelled && pointerProgress < 0.08;
    if (pack.hasPointerCapture(event.pointerId)) {
      pack.releasePointerCapture(event.pointerId);
    }
    ui.suppressPackClick = true;
    setTimeout(() => {
      ui.suppressPackClick = false;
    }, 480);
    drag = null;
    if (shouldOpen || isTap) {
      performDraw({ preserveTear: shouldOpen });
    } else {
      resetTear({ immediate: true });
    }
  };

  pack.addEventListener("pointerup", (event) => finishDrag(event));
  pack.addEventListener("pointercancel", (event) => finishDrag(event, true));
}

function setupImageFallbacks() {
  document.addEventListener("error", (event) => {
    const image = event.target;
    if (!(image instanceof HTMLImageElement) || !image.matches("[data-pokemon-image]")) {
      return;
    }
    image.hidden = true;
    image.closest(".card-art, .pack-cover, .recent-orb, .detail-portrait, .image-preview-dialog")?.classList.add("image-failed");
  }, true);
}

function openImagePreview(button) {
  const dialog = $("#imagePreviewDialog");
  const image = $("#imagePreviewImage");
  const title = $("#imagePreviewTitle");
  const meta = $("#imagePreviewMeta");
  const syncLayout = () => {
    if (!image.naturalWidth || !image.naturalHeight) return;
    const ratio = image.naturalWidth / image.naturalHeight;
    const stage = image.closest(".image-preview-dialog__stage");
    const head = dialog.querySelector(".image-preview-dialog__head");
    const stageStyle = getComputedStyle(stage);
    const horizontalPadding = (
      Number.parseFloat(stageStyle.paddingLeft)
      + Number.parseFloat(stageStyle.paddingRight)
    );
    const verticalPadding = (
      Number.parseFloat(stageStyle.paddingTop)
      + Number.parseFloat(stageStyle.paddingBottom)
    );
    const availableWidth = Math.max(
      1,
      stage.clientWidth - horizontalPadding
    );
    const availableHeight = Math.max(
      120,
      Math.min(
        760,
        window.innerHeight - head.getBoundingClientRect().height - 32
      ) - verticalPadding
    );
    const width = Math.min(availableWidth, availableHeight * ratio);
    const height = width / ratio;
    dialog.style.setProperty("--image-preview-aspect", String(ratio));
    dialog.style.setProperty("--image-preview-width", `${width}px`);
    dialog.style.setProperty("--image-preview-height", `${height}px`);
    dialog.dataset.imageShape = ratio > 1.08
      ? "landscape"
      : ratio < 0.92
        ? "portrait"
        : "square";
  };
  title.textContent = button.dataset.imageTitle || "宝可梦形象";
  meta.textContent = button.dataset.imageMeta || "";
  image.alt = button.dataset.imageTitle || "宝可梦大图";
  image.onload = syncLayout;
  image.classList.toggle(
    "is-pixel-art",
    button.dataset.imagePixelated === "true"
  );
  dialog.classList.toggle("is-shiny", button.dataset.imageShiny === "true");
  dialog.classList.toggle("is-foil", button.dataset.imageFoil === "true");
  dialog.style.removeProperty("--image-preview-aspect");
  dialog.style.removeProperty("--image-preview-width");
  dialog.style.removeProperty("--image-preview-height");
  delete dialog.dataset.imageShape;
  image.src = button.dataset.imageUrl || "";
  image.hidden = false;
  dialog.classList.remove("image-failed");
  if (!dialog.open) dialog.showModal();
  if (image.complete) requestAnimationFrame(syncLayout);
}

function scrollPackSelector(direction) {
  const container = $("#packSelector");
  if (!container) return;
  const amount = Math.max(180, container.clientWidth * 0.72);
  container.scrollBy({
    left: amount * Math.sign(direction || 1),
    behavior: window.matchMedia("(prefers-reduced-motion: reduce)").matches
      ? "auto"
      : "smooth"
  });
}

function updatePackScrollControls() {
  const container = $("#packSelector");
  if (!container) return;
  const maximum = Math.max(0, container.scrollWidth - container.clientWidth);
  const previous = $('[data-pack-scroll="-1"]');
  const next = $('[data-pack-scroll="1"]');
  if (previous) previous.disabled = container.scrollLeft <= 2;
  if (next) next.disabled = container.scrollLeft >= maximum - 2;
}

function setupPackSelectorInteractions() {
  const selector = $("#packSelector");
  if (!selector) return;
  let scrollFrame = 0;

  selector.addEventListener("scroll", () => {
    if (scrollFrame) return;
    scrollFrame = requestAnimationFrame(() => {
      scrollFrame = 0;
      updatePackScrollControls();
    });
  }, { passive: true });

  selector.addEventListener("pointerdown", (event) => {
    if (event.pointerType !== "mouse" || event.button !== 0) return;
    ui.packDrag = {
      pointerId: event.pointerId,
      startX: event.clientX,
      startScroll: selector.scrollLeft,
      moved: false
    };
  });

  selector.addEventListener("pointermove", (event) => {
    const drag = ui.packDrag;
    if (!drag || drag.pointerId !== event.pointerId) return;
    const delta = event.clientX - drag.startX;
    if (!drag.moved && Math.abs(delta) < 5) return;
    if (!drag.moved) {
      drag.moved = true;
      selector.setPointerCapture?.(event.pointerId);
      selector.classList.add("is-dragging");
    }
    event.preventDefault();
    selector.scrollLeft = drag.startScroll - delta;
  });

  const finishDrag = (event) => {
    const drag = ui.packDrag;
    if (!drag || drag.pointerId !== event.pointerId) return;
    ui.packDrag = null;
    selector.classList.remove("is-dragging");
    if (selector.hasPointerCapture?.(event.pointerId)) {
      selector.releasePointerCapture(event.pointerId);
    }
    if (drag.moved) {
      ui.suppressPackChipClick = true;
      setTimeout(() => {
        ui.suppressPackChipClick = false;
      }, 80);
    }
  };

  selector.addEventListener("pointerup", finishDrag);
  selector.addEventListener("pointercancel", finishDrag);

  selector.addEventListener("wheel", (event) => {
    if (event.ctrlKey || Math.abs(event.deltaY) <= Math.abs(event.deltaX)) {
      return;
    }
    const maximum = selector.scrollWidth - selector.clientWidth;
    if (maximum <= 0) return;
    event.preventDefault();
    selector.scrollLeft += event.deltaY;
  }, { passive: false });

  selector.addEventListener("keydown", (event) => {
    if (!["ArrowLeft", "ArrowRight"].includes(event.key)) return;
    event.preventDefault();
    scrollPackSelector(event.key === "ArrowRight" ? 1 : -1);
  });
  updatePackScrollControls();
}

function setupEvents() {
  setupPackSelectorInteractions();
  window.addEventListener("resize", () => {
    if (ui.route === "result") scheduleResultRadarPaint();
    const dialog = $("#imagePreviewDialog");
    const image = $("#imagePreviewImage");
    if (!dialog.open || !image.naturalWidth || !image.naturalHeight) return;
    requestAnimationFrame(() => image.onload?.());
  });

  document.addEventListener("click", (event) => {
    const routeButton = event.target.closest("[data-route]");
    if (routeButton) {
      navigate(routeButton.dataset.route);
      return;
    }
    const imagePreviewButton = event.target.closest("[data-image-preview]");
    if (imagePreviewButton) {
      openImagePreview(imagePreviewButton);
      return;
    }
    const packScrollButton = event.target.closest("[data-pack-scroll]");
    if (packScrollButton) {
      scrollPackSelector(Number(packScrollButton.dataset.packScroll));
      return;
    }
    const packButton = event.target.closest("[data-select-pack]");
    if (packButton) {
      if (ui.suppressPackChipClick) return;
      if (store.setActivePack(packButton.dataset.selectPack)) {
        renderPackSelector();
        renderActivePack();
      }
      return;
    }
    const shopClaimButton = event.target.closest("[data-claim-shop-offer]");
    if (shopClaimButton) {
      claimShopOffer(shopClaimButton.dataset.claimShopOffer);
      return;
    }
    const resultCardButton = event.target.closest("[data-result-card]");
    if (resultCardButton) {
      if ($("#againButton").disabled) return;
      renderResultCard(Number(resultCardButton.dataset.resultCard));
      return;
    }
    if (
      ui.resultHoldPending
      && event.target.closest("[data-complete-ceremony]")
    ) {
      finishResultReveal(activeResultCard());
      return;
    }
    if (
      ui.resultHoldPending
      && event.target.closest("#resultCardStage")
    ) {
      finishResultReveal(activeResultCard());
      return;
    }
    const detailFavoriteButton = event.target.closest("[data-favorite-toggle]");
    if (detailFavoriteButton) {
      toggleFavorite(detailFavoriteButton.dataset.favoriteToggle);
      return;
    }
    const cardButton = event.target.closest("[data-card-open]");
    if (cardButton) {
      openCardDetail(cardButton.dataset.cardOpen);
      return;
    }
    if (event.target.closest("#openPackButton")) {
      ui.suppressPackClick = false;
      if (!ui.isDrawing) performDraw();
      return;
    }
    if (event.target.closest("#packObject")) {
      if (ui.suppressPackClick || ui.isDrawing) return;
      performDraw();
      return;
    }
    if (event.target.closest("#againButton")) {
      if ($("#againButton").disabled) return;
      if (ui.resultCardIndex < ui.resultCards.length - 1) {
        renderResultCard(ui.resultCardIndex + 1);
        return;
      }
      navigate("home");
      showToast("已回到开包页，可以开启下一包");
      return;
    }
    if (event.target.closest("#resultBack")) {
      navigate("home");
      return;
    }
    if (event.target.closest("#resultDetailButton")) {
      const card = store.state.currentCard;
      if (card?.instanceId) openCardDetail(card.instanceId);
      return;
    }
    if (event.target.closest("#favoriteButton")) {
      const card = store.state.currentCard;
      if (card) toggleFavorite(card.instanceId);
      return;
    }
    if (event.target.closest("#oddsButton")) {
      showInfoDialog("odds");
      return;
    }
    if (event.target.closest("#aboutButton")) {
      showInfoDialog("about");
      return;
    }
    if (event.target.closest("#soundButton")) {
      const nextSoundState = !store.state.soundEnabled;
      store.setSoundEnabled(nextSoundState);
      renderPersistentChrome();
      if (nextSoundState) {
        unlockAudio();
        playSfx("deal");
      }
      showToast(store.state.soundEnabled ? "音效已开启" : "音效已关闭");
      return;
    }
    if (event.target.closest("#shareButton")) {
      const card = store.state.currentCard;
      if (!card) return;
      const text = [
        `${dexLabel(card)} ${cardDisplayName(card)}`,
        `${card.rarity} · ${rarityMeta(card.rarity).name}`,
        card.level ? `Lv.${card.level} · ${card.perfectIVCount}V` : "固定卡牌",
        card.finalStats ? `潜力 ${card.potentialScore}` : "活动来源数据",
        `性格 ${cardNatureName(card)} · 特性 ${cardAbilityName(card)}`,
        `${card.shiny ? "异色" : "普通色"} · ${card.foil ? "闪光卡面" : "标准卡面"}`,
        `卡牌编号 ${card.serialNo}`
      ].join(" | ");
      navigator.clipboard?.writeText(text)
        .then(() => showToast("卡牌信息已复制", "success"))
        .catch(() => showToast("浏览器未允许复制", "error"));
      return;
    }
    const closeButton = event.target.closest("[data-close-dialog]");
    if (closeButton) {
      closeButton.closest("dialog")?.close();
      return;
    }
    if (event.target.closest("#binderLoadMore")) {
      loadBinder({ append: true }).catch(handleError);
      return;
    }
    if (event.target.closest("[data-clear-binder-filters]")) {
      resetBinderFilters();
      loadBinder({ force: true }).catch(handleError);
      return;
    }
    const typeFilter = event.target.closest("[data-type-filter]");
    if (typeFilter) {
      clearTimeout(ui.searchTimer);
      ui.binderFilters.type = typeFilter.dataset.typeFilter;
      loadBinder().catch(handleError);
      return;
    }
    const rarityFilter = event.target.closest("[data-rarity-filter]");
    if (rarityFilter) {
      clearTimeout(ui.searchTimer);
      ui.binderFilters.rarity = rarityFilter.dataset.rarityFilter;
      loadBinder().catch(handleError);
      return;
    }
    const collectionFilter = event.target.closest("[data-collection-filter]");
    if (collectionFilter) {
      clearTimeout(ui.searchTimer);
      const filter = collectionFilter.dataset.collectionFilter;
      ui.binderFilters.favorite = filter === "favorites";
      ui.binderFilters.shiny = filter === "shiny";
      ui.binderFilters.foil = filter === "foil";
      $$("[data-collection-filter]").forEach((button) => {
        const active = button === collectionFilter;
        button.classList.toggle("is-active", active);
        button.setAttribute("aria-pressed", String(active));
      });
      loadBinder().catch(handleError);
    }
  });

  $("#binderSearch").addEventListener("input", (event) => {
    ui.binderFilters.search = event.target.value.trim();
    ui.binderRequestId += 1;
    clearTimeout(ui.searchTimer);
    ui.searchTimer = setTimeout(() => {
      loadBinder().catch(handleError);
    }, 320);
  });

  $$("dialog").forEach((dialog) => {
    dialog.addEventListener("click", (event) => {
      if (event.target === dialog) dialog.close();
    });
  });

  window.addEventListener("popstate", () => {
    const route = location.hash.replace("#", "") || "home";
    navigate(route, { updateHash: false });
  });
}

async function init() {
  hydrateIcons();
  setupImageFallbacks();
  setupEvents();
  setupPackTear();
  setupParticles();
  try {
    await store.bootstrap();
    renderChrome();
    const initialRoute = location.hash.replace("#", "") || "home";
    navigate(initialRoute, { updateHash: false });
    const updateShopClock = () => {
      const shop = store.state.bootstrap?.shop;
      if (!shop) return;
      const endsAt = Date.parse(shop.endsAt);
      shop.secondsUntilReset = Number.isFinite(endsAt)
        ? Math.max(0, Math.ceil((endsAt - Date.now()) / 1000))
        : Math.max(0, shop.secondsUntilReset - 15);
      if (shop.secondsUntilReset === 0 && !ui.shopRefreshPending) {
        ui.shopRefreshPending = true;
        store.bootstrap()
          .then(() => {
            ui.packSelectorDirty = true;
            if (ui.route === "market") renderMarket();
            else renderShopCountdown();
            showToast(
              "补给站已刷新，新的 4 个免费卡包可以领取了",
              "success",
              4200
            );
          })
          .catch(handleError)
          .finally(() => {
            ui.shopRefreshPending = false;
          });
      } else if (ui.route === "market") {
        renderShopCountdown();
      }
    };
    updateShopClock();
    setInterval(updateShopClock, 1000);
  } catch (error) {
    handleError(error);
    $("#homeTitle").textContent = "卡包服务暂时不可用";
    $("#packHint").textContent = "请确认本地 Flask 服务已经启动。";
  }
}

init();
