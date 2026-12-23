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
  create: method<[name: string, mc: string, server: string, without: string[]], { id: string; name: string; skipped: string[] }>("create"),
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
  pluginUpdate: method<[], PluginUpdate | null>("plugin_update"),
};

export const message = (e: unknown) => (e instanceof Error ? e.message : String(e));
