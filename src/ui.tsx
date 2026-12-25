import { addEventListener, removeEventListener, toaster } from "@decky/api";
import { ConfirmModal, showModal, Spinner, TextField } from "@decky/ui";
import { FC, ReactNode, useCallback, useEffect, useRef, useState } from "react";
import { message } from "./backend";

export { message };

export const toast = (title: string, body: string) => toaster.toast({ title, body });

/** Runs one action at a time, with progress text while it runs and a toast if it fails. */
export function useTask() {
  const [busy, setBusy] = useState<string | null>(null);
  const running = useRef(false);

  useEffect(() => {
    const listener = addEventListener<[text: string]>("progress", (text) => {
      if (running.current) setBusy(text);
    });
    return () => removeEventListener("progress", listener);
  }, []);

  const run = useCallback(async (label: string, action: () => Promise<void>) => {
    if (running.current) return;
    running.current = true;
    setBusy(label);
    try {
      await action();
    } catch (e) {
      toast("Prism Deck", message(e));
    } finally {
      running.current = false;
      setBusy(null);
    }
  }, []);
  return { busy, run };
}

/** Loads data on mount and on demand. */
export function useLoad<T>(load: () => Promise<T>) {
  const [data, setData] = useState<T>();
  const [error, setError] = useState<string>();
  const latest = useRef(load);
  latest.current = load;
  const reload = useCallback(async () => {
    try {
      setData(await latest.current());
      setError(undefined);
    } catch (e) {
      setError(message(e));
    }
  }, []);
  useEffect(() => void reload(), [reload]);
  return { data, error, reload, setData };
}

export const Busy: FC<{ text: string }> = ({ text }) => (
  <div style={{ display: "flex", alignItems: "center", gap: 12, padding: "10px 0" }}>
    <Spinner style={{ width: 24, height: 24, flexShrink: 0 }} />
    <span>{text}</span>
  </div>
);

export const Note: FC<{ children: ReactNode }> = ({ children }) => (
  <div style={{ padding: "8px 0", opacity: 0.8, fontSize: 14 }}>{children}</div>
);

export const Page: FC<{ title: string; children: ReactNode }> = ({ title, children }) => (
  <div style={{ marginTop: 40, height: "calc(100% - 80px)", overflowY: "auto", padding: "16px 48px 48px" }}>
    <h2 style={{ margin: "0 0 12px" }}>{title}</h2>
    {children}
  </div>
);

export const Icon: FC<{ url: string }> = ({ url }) =>
  url ? (
    <img src={url} style={{ width: 32, height: 32, borderRadius: 4, objectFit: "cover" }} />
  ) : (
    <div style={{ width: 32, height: 32, borderRadius: 4, background: "#555" }} />
  );

const PromptModal: FC<{
  title: string;
  description?: string;
  secret?: boolean;
  initial?: string;
  onDone: (value: string | null) => void;
  closeModal?: () => void;
}> = ({ title, description, secret, initial = "", onDone, closeModal }) => {
  const [value, setValue] = useState(initial);
  const finish = (result: string | null) => {
    onDone(result);
    closeModal?.();
  };
  return (
    <ConfirmModal strTitle={title} strDescription={description} onOK={() => finish(value)} onCancel={() => finish(null)}>
      <TextField focusOnMount bIsPassword={secret} value={value} onChange={(e) => setValue(e.target.value)} />
    </ConfirmModal>
  );
};

export const prompt = (title: string, description?: string, secret = false, initial = "") =>
  new Promise<string | null>((resolve) =>
    showModal(<PromptModal title={title} description={description} secret={secret} initial={initial} onDone={resolve} />),
  );

export const confirm = (title: string, description: ReactNode, ok: string) =>
  new Promise<boolean>((resolve) =>
    showModal(
      <ConfirmModal
        strTitle={title}
        strDescription={description}
        strOKButtonText={ok}
        onOK={() => resolve(true)}
        onCancel={() => resolve(false)}
      />,
    ),
  );
