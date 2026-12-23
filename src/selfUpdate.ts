import { PluginUpdate } from "./backend";

const UPDATE = 2; // PluginInstallType.UPDATE in Decky Loader

/** Ask Decky to update this plugin. Decky shows its own confirmation, checks the hash and swaps the files. */
export async function installUpdate(update: PluginUpdate) {
  const decky = (window as any).DeckyBackend;
  if (!decky?.call) throw new Error("This version of Decky cannot update the plugin. Install the ZIP again instead.");
  await decky.call("utilities/install_plugin", update.url, "Prism Deck", update.version, update.sha256, UPDATE);
}
