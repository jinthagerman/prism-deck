import { ButtonItem, DialogButton, DropdownItem, Field, Focusable, Navigation, PanelSection, PanelSectionRow, TextField } from "@decky/ui";
import { FC, useCallback, useEffect, useRef, useState } from "react";
import { FaPlay } from "react-icons/fa";
import { Action, cloud, CloudWorld, message, Move } from "./backend";
import { play, steamReady, syncLibrary } from "./library";
import { Busy, confirm, Note, Page, prompt, toast, useLoad, useTask } from "./ui";

const POLL_MS = 5000;

const STATUS: Record<string, string> = {
  building: "Being built",
  asleep: "Asleep",
  waking: "Waking up",
  moving: "Moving to another game host. Try again in a minute",
  awake: "Awake",
  stopping: "Going to sleep",
  failed: "Could not be built",
  missing: "Deleted",
  restoring: "Going back to a backup",
  broken: "Needs a parent",
};
const ACTIONS: Record<Action, string> = { start: "Wake", stop: "Put to sleep", restart: "Restart" };
const MOVES: Record<string, string> = {
  sending: "On its way",
  building: "Doodcraft is building it. This takes a few minutes.",
  starting: "Starting for the first time",
  asleep:
    "Built, but not started yet. Wake it on the doodcraft page. If it falls asleep again right away, one of its mods probably doesn't work on a server.",
};
const JOINABLE = ["asleep", "waking", "awake"];
/** Joining is refused for now, but the world gets there by itself. */
const SOON = "moving";

/** Calls now and then every few seconds, one at a time, for as long as the component is shown. */
function usePolling(task: () => Promise<void>) {
  const latest = useRef(task);
  latest.current = task;
  useEffect(() => {
    let timer: ReturnType<typeof setTimeout>;
    let shown = true;
    const tick = async () => {
      await latest.current().catch(() => undefined);
      if (shown) timer = setTimeout(tick, POLL_MS);
    };
    tick();
    return () => {
      shown = false;
      clearTimeout(timer);
    };
  }, []);
}

/** Worlds on their way to doodcraft. Asking also finishes the ones that arrived. */
export function useMoves(onDone: () => void) {
  const [moves, setMoves] = useState<Move[]>([]);
  const check = useCallback(async () => {
    const all = await cloud.moves(await steamReady());
    setMoves(all.filter((m) => m.state !== "done" && m.state !== "failed"));
    for (const m of all) {
      if (m.state === "done") toast(m.name, "Moved to doodcraft. Play joins it now.");
      if (m.state === "failed") toast(m.name, "Doodcraft couldn't build it. Your world is still here, unchanged.");
    }
    if (all.some((m) => m.state === "done")) onDone();
  }, [onDone]);
  usePolling(check);
  return { moves, check };
}

export const MoveNotes: FC<{ moves: Move[] }> = ({ moves }) => (
  <>
    {moves.map((m) => (
      <Note key={m.id}>
        {m.name}: {MOVES[m.state] ?? m.state}
      </Note>
    ))}
  </>
);

function useWorlds() {
  const [found, setFound] = useState<{ signedIn: boolean; reachable: boolean; worlds: CloudWorld[] }>();
  const [error, setError] = useState<string>();
  const reload = useCallback(async () => {
    try {
      const steamId = await steamReady();
      if (await cloud.status(steamId)) setFound({ signedIn: true, ...(await cloud.worlds(steamId)) });
      else setFound({ signedIn: false, reachable: true, worlds: [] });
      setError(undefined);
    } catch (e) {
      setError(message(e));
    }
  }, []);
  usePolling(reload);
  return { found, error, reload };
}

const describe = (w: CloudWorld) => {
  const parts = [STATUS[w.status] ?? "Not answering", w.owner];
  if (w.minecraft) parts.push(w.minecraft);
  return parts.join(" · ");
};

/** Joins a world, making an instance for it first if this Deck has none. */
async function join(world: CloudWorld) {
  let instance = world.instance;
  if (!instance) {
    const made = await cloud.getInstance(await steamReady(), world.id);
    await syncLibrary();
    if (made.skipped.length) toast(made.name, `Added, without: ${made.skipped.join(", ")}`);
    instance = made.id;
  }
  await play(instance);
  Navigation.CloseSideMenus();
}

const wrongVersion = (w: CloudWorld) =>
  w.fits ? null : `The instance on this Deck needs Minecraft ${w.minecraft} to join. Change it in the instance's Update tab.`;

export const CloudSection: FC<{ open: () => void; onChanged: () => void }> = ({ open, onChanged }) => {
  const { found, error } = useWorlds();
  const { moves } = useMoves(onChanged);
  const { busy, run } = useTask();
  return (
    <PanelSection title="Doodcraft">
      {error && <Note>{error}</Note>}
      {busy && <Busy text={busy} />}
      {found && !found.reachable && <Note>The game host is not answering.</Note>}
      <MoveNotes moves={moves} />
      {found?.worlds
        .filter((w) => w.status === SOON || JOINABLE.includes(w.status))
        .map((w) => (
          <PanelSectionRow key={w.id}>
            <Focusable style={{ display: "flex", alignItems: "center", gap: 8, padding: "6px 0" }}>
              <div style={{ flexGrow: 1, minWidth: 0 }}>
                <div style={{ overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>{w.name}</div>
                <div style={{ fontSize: 12, opacity: 0.7 }}>{describe(w)}</div>
              </div>
              <DialogButton
                style={{ width: 44, minWidth: 0, padding: 12 }}
                disabled={!!busy || !w.address || !w.fits || w.status === SOON}
                onClick={() =>
                  run(w.instance ? "Starting" : "Getting the game ready", async () => {
                    await join(w);
                    onChanged();
                  })
                }
              >
                <FaPlay />
              </DialogButton>
            </Focusable>
          </PanelSectionRow>
        ))}
      <PanelSectionRow>
        <ButtonItem layout="below" onClick={open}>
          {found?.signedIn ? "All online worlds" : "Connect to doodcraft"}
        </ButtonItem>
      </PanelSectionRow>
    </PanelSection>
  );
};

const Connect: FC<{ onDone: () => void }> = ({ onDone }) => {
  const { busy, run } = useTask();
  const [address, setAddress] = useState("");
  const [found, setFound] = useState<Awaited<ReturnType<typeof cloud.find>>>();
  const [person, setPerson] = useState<number>();
  const look = () =>
    run("Looking for doodcraft", async () => {
      setFound(undefined);
      const answer = await cloud.find(address);
      setPerson(answer.people[0]?.id);
      setFound(answer);
    });
  const connect = () =>
    run("Connecting", async () => {
      const pin = await prompt("Your doodcraft PIN", undefined, true);
      if (pin === null) return;
      await cloud.pair(await steamReady(), found!.url, person!, pin);
      onDone();
    });
  return (
    <>
      <Note>Doodcraft is your family's own Minecraft server. Its address is the one you open its web page with.</Note>
      <Field label="Address" description="For example 192.168.1.10:8080" childrenLayout="below">
        <div style={{ display: "flex", gap: 12, alignItems: "center" }}>
          <div style={{ flexGrow: 1 }}>
            <TextField value={address} disabled={!!busy} onChange={(e) => setAddress(e.target.value)} />
          </div>
          <DialogButton style={{ width: 140, minWidth: 0 }} disabled={!!busy || !address.trim()} onClick={look}>
            Find
          </DialogButton>
        </div>
      </Field>
      {found && (
        <DropdownItem
          label="Who are you?"
          description="This Steam account stays connected as this person."
          rgOptions={found.people.map((p) => ({ data: p.id, label: p.name }))}
          selectedOption={person}
          disabled={!!busy}
          onChange={(o) => setPerson(o.data)}
        />
      )}
      {busy ? (
        <Busy text={busy} />
      ) : (
        found && (
          <DialogButton disabled={person === undefined} onClick={connect}>
            Connect
          </DialogButton>
        )
      )}
    </>
  );
};

const Connected: FC<{ onLeft: () => void }> = ({ onLeft }) => {
  const { found, error, reload } = useWorlds();
  const { moves } = useMoves(reload);
  const { busy, run } = useTask();
  const { data: me, reload: reloadMe } = useLoad(async () => cloud.me(await steamReady()));

  const setAccount = () =>
    run("Asking Mojang", async () => {
      const name = await prompt("Your Minecraft name", "The one you play with on this Deck.", false, me?.account?.name);
      if (!name?.trim()) return;
      await cloud.setAccount(await steamReady(), name);
      await reloadMe();
    });
  const power = (w: CloudWorld, action: Action) =>
    run(ACTIONS[action], async () => {
      if (action !== "start" && !(await confirm(`${ACTIONS[action]}: ${w.name}?`, "Anyone playing gets disconnected.", ACTIONS[action])))
        return;
      await cloud.power(await steamReady(), w.id, action);
      await reload();
    });
  const bringBack = (w: CloudWorld) =>
    run("Asking doodcraft", async () => {
      const sure = await confirm(
        `Copy ${w.name} to this Deck?`,
        "You get your own copy in a new instance, to play without internet. The online world stays, and what you build in one does not show up in the other. Keep the Deck awake meanwhile.",
        "Copy",
      );
      if (!sure) return;
      const made = await cloud.bringBack(await steamReady(), w.id);
      await syncLibrary();
      toast(made.name, "Added to your library");
    });
  const leave = () =>
    run("Disconnecting", async () => {
      if (!(await confirm("Disconnect from doodcraft?", "Your worlds stay where they are.", "Disconnect"))) return;
      await cloud.unpair(await steamReady());
      onLeft();
    });

  if (found && !found.signedIn) {
    return (
      <>
        <Note>Doodcraft signed this Deck out.</Note>
        <DialogButton onClick={onLeft}>Connect again</DialogButton>
      </>
    );
  }
  return (
    <>
      {busy && <Busy text={busy} />}
      {error && <Note>{error}</Note>}
      {!found && !error && <Busy text="Looking at worlds" />}
      {found && !found.reachable && <Note>The game host is not answering.</Note>}
      {me && !me.account && <Note>Add your Minecraft account below. Without it, no world lets you in.</Note>}
      <MoveNotes moves={moves} />
      {found?.reachable && !found.worlds.length && <Note>No worlds yet. Move one from an instance's Worlds tab.</Note>}
      {found?.worlds.map((w) => (
        <Field key={w.id} label={w.name} description={wrongVersion(w) ?? describe(w)}>
          <Focusable style={{ display: "flex", gap: 8 }}>
            {JOINABLE.includes(w.status) && (
              <DialogButton
                style={{ minWidth: 0 }}
                disabled={!!busy || !w.address || !w.fits}
                onClick={() => run(w.instance ? "Starting" : "Getting the game ready", () => join(w))}
              >
                {w.instance ? "Play" : "Get and play"}
              </DialogButton>
            )}
            {w.actions.map((a) => (
              <DialogButton key={a} style={{ minWidth: 0 }} disabled={!!busy} onClick={() => power(w, a)}>
                {ACTIONS[a] ?? a}
              </DialogButton>
            ))}
            {w.canExport && (
              <DialogButton style={{ minWidth: 0 }} disabled={!!busy} onClick={() => bringBack(w)}>
                Copy to Deck
              </DialogButton>
            )}
          </Focusable>
        </Field>
      ))}
      {me && (
        <Field label="Minecraft account" description={me.account?.name ?? "Not added yet"}>
          <DialogButton disabled={!!busy} onClick={setAccount}>
            {me.account ? "Change" : "Add"}
          </DialogButton>
        </Field>
      )}
      <Field label={me ? `Connected as ${me.name}` : "Connected"}>
        <DialogButton disabled={!!busy} onClick={leave}>
          Disconnect
        </DialogButton>
      </Field>
    </>
  );
};

export const DoodcraftPage: FC = () => {
  const { data, error, reload } = useLoad(async () => ({ as: await cloud.status(await steamReady()) }));
  return (
    <Page title="Doodcraft">
      {error && <Note>{error}</Note>}
      {!data && !error && <Busy text="Loading" />}
      {data && (data.as ? <Connected onLeft={reload} /> : <Connect onDone={reload} />)}
    </Page>
  );
};
