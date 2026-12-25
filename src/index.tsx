import { definePlugin, routerHook } from "@decky/api";
import { ButtonItem, DialogButton, DropdownItem, Focusable, Navigation, PanelSection, PanelSectionRow, staticClasses } from "@decky/ui";
import { FC } from "react";
import { FaCog, FaCube, FaPlay } from "react-icons/fa";
import { backend, FilterLevel } from "./backend";
import { CreatePage } from "./CreatePage";
import { CloudSection, DoodcraftPage } from "./Doodcraft";
import { InstancePage } from "./InstancePage";
import { play, syncLibrary } from "./library";
import { installUpdate } from "./selfUpdate";
import { Busy, Note, prompt, toast, useLoad, useTask } from "./ui";

const ROUTE = "/prism-deck";

function open(path: string) {
  Navigation.Navigate(`${ROUTE}/${path}`);
  Navigation.CloseSideMenus();
}

const Parents: FC = () => {
  const { data: settings, error, setData } = useLoad(backend.getSettings);
  const { run } = useTask();
  if (!settings) return error ? <Note>{error}</Note> : null;

  // null means the prompt was cancelled.
  const askPin = async () => (settings.has_pin ? await prompt("Parent PIN", undefined, true) : "");

  const changeFilter = (level: FilterLevel) =>
    run("Saving", async () => {
      const pin = await askPin();
      if (pin === null) return setData({ ...settings });
      setData(await backend.setFilter(level, pin));
    });
  const changePin = () =>
    run("Saving", async () => {
      const old = await askPin();
      if (old === null) return;
      const next = await prompt("New PIN", "4 to 8 digits. Leave empty for no PIN.", true);
      if (next === null) return;
      setData(await backend.setPin(next, old));
      toast("Prism Deck", next ? "PIN saved" : "PIN removed");
    });

  return (
    <PanelSection title="Parents">
      <PanelSectionRow>
        <DropdownItem
          label="Mod filter"
          description="Modrinth has no age ratings. This hides mods by keywords and popularity, so it can miss some."
          rgOptions={[
            { data: "young", label: "Younger kids" },
            { data: "older", label: "Older kids" },
            { data: "off", label: "Off" },
          ]}
          selectedOption={settings.filter}
          onChange={(o) => changeFilter(o.data)}
        />
      </PanelSectionRow>
      <PanelSectionRow>
        <ButtonItem
          layout="below"
          description={settings.has_pin ? undefined : "Without a PIN, anyone can turn the filter off."}
          onClick={changePin}
        >
          {settings.has_pin ? "Change PIN" : "Set a PIN"}
        </ButtonItem>
      </PanelSectionRow>
    </PanelSection>
  );
};

const PluginUpdateSection: FC = () => {
  // Being offline is not worth an error here.
  const { data: update } = useLoad(() => backend.pluginUpdate().catch(() => null));
  const { busy, run } = useTask();
  if (!update) return null;
  return (
    <PanelSection title="Plugin update">
      <PanelSectionRow>
        <ButtonItem layout="below" disabled={!!busy} onClick={() => run("Updating", () => installUpdate(update))}>
          Update Prism Deck to {update.version}
        </ButtonItem>
      </PanelSectionRow>
    </PanelSection>
  );
};

const Panel: FC = () => {
  const { data: instances, error, reload } = useLoad(backend.listInstances);
  const { busy, run } = useTask();
  const sync = () =>
    run("Syncing", async () => {
      const { added, removed } = await syncLibrary();
      await reload();
      toast("Steam library", added || removed ? `${added} added, ${removed} removed` : "Already in sync");
    });

  return (
    <>
      <PluginUpdateSection />
      <PanelSection title="Instances">
        {error && <Note>{error}</Note>}
        {busy && <Busy text={busy} />}
        {instances?.length === 0 && <Note>None yet. Create your first one below.</Note>}
        {instances?.map((i) => (
          <PanelSectionRow key={i.id}>
            <Focusable style={{ display: "flex", alignItems: "center", gap: 8, padding: "6px 0" }}>
              <div style={{ flexGrow: 1, minWidth: 0 }}>
                <div style={{ overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>{i.name}</div>
                <div style={{ fontSize: 12, opacity: 0.7 }}>{i.minecraft}</div>
              </div>
              <DialogButton
                style={{ width: 44, minWidth: 0, padding: 12 }}
                disabled={!!busy}
                onClick={() =>
                  run("Starting", async () => {
                    await play(i.id);
                    Navigation.CloseSideMenus();
                  })
                }
              >
                <FaPlay />
              </DialogButton>
              <DialogButton
                style={{ width: 44, minWidth: 0, padding: 12 }}
                onClick={() => open(`instance/${encodeURIComponent(i.id)}`)}
              >
                <FaCog />
              </DialogButton>
            </Focusable>
          </PanelSectionRow>
        ))}
        <PanelSectionRow>
          <ButtonItem layout="below" disabled={!!error} onClick={() => open("new")}>
            New instance
          </ButtonItem>
        </PanelSectionRow>
        <PanelSectionRow>
          <ButtonItem layout="below" disabled={!!busy || !!error} onClick={sync}>
            Sync Steam library
          </ButtonItem>
        </PanelSectionRow>
      </PanelSection>
      <CloudSection open={() => open("doodcraft")} onChanged={reload} />
      <Parents />
    </>
  );
};

export default definePlugin(() => {
  routerHook.addRoute(`${ROUTE}/new`, CreatePage, { exact: true });
  routerHook.addRoute(`${ROUTE}/instance/:id`, InstancePage, { exact: true });
  routerHook.addRoute(`${ROUTE}/doodcraft`, DoodcraftPage, { exact: true });
  syncLibrary().catch((e) => console.warn("[Prism Deck] startup sync skipped:", e));
  backend
    .pluginUpdate()
    .then((u) => u && toast("Prism Deck", `Version ${u.version} is available. Open the plugin to update.`))
    .catch(() => undefined);

  return {
    name: "Prism Deck",
    titleView: <div className={staticClasses.Title}>Prism Deck</div>,
    content: <Panel />,
    icon: <FaCube />,
    onDismount() {
      routerHook.removeRoute(`${ROUTE}/new`);
      routerHook.removeRoute(`${ROUTE}/instance/:id`);
      routerHook.removeRoute(`${ROUTE}/doodcraft`);
    },
  };
});
