import { DialogButton, Field, ToggleField } from "@decky/ui";
import { FC, useState } from "react";
import { backend, cloud, Instance, LocalWorld } from "./backend";
import { MoveNotes, useMoves } from "./Doodcraft";
import { steamReady } from "./library";
import { Busy, confirm, Note, prompt, toast, useLoad, useTask } from "./ui";

const size = (bytes: number) => (bytes < 1e9 ? `${Math.max(1, Math.round(bytes / 1e6))} MB` : `${(bytes / 1e9).toFixed(1)} GB`);

/** The single-player worlds of an instance, and moving one to doodcraft. */
export const LocalWorlds: FC<{ instance: Instance; task: ReturnType<typeof useTask>; onMoved: () => void }> = ({
  instance,
  task: { busy, run },
  onMoved,
}) => {
  const { data: worlds, error, reload } = useLoad(() => backend.listWorlds(instance.id));
  const { data: signedIn } = useLoad(async () => ({ as: await cloud.status(await steamReady()) }));
  const { data: me, error: meError } = useLoad(async () => {
    const steamId = await steamReady();
    return (await cloud.status(steamId)) ? await cloud.me(steamId) : null;
  });
  const [invited, setInvited] = useState<string[]>([]);
  const { moves, check } = useMoves(() => {
    reload();
    onMoved();
  });

  const move = (world: LocalWorld) =>
    run("Asking doodcraft", async () => {
      const name = await prompt("Name on doodcraft", "Up to 24 letters.", false, [...world.name].slice(0, 24).join(""));
      if (!name?.trim()) return;
      const steamId = await steamReady();
      const plan = await cloud.plan(steamId, instance.id, world.folder, name, invited);
      const left = plan.mods?.leftOut ?? [];
      const missing = plan.players?.notFound ?? [];
      let sent = false;
      try {
        const sure = await confirm(
          `Move ${plan.name} to doodcraft?`,
          <>
            <p>
              {size(world.bytes)} will be copied, so keep the Deck awake. When it works, Play on {instance.name} joins the online
              world. The copy here stays, marked as moved.
            </p>
            {left.length > 0 && (
              <>
                <p>These mods can't go along. Their blocks and items will be gone from the online world for good:</p>
                <ul>
                  {left.map((m) => (
                    <li key={m.file}>
                      {m.file}: {m.why}
                    </li>
                  ))}
                </ul>
              </>
            )}
            {missing.length > 0 && <p>These players were not found: {missing.join(", ")}</p>}
            {plan.other_owner && (
              <p>
                This world was made with a different Minecraft account than the one on doodcraft. Whoever joins with yours may
                start with empty pockets.
              </p>
            )}
            {plan.other_worlds.length > 0 && (
              <p>
                Your other worlds here stay on the Deck: {plan.other_worlds.join(", ")}. To play them, disconnect from the
                server and pick Singleplayer.
              </p>
            )}
          </>,
          left.length ? "Move without them" : "Move",
        );
        if (!sure) return;
        await cloud.send(steamId, plan.id);
        sent = true;
      } finally {
        if (!sent) await cloud.cancel(steamId, plan.id);
      }
      toast(plan.name, "Sent. Doodcraft is building the world now.");
      await check();
    });

  if (error) return <Note>{error}</Note>;
  if (!worlds) return <Busy text="Looking at worlds" />;
  const ready = !!me?.account;
  return (
    <>
      {busy && <Busy text={busy} />}
      <MoveNotes moves={moves} />
      {!worlds.length && <Note>No single-player worlds yet.</Note>}
      {signedIn && !signedIn.as && worlds.length > 0 && (
        <Note>To play a world with others, connect to doodcraft in the plugin's drawer. Then you can move it from here.</Note>
      )}
      {me && !me.account && <Note>Add your Minecraft account on the doodcraft page before moving a world.</Note>}
      {signedIn?.as && meError && <Note>{meError}</Note>}
      {ready &&
        worlds.length > 0 &&
        me.friends.map((f) => (
          <ToggleField
            key={f.uuid}
            label={`Let ${f.name} in`}
            description="For the world you move next."
            checked={invited.includes(f.name)}
            disabled={!!busy}
            onChange={(on) => setInvited((all) => (on ? [...all, f.name] : all.filter((n) => n !== f.name)))}
          />
        ))}
      {worlds.map((w) => (
        <Field key={w.folder} label={w.name} description={`${size(w.bytes)}${w.minecraft ? ` · Minecraft ${w.minecraft}` : ""}`}>
          {ready && (
            <DialogButton disabled={!!busy || moves.some((m) => m.state === "sending")} onClick={() => move(w)}>
              Move to doodcraft
            </DialogButton>
          )}
        </Field>
      ))}
    </>
  );
};
