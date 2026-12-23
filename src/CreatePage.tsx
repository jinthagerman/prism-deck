import { DialogButton, DropdownItem, Field, Navigation, TextField } from "@decky/ui";
import { FC, useState } from "react";
import { backend } from "./backend";
import { syncLibrary } from "./library";
import { Busy, Note, Page, toast, useLoad, useTask } from "./ui";

export const CreatePage: FC = () => {
  const { data, error } = useLoad(backend.minecraftVersions);
  const { busy, run } = useTask();
  const [name, setName] = useState("");
  const [server, setServer] = useState("");
  const [chosen, setChosen] = useState<string>();
  const [serverNote, setServerNote] = useState("");

  const version = chosen ?? data?.default ?? undefined;
  const ready = data?.versions.find((v) => v.version === version)?.ready ?? true;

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
      const made = await backend.create(name, version!, server);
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
            label: v.ready ? v.version : `${v.version} (no controller support)`,
          }))}
          selectedOption={version}
          disabled={!!busy}
          onChange={(o) => setChosen(o.data)}
        />
      )}
      {!ready && <Note>The controller mod does not support this version, so the buttons will not work well.</Note>}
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
