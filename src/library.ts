import { backend, cloud, Instance, Shortcuts } from "./backend";
import { drawArt } from "./art";
import { toast } from "./ui";

const FLATPAK = "/usr/bin/flatpak";
const PRISM = "org.prismlauncher.PrismLauncher";

const sleep = (ms: number) => new Promise((r) => setTimeout(r, ms));

/** The signed-in Steam account, once Steam has loaded its library. */
export async function steamReady(): Promise<string> {
  for (let i = 0; i < 60; i++) {
    const id = window.App?.m_CurrentUser?.strSteamID;
    // Without a loaded library, every existing entry would look deleted and be added twice.
    if (id && window.appStore?.m_bIsInitialized !== false && window.appStore?.allApps?.length) return id;
    await sleep(1000);
  }
  throw new Error("Steam's library did not finish loading.");
}

function launchOptions(id: string) {
  const quoted = id.replace(/(["\\$`])/g, "\\$1");
  return `run ${PRISM} --launch "${quoted}"`;
}

async function addEntry(instance: Instance): Promise<number> {
  const appid = await SteamClient.Apps.AddShortcut(instance.name, FLATPAK, "/usr/bin/", launchOptions(instance.id));
  if (!appid) throw new Error(`Steam could not add ${instance.name}.`);
  // Steam derives the name from the program and may ignore the options above, so set them again.
  await sleep(500);
  SteamClient.Apps.SetShortcutName(appid, instance.name);
  SteamClient.Apps.SetAppLaunchOptions(appid, launchOptions(instance.id));
  try {
    await SteamClient.Apps.SetCustomArtworkForApp(appid, drawArt(instance.name, 600, 900), "png", 0);
    await SteamClient.Apps.SetCustomArtworkForApp(appid, drawArt(instance.name, 920, 430), "png", 3);
    await SteamClient.Apps.SetCustomArtworkForApp(appid, drawArt("", 1920, 620, instance.name), "png", 1);
  } catch (e) {
    console.warn("[Prism Deck] could not set artwork", e);
  }
  return appid;
}

async function runSync() {
  const steamId = await steamReady();
  const instances = await backend.listInstances(); // throws if the folder is unavailable
  const known: Shortcuts = { ...(await backend.getShortcuts(steamId)) };
  let added = 0;
  let removed = 0;

  for (const id of Object.keys(known)) {
    if (instances.some((i) => i.id === id)) continue;
    // Only entries this plugin created are ever in this list.
    if (appStore.GetAppOverviewByAppID(known[id].appid)) SteamClient.Apps.RemoveShortcut(known[id].appid);
    delete known[id];
    await backend.setShortcuts(steamId, known);
    removed++;
  }
  for (const instance of instances) {
    const entry = known[instance.id];
    if (entry && appStore.GetAppOverviewByAppID(entry.appid)) {
      if (entry.name === instance.name) continue;
      SteamClient.Apps.SetShortcutName(entry.appid, instance.name);
      known[instance.id] = { ...entry, name: instance.name };
    } else {
      known[instance.id] = { appid: await addEntry(instance), name: instance.name };
      added++;
    }
    // Save after each one, so an interruption cannot leave an untracked entry behind.
    await backend.setShortcuts(steamId, known);
  }
  return { added, removed };
}

let queue: Promise<unknown> = Promise.resolve();

/** Make the Steam library match Prism's instances. Calls run one after another. */
export function syncLibrary(): Promise<{ added: number; removed: number }> {
  const next = queue.then(runSync, runSync);
  queue = next.catch(() => undefined);
  return next;
}

export async function play(id: string) {
  // Joining wakes a doodcraft world as well, so this only shortens the wait.
  steamReady()
    .then((steamId) => cloud.wake(steamId, id))
    .then(({ moving }) => {
      if (moving) toast("Doodcraft", "This world is moving to another game host. Join again in a minute.");
    })
    .catch(() => undefined);
  let entry = (await backend.getShortcuts(await steamReady()))[id];
  if (!entry || !appStore.GetAppOverviewByAppID(entry.appid)) {
    await syncLibrary();
    entry = (await backend.getShortcuts(await steamReady()))[id];
    await sleep(500);
  }
  const app = entry && (appStore.GetAppOverviewByAppID(entry.appid) as any);
  if (!app) throw new Error("This instance is not in the Steam library yet. Try Sync.");
  SteamClient.Apps.RunGame(app.m_gameid ?? app.GetGameID(), "", -1, 100);
}
