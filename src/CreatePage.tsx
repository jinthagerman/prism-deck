import { DialogButton, DropdownItem, Field, Navigation, TextField, ToggleField } from "@decky/ui";
import { FC, useEffect, useState } from "react";
import { backend, DefaultMod } from "./backend";
import { syncLibrary } from "./library";
import { Busy, message, Note, Page, toast, useLoad, useTask } from "./ui";

export const CreatePage: FC = () => {
  const { data, error } = useLoad(backend.minecraftVersions);
  const { busy, run } = useTask();
  const [name, setName] = useState("");
  const [server, setServer] = useState("");
  const [chosen, setChosen] = useState<string>();
  const [serverNote, setServerNote] = useState("");

  const version = chosen ?? data?.default ?? undefined;
  const [mods, setMods] = useState<DefaultMod[]>();
  const [modsError, setModsError] = useState("");
  const [off, setOff] = useState<string[]>([]);
  useEffect(() => {
    if (!version) return;
    let current = true; // ignore answers for a version that is no longer selected
    setMods(undefined);
    setModsError("");
    backend
      .defaultMods(version)
      .then((m) => current && setMods(m))
      .catch((e) => current && setModsError(message(e)));
    return () => {
      current = false;
    };
  }, [version]);
  const controls = mods?.find((m) => m.controls);
  const noControls = !!controls && (!controls.available || off.includes(controls.id));

  const check = () =>
    run("Asking the server", async () => {
      setServerNote("");
      const found = await backend.checkServer(server);
      if (found.version && data?.versions.some((v) => v.version === found.version)) {
        setChosen(found.version);
        setServerNote(`The server runs Minecraft ${found.version}, so that version is now selected.`);
      } else {
        setServerNote(`The server answered "${found.name}". Pick the matching version yourself.`);
      }
    });

  const create = () =>
    run("Getting ready", async () => {
      const made = await backend.create(name, version!, server, off);
      await syncLibrary();
      toast(made.name, made.skipped.length ? `Added, without: ${made.skipped.join(", ")}` : "Added to your library");
      Navigation.NavigateBack();
    });

  return (
    <Page title="New Minecraft instance">
      <TextField label="Name" value={name} disabled={!!busy} onChange={(e) => setName(e.target.value)} />
      <Field
        label="Server address (optional)"
        description="The game joins this server when it starts."
        childrenLayout="below"
      >
        <div style={{ display: "flex", gap: 12, alignItems: "center" }}>
          <div style={{ flexGrow: 1 }}>
            <TextField
              value={server}
              disabled={!!busy}
              onChange={(e) => {
                setServer(e.target.value);
                setServerNote("");
              }}
            />
          </div>
          <DialogButton style={{ width: 180, minWidth: 0 }} disabled={!!busy || !data || !server.trim()} onClick={check}>
            Find version
          </DialogButton>
        </div>
      </Field>
      {serverNote && <Note>{serverNote}</Note>}
      {error && <Note>{error}</Note>}
      {data && (
        <DropdownItem
          label="Minecraft version"
          description="To play together, everyone needs the same version."
          rgOptions={data.versions.map((v) => ({
            data: v.version,
            label: v.ready ? v.version : `${v.version} (default mods not ready)`,
          }))}
          selectedOption={version}
          disabled={!!busy}
          onChange={(o) => setChosen(o.data)}
        />
      )}
      {mods?.map((mod) => (
        <ToggleField
          key={mod.id}
          label={mod.title}
          description={mod.available ? undefined : `Not ready for Minecraft ${version} yet`}
          checked={mod.available && !off.includes(mod.id)}
          disabled={!!busy || !mod.available}
          onChange={(on) => setOff((o) => (on ? o.filter((id) => id !== mod.id) : [...o, mod.id]))}
        />
      ))}
      {version && !mods && !modsError && <Busy text="Checking the default mods" />}
      {modsError && <Note>{modsError}</Note>}
      {noControls && <Note>Without the controller mod, the Deck's buttons will not work well in Minecraft.</Note>}
      {busy || (!data && !error) ? (
        <Busy text={busy ?? "Loading versions"} />
      ) : (
        <DialogButton style={{ marginTop: 16 }} disabled={!name.trim() || !version} onClick={create}>
          Create
        </DialogButton>
      )}
    </Page>
  );
};
