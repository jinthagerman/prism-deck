import { DialogButton, DropdownItem, Field, Focusable, Tabs, TextField, ToggleField, useParams } from "@decky/ui";
import { FC, ReactNode, useState } from "react";
import { FaTrash } from "react-icons/fa";
import { backend, Hit, Instance } from "./backend";
import { play } from "./library";
import { LocalWorlds } from "./LocalWorlds";
import { Busy, confirm, Icon, Note, toast, useLoad, useTask } from "./ui";

const NO_CONTROLS = "The Deck's buttons will not work well in Minecraft without it.";

type Task = ReturnType<typeof useTask>;

const Installed: FC<{ instance: Instance; task: Task }> = ({ instance, task: { busy, run } }) => {
  const { data: mods, error, reload } = useLoad(() => backend.listMods(instance.id));
  if (error) return <Note>{error}</Note>;
  if (!mods) return <Busy text="Looking at mods" />;
  return (
    <>
      {busy && <Busy text={busy} />}
      {!mods.length && <Note>No mods installed.</Note>}
      {mods.map((mod) => (
        <Focusable key={mod.file} style={{ display: "flex", gap: 12, alignItems: "center" }}>
          <div style={{ flexGrow: 1 }}>
            <ToggleField
              icon={<Icon url={mod.icon} />}
              label={mod.title}
              description={mod.controls ? "Makes the controls work" : mod.version || "Not from Modrinth"}
              checked={mod.enabled}
              disabled={!!busy}
              onChange={(on) =>
                run("Saving", async () => {
                  try {
                    if (!on && mod.controls && !(await confirm(`Turn off ${mod.title}?`, NO_CONTROLS, "Turn off"))) return;
                    await backend.toggleMod(instance.id, mod.file, on);
                  } finally {
                    await reload();
                  }
                })
              }
            />
          </div>
          <DialogButton
            style={{ width: 48, minWidth: 0, padding: 12 }}
            disabled={!!busy}
            onClick={async () => {
              const warning = mod.controls ? NO_CONTROLS : "Things it added to your worlds will disappear.";
              if (!(await confirm(`Remove ${mod.title}?`, warning, "Remove"))) return;
              run("Removing", async () => {
                await backend.removeMod(instance.id, mod.file);
                await reload();
              });
            }}
          >
            <FaTrash />
          </DialogButton>
        </Focusable>
      ))}
    </>
  );
};

const Search: FC<{ instance: Instance; task: Task }> = ({ instance, task: { busy, run } }) => {
  const [query, setQuery] = useState("");
  const [searched, setSearched] = useState("");
  const [added, setAdded] = useState<string[]>([]);
  const { data, error, setData } = useLoad(() => backend.searchMods(instance.id, "", 0));

  const search = () =>
    run("Searching", async () => {
      setData(await backend.searchMods(instance.id, query, 0));
      setSearched(query);
    });
  const more = () =>
    run("Loading more", async () => {
      const page = await backend.searchMods(instance.id, searched, data!.next!);
      setData({ ...page, hits: [...data!.hits, ...page.hits] });
    });
  const add = (hit: Hit) =>
    run(`Adding ${hit.title}`, async () => {
      const titles = await backend.addMod(instance.id, hit.id);
      setAdded((a) => [...a, hit.id]);
      const extra = titles.length - 1;
      toast(hit.title, extra > 0 ? `Added, with ${extra} more it needs` : "Added");
    });

  return (
    <>
      <Focusable style={{ display: "flex", gap: 12, alignItems: "center" }}>
        <div style={{ flexGrow: 1 }}>
          <TextField
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Enter") search();
            }}
          />
        </div>
        <DialogButton style={{ width: 140, minWidth: 0 }} disabled={!!busy} onClick={search}>
          Search
        </DialogButton>
      </Focusable>
      {busy && <Busy text={busy} />}
      {error && !data && <Note>{error}</Note>}
      {!data && !error && <Busy text="Loading popular mods" />}
      {data?.blocked && <Note>The content filter blocks that search.</Note>}
      {data && !data.blocked && !data.hits.length && <Note>Nothing found for Minecraft {instance.minecraft}.</Note>}
      {data?.hits.map((hit) => (
        <Field
          key={hit.id}
          icon={<Icon url={hit.icon} />}
          label={hit.title}
          description={
            <>
              {hit.description}
              {instance.server && hit.needs_server && <div>The server needs this mod too.</div>}
            </>
          }
        >
          <DialogButton
            style={{ width: 110, minWidth: 0 }}
            disabled={!!busy || added.includes(hit.id)}
            onClick={() => add(hit)}
          >
            {added.includes(hit.id) ? "Added" : "Add"}
          </DialogButton>
        </Field>
      ))}
      {data?.next != null && (
        <DialogButton style={{ marginTop: 12 }} disabled={!!busy} onClick={more}>
          More
        </DialogButton>
      )}
    </>
  );
};

const Update: FC<{ instance: Instance; task: Task; onChanged: () => void }> = ({
  instance,
  task: { busy, run },
  onChanged,
}) => {
  const { data } = useLoad(backend.minecraftVersions);
  const [target, setTarget] = useState<string>();
  const at = data?.versions.findIndex((v) => v.version === instance.minecraft) ?? -1;
  const newer = at > 0 ? data!.versions.slice(0, at) : [];
  const selected = target ?? (newer.find((v) => v.ready) ?? newer[0])?.version;

  const upgrade = () =>
    run("Checking mods", async () => {
      const { lost } = await backend.upgradePlan(instance.id, selected);
      const sure = await confirm(
        `Move to Minecraft ${selected}?`,
        <>
          <p>Worlds are backed up first. They cannot go back to {instance.minecraft} after being opened.</p>
          {instance.server && <p>The server has to run {selected} too, or you will not be able to join.</p>}
          {lost.length > 0 && <p>These mods are not ready yet and will be turned off: {lost.join(", ")}</p>}
          {lost.some((m) => m.startsWith("Controlify")) && <p>{NO_CONTROLS}</p>}
        </>,
        "Move",
      );
      if (!sure) return;
      await backend.upgrade(instance.id, selected);
      toast(instance.name, `Now on Minecraft ${selected}`);
      onChanged();
    });

  return (
    <>
      {busy && <Busy text={busy} />}
      <Field label="Update mods" description={`Stays on Minecraft ${instance.minecraft}.`}>
        <DialogButton
          disabled={!!busy}
          onClick={() =>
            run("Checking for updates", async () => {
              const count = await backend.update(instance.id);
              toast(instance.name, count ? `Updated ${count} mod${count > 1 ? "s" : ""}` : "Everything is up to date");
            })
          }
        >
          Update
        </DialogButton>
      </Field>
      {newer.length > 0 ? (
        <>
          <DropdownItem
            label="Move to a newer Minecraft"
            rgOptions={newer.map((v) => ({ data: v.version, label: v.ready ? v.version : `${v.version} (default mods not ready)` }))}
            selectedOption={selected}
            disabled={!!busy}
            onChange={(o) => setTarget(o.data)}
          />
          <DialogButton disabled={!!busy} onClick={upgrade}>
            Move to {selected}
          </DialogButton>
        </>
      ) : (
        data && <Note>This is the newest Minecraft version.</Note>
      )}
    </>
  );
};

export const InstancePage: FC = () => {
  const { id } = useParams<{ id: string }>();
  const [tab, setTab] = useState("installed");
  const task = useTask();
  const { data: instance, error, reload } = useLoad(async () => {
    const wanted = decodeURIComponent(id);
    const found = (await backend.listInstances()).find((i) => i.id === wanted);
    if (!found) throw new Error("That instance no longer exists.");
    return found;
  });

  if (!instance) {
    return <div style={{ padding: "64px 48px" }}>{error ? <Note>{error}</Note> : <Busy text="Loading" />}</div>;
  }
  const props = { instance, task };
  const shown = (content: ReactNode) => <div style={{ paddingBottom: 48 }}>{content}</div>;
  const local = { id: "worlds", title: "Worlds", content: shown(<LocalWorlds {...props} onMoved={reload} />) };
  return (
    <div style={{ marginTop: 40, height: "calc(100% - 40px)", display: "flex", flexDirection: "column" }}>
      <Focusable style={{ display: "flex", alignItems: "center", gap: 16, padding: "12px 48px 0" }}>
        <div style={{ flexGrow: 1 }}>
          <h2 style={{ margin: 0 }}>{instance.name}</h2>
          <div style={{ opacity: 0.7 }}>
            Minecraft {instance.minecraft}
            {instance.server && ` · ${instance.server}`}
          </div>
        </div>
        <DialogButton
          style={{ width: 160, minWidth: 0 }}
          disabled={!!task.busy}
          onClick={() => task.run("Starting", () => play(instance.id))}
        >
          Play
        </DialogButton>
      </Focusable>
      <div style={{ flexGrow: 1, minHeight: 0 }}>
        <Tabs
          activeTab={tab}
          onShowTab={setTab}
          autoFocusContents
          tabs={
            instance.loader === "Fabric"
              ? [
                  { id: "installed", title: "Mods", content: shown(<Installed {...props} />) },
                  { id: "search", title: "Add mods", content: shown(<Search {...props} />) },
                  { id: "update", title: "Update", content: shown(<Update {...props} onChanged={reload} />) },
                  local,
                ]
              : [
                  {
                    id: "installed",
                    title: "Mods",
                    content: shown(
                      <Note>
                        This instance uses {instance.loader ?? "no mod loader"}. You can play it here, but mods can only be
                        managed on Fabric instances.
                      </Note>,
                    ),
                  },
                  local,
                ]
          }
        />
      </div>
    </div>
  );
};
