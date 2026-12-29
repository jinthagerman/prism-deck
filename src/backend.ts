import { call } from "@decky/api";

export interface Instance {
  id: string;
  name: string;
  minecraft: string;
  loader: string | null;
  server: string;
}
export interface Mod {
  file: string;
  enabled: boolean;
  project: string | null;
  title: string;
  version: string;
  icon: string;
  controls: boolean;
}
export interface DefaultMod {
  id: string;
  title: string;
  available: boolean;
  controls: boolean;
}
export interface Hit {
  id: string;
  title: string;
  description: string;
  icon: string;
  downloads: number;
  needs_server: boolean;
}
export type FilterLevel = "young" | "older" | "off";
export interface Settings {
  filter: FilterLevel;
  has_pin: boolean;
}
export interface MinecraftVersion {
  version: string;
  ready: boolean;
}
export interface PluginUpdate {
  version: string;
  url: string;
  sha256: string;
}
export interface LocalWorld {
  folder: string;
  name: string;
  minecraft: string;
  bytes: number;
}
export interface Account {
  uuid: string;
  name: string;
}
export interface Me {
  name: string;
  role: "kid" | "parent";
  account: Account | null;
  friends: Account[];
}
export type Action = "start" | "stop" | "restart";
export interface CloudWorld {
  id: number;
  name: string;
  owner: string;
  status: string;
  address: string | null;
  actions: Action[];
  minecraft: string | null;
  canExport: boolean;
  /** The instance on this Deck that joins it, and whether its Minecraft version is right. */
  instance: string | null;
  fits: boolean;
}
export interface Plan {
  id: string;
  name: string;
  mods?: { server: string[]; playersOnly: string[]; leftOut: { file: string; why: string }[] };
  players?: { invited: string[]; notFound: string[] };
  other_owner: boolean;
  other_worlds: string[];
}
export interface Move {
  id: string;
  name: string;
  state: "sending" | "building" | "starting" | "asleep" | "done" | "failed";
  world: number | null;
}
export interface Made {
  id: string;
  name: string;
  skipped: string[];
}
export type Shortcuts = Record<string, { appid: number; name: string }>;

type Reply<T> = { ok: true; data: T } | { ok: false; error: string };

const method =
  <A extends any[], R>(name: string) =>
  async (...args: A): Promise<R> => {
    const reply = await call<A, Reply<R>>(name, ...args);
    if (!reply.ok) throw new Error(reply.error);
    return reply.data;
  };

export const backend = {
  getSettings: method<[], Settings>("get_settings"),
  setFilter: method<[level: FilterLevel, pin: string], Settings>("set_filter"),
  setPin: method<[newPin: string, oldPin: string], Settings>("set_pin"),
  getShortcuts: method<[steamId: string], Shortcuts>("get_shortcuts"),
  setShortcuts: method<[steamId: string, shortcuts: Shortcuts], void>("set_shortcuts"),
  minecraftVersions: method<[], { versions: MinecraftVersion[]; default: string | null }>("minecraft_versions"),
  checkServer: method<[address: string], { name: string; version: string | null; ready: boolean }>("check_server"),
  listInstances: method<[], Instance[]>("list_instances"),
  defaultMods: method<[mc: string], DefaultMod[]>("default_mods"),
  create: method<[name: string, mc: string, server: string, without: string[]], Made>("create"),
  listMods: method<[id: string], Mod[]>("list_mods"),
  searchMods: method<
    [id: string, query: string, offset: number],
    { hits: Hit[]; next: number | null; blocked: boolean }
  >("search_mods"),
  addMod: method<[id: string, project: string], string[]>("add_mod"),
  removeMod: method<[id: string, file: string], void>("remove_mod"),
  toggleMod: method<[id: string, file: string, enabled: boolean], void>("toggle_mod"),
  update: method<[id: string], number>("update"),
  upgradePlan: method<[id: string, target: string], { lost: string[] }>("upgrade_plan"),
  upgrade: method<[id: string, target: string], number>("upgrade"),
  listWorlds: method<[id: string], LocalWorld[]>("list_worlds"),
  pluginUpdate: method<[], PluginUpdate | null>("plugin_update"),
};

/** Worlds on doodcraft. Every call names the Steam account, because each one signs in as its own person. */
export const cloud = {
  status: method<[steamId: string], { url: string; name: string; role: string } | null>("cloud_status"),
  find: method<[address: string], { url: string; people: { id: number; name: string }[] }>("cloud_find"),
  pair: method<[steamId: string, url: string, user: number, pin: string], unknown>("cloud_pair"),
  unpair: method<[steamId: string], void>("cloud_unpair"),
  me: method<[steamId: string], Me>("cloud_me"),
  setAccount: method<[steamId: string, name: string], Account>("cloud_set_account"),
  worlds: method<[steamId: string], { reachable: boolean; worlds: CloudWorld[] }>("cloud_list_worlds"),
  power: method<[steamId: string, world: number, action: Action], void>("cloud_power"),
  wake: method<[steamId: string, instance: string], { moving: boolean }>("cloud_wake"),
  getInstance: method<[steamId: string, world: number], Made>("cloud_get_instance"),
  plan: method<[steamId: string, instance: string, folder: string, name: string, players: string[]], Plan>("cloud_plan"),
  cancel: method<[steamId: string, move: string], void>("cloud_cancel"),
  send: method<[steamId: string, move: string], void>("cloud_send"),
  moves: method<[steamId: string], Move[]>("cloud_moves"),
  bringBack: method<[steamId: string, world: number], Made>("cloud_bring_back"),
};

export const message = (e: unknown) => (e instanceof Error ? e.message : String(e));
