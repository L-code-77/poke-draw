export class ApiError extends Error {
  constructor(message, status, code = "api_error") {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.code = code;
  }
}

async function request(path, options = {}) {
  const response = await fetch(path, {
    headers: {
      "Content-Type": "application/json",
      ...(options.headers || {})
    },
    ...options
  });
  const contentType = response.headers.get("content-type") || "";
  const payload = contentType.includes("application/json")
    ? await response.json()
    : null;
  if (!response.ok) {
    throw new ApiError(
      payload?.error || `请求失败（${response.status}）`,
      response.status,
      payload?.code
    );
  }
  return payload;
}

function requestId() {
  if (globalThis.crypto?.randomUUID) return globalThis.crypto.randomUUID();
  return `draw-${Date.now()}-${Math.random().toString(36).slice(2, 12)}`;
}

export class GameStore extends EventTarget {
  constructor() {
    super();
    this.state = {
      loaded: false,
      bootstrap: null,
      activePackId: localStorage.getItem("poke-draw-active-pack") || "archive-starlight",
      currentCard: null,
      currentCards: [],
      lastDraw: null,
      collection: [],
      collectionStats: null,
      soundEnabled: localStorage.getItem("poke-draw-sound") !== "off"
    };
  }

  subscribe(listener) {
    this.addEventListener("change", () => listener(this.state));
    return () => this.removeEventListener("change", listener);
  }

  emit(reason = "update") {
    this.dispatchEvent(new CustomEvent("change", { detail: { reason } }));
  }

  async bootstrap() {
    const bootstrap = await request("/api/bootstrap");
    this.state.bootstrap = bootstrap;
    this.state.loaded = true;
    const selectable = this.selectablePacks(bootstrap);
    if (!selectable.some((pack) => pack.id === this.state.activePackId)) {
      const selection = selectable[0];
      this.state.activePackId = selection?.id || "archive-starlight";
      localStorage.setItem("poke-draw-active-pack", this.state.activePackId);
    }
    this.emit("bootstrap");
    return bootstrap;
  }

  selectablePacks(bootstrap = this.state.bootstrap) {
    if (!bootstrap) return [];
    return bootstrap.packs.filter((pack) => pack.unlimited || pack.inventory > 0);
  }

  get activePack() {
    return this.state.bootstrap?.packs.find(
      (pack) => pack.id === this.state.activePackId
    ) || null;
  }

  setActivePack(packId) {
    if (!this.selectablePacks().some((pack) => pack.id === packId)) return false;
    this.state.activePackId = packId;
    localStorage.setItem("poke-draw-active-pack", packId);
    this.emit("pack-change");
    return true;
  }

  setSoundEnabled(enabled) {
    this.state.soundEnabled = Boolean(enabled);
    localStorage.setItem("poke-draw-sound", enabled ? "on" : "off");
    this.emit("sound");
  }

  async draw(packId = this.state.activePackId) {
    const payload = await request(`/api/packs/${encodeURIComponent(packId)}/draw`, {
      method: "POST",
      body: JSON.stringify({ requestId: requestId() })
    });
    const cards = payload.cards || (payload.card ? [payload.card] : []);
    this.state.currentCards = cards;
    this.state.currentCard = this.state.currentCards[0] || null;
    this.state.lastDraw = payload;
    const bootstrap = this.state.bootstrap;
    if (bootstrap) {
      const rewards = payload.progression?.rewards || [];
      const packs = bootstrap.packs.map((pack) => {
        const reward = rewards.find((item) => item.packId === pack.id);
        if (payload.pack?.id !== pack.id && !reward) return pack;
        const nextPack = payload.pack?.id === pack.id
          ? { ...pack, ...payload.pack }
          : pack;
        return reward
          ? { ...nextPack, inventory: Number(reward.inventory) || 0 }
          : nextPack;
      });
      this.state.bootstrap = {
        ...bootstrap,
        user: payload.user || bootstrap.user,
        packs,
        stats: payload.stats || bootstrap.stats,
        trophies: payload.trophies || bootstrap.trophies,
        recent: [...cards, ...(bootstrap.recent || [])].slice(0, 12)
      };
      const selectable = this.selectablePacks(this.state.bootstrap);
      if (!selectable.some((pack) => pack.id === this.state.activePackId)) {
        const selection = selectable[0];
        this.state.activePackId = selection?.id || "archive-starlight";
        localStorage.setItem("poke-draw-active-pack", this.state.activePackId);
      }
    }
    this.emit("draw");
    return payload;
  }

  async claimShopOffer(packId) {
    const payload = await request(`/api/shop/offers/${encodeURIComponent(packId)}/claim`, {
      method: "POST",
      body: "{}"
    });
    const bootstrap = this.state.bootstrap;
    if (bootstrap) {
      const packs = bootstrap.packs.map((pack) =>
        pack.id === payload.pack?.id
          ? {
            ...pack,
            ...payload.pack,
            pity: pack.pity
          }
          : pack
      );
      const shopPatch = payload.shopPatch || {};
      const shop = bootstrap.shop
        ? {
          ...bootstrap.shop,
          ...shopPatch,
          offers: bootstrap.shop.offers.map((offer) =>
            offer.packId === payload.offer?.packId
              ? {
                ...offer,
                claimed: true,
                claimedAt: payload.offer?.claimedAt || null,
                pack: {
                  ...offer.pack,
                  inventory: payload.pack?.inventory ?? offer.pack.inventory
                }
              }
              : offer
          )
        }
        : bootstrap.shop;
      this.state.bootstrap = {
        ...bootstrap,
        user: payload.user || bootstrap.user,
        shop,
        packs
      };
    }
    this.emit("shop-claim");
    return payload;
  }

  async loadCollection(
    filters = {},
    { includeStats = true, append = false } = {}
  ) {
    const params = new URLSearchParams();
    for (const [key, value] of Object.entries(filters)) {
      if (value !== undefined && value !== null && value !== "" && value !== false) {
        params.set(key, value === true ? "1" : String(value));
      }
    }
    if (!includeStats) params.set("stats", "0");
    const payload = await request(`/api/collection?${params}`);
    if (append) {
      const seen = new Set(
        this.state.collection.map((card) => card.instanceId)
      );
      this.state.collection = [
        ...this.state.collection,
        ...payload.cards.filter((card) => !seen.has(card.instanceId))
      ];
    } else {
      this.state.collection = payload.cards;
    }
    if (payload.stats) this.state.collectionStats = payload.stats;
    this.emit("collection");
    return payload;
  }

  async setFavorite(instanceId, favorite) {
    const payload = await request(
      `/api/collection/${encodeURIComponent(instanceId)}/favorite`,
      {
        method: "PATCH",
        body: JSON.stringify({ favorite })
      }
    );
    if (this.state.currentCard?.instanceId === instanceId) {
      this.state.currentCard.favorite = payload.favorite;
    }
    this.state.collection = this.state.collection.map((card) =>
      card.instanceId === instanceId
        ? { ...card, favorite: payload.favorite }
        : card
    );
    const bootstrap = this.state.bootstrap;
    if (bootstrap && payload.stats) {
      this.state.bootstrap = {
        ...bootstrap,
        stats: payload.stats,
        trophies: payload.trophies || bootstrap.trophies
      };
    }
    this.emit("favorite");
    return payload;
  }

  async loadCard(instanceId) {
    return request(`/api/cards/${encodeURIComponent(instanceId)}`);
  }

  async loadDraws(limit = 20) {
    const payload = await request(`/api/draws?limit=${limit}`);
    return payload.draws;
  }

  get user() {
    return this.state.bootstrap?.user || {
      level: 1,
      xp: 0,
      xpNeeded: 10,
      streak: 0
    };
  }

  get stats() {
    return this.state.bootstrap?.stats || {
      totalPulls: 0,
      totalCards: 0,
      uniqueSpecies: 0,
      favoriteCount: 0,
      bestRarity: null,
      rarityCounts: {},
      typeCounts: {},
      regionCounts: {}
    };
  }
}

export const store = new GameStore();
