export const RARITIES = {
  C: {
    code: "C",
    name: "普通",
    rank: 0,
    accent: "#9f998e",
    glow: "rgba(225, 218, 202, .2)",
    finish: "哑光卡面"
  },
  R: {
    code: "R",
    name: "稀有",
    rank: 1,
    accent: "#4b8fd6",
    glow: "rgba(75, 143, 214, .28)",
    finish: "蓝箔印花"
  },
  SR: {
    code: "SR",
    name: "特殊稀有",
    rank: 2,
    accent: "#a172da",
    glow: "rgba(161, 114, 218, .32)",
    finish: "紫色全息"
  },
  SSR: {
    code: "SSR",
    name: "超稀有",
    rank: 3,
    accent: "#d3a13c",
    glow: "rgba(211, 161, 60, .34)",
    finish: "金色烫印"
  },
  UR: {
    code: "UR",
    name: "究极稀有",
    rank: 4,
    accent: "#e26099",
    glow: "rgba(226, 96, 153, .34)",
    finish: "彩虹全息"
  },
  XR: {
    code: "XR",
    name: "极稀有",
    rank: 5,
    accent: "#50b6b0",
    glow: "rgba(80, 182, 176, .34)",
    finish: "极光纹章"
  },
  PR: {
    code: "PR",
    name: "完美稀有",
    rank: 6,
    accent: "#dd7dff",
    glow: "rgba(221, 125, 255, .46)",
    finish: "彩虹棱镜"
  },
  EVENT: {
    code: "EVENT",
    name: "活动固定",
    rank: 2.5,
    accent: "#4fb8a9",
    glow: "rgba(79, 184, 169, .3)",
    finish: "活动纪念"
  }
};

export const RARITY_ORDER = ["C", "R", "SR", "SSR", "UR", "XR", "PR", "EVENT"];

export const TYPES = {
  normal: { name: "一般", color: "#9f9785", ink: "#201e19", glyph: "○" },
  fire: { name: "火", color: "#e56c47", ink: "#2b0e07", glyph: "♨" },
  water: { name: "水", color: "#4f96dd", ink: "#071d36", glyph: "≈" },
  grass: { name: "草", color: "#5aa66f", ink: "#082613", glyph: "⌁" },
  electric: { name: "电", color: "#e0b82f", ink: "#2f2503", glyph: "ϟ" },
  ice: { name: "冰", color: "#79c2cc", ink: "#15383d", glyph: "❄" },
  fighting: { name: "格斗", color: "#bc674f", ink: "#30100a", glyph: "拳" },
  poison: { name: "毒", color: "#9867ae", ink: "#27102f", glyph: "◉" },
  ground: { name: "地面", color: "#b78d55", ink: "#2e1f0e", glyph: "△" },
  flying: { name: "飞行", color: "#8ea5cc", ink: "#17243d", glyph: "⌃" },
  psychic: { name: "超能力", color: "#d177ac", ink: "#310d24", glyph: "◎" },
  bug: { name: "虫", color: "#8ba34e", ink: "#222b0b", glyph: "⌇" },
  rock: { name: "岩石", color: "#a18764", ink: "#2a1f12", glyph: "◆" },
  ghost: { name: "幽灵", color: "#8061aa", ink: "#160c23", glyph: "◐" },
  dragon: { name: "龙", color: "#b58d3b", ink: "#2d1f05", glyph: "✧" },
  dark: { name: "恶", color: "#756a70", ink: "#f7f1f3", glyph: "◒" },
  steel: { name: "钢", color: "#8497a3", ink: "#17242b", glyph: "⬡" },
  fairy: { name: "妖精", color: "#de8bb6", ink: "#371125", glyph: "✦" }
};

export const TYPE_ORDER = Object.keys(TYPES);

export const STAT_KEYS = [
  "hp",
  "attack",
  "defense",
  "specialAttack",
  "specialDefense",
  "speed"
];

export const STAT_NAMES = {
  hp: "HP",
  attack: "攻击",
  defense: "防御",
  specialAttack: "特攻",
  specialDefense: "特防",
  speed: "速度"
};

export const POLICY_LABELS = {
  "random-species": "随机属性",
  "random-event-encounter": "活动遭遇",
  "fixed-legendary": "传说卡牌",
  "fixed-mythical": "幻兽卡牌",
  "fixed-event-gift": "活动固定"
};

export function typeMeta(typeId) {
  return TYPES[typeId] || TYPES.normal;
}

export function rarityMeta(code) {
  return RARITIES[code] || RARITIES.C;
}
