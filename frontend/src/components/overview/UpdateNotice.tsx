import React, { useEffect, useState } from "react";
import type { components } from "../../api/schema";
import { apiJson } from "../../lib/api";
import { Button, Callout, Dialog, buttonClass } from "../ui";
import { Check, Copy } from "../ui/icons";

type UpdateStatus = components["schemas"]["UpdateStatusResponse"];
type Update = components["schemas"]["UpdateDto"];

const LATER_KEY = "chavanni_update_later";
const ASK_AGAIN_MS = 10_000;
const DOCKER_IMAGE_LINE = "CHAVANNI_IMAGE=ghcr.io/shantanugoel/chavanni:latest";

function savedLater(): string | null {
  try {
    return localStorage.getItem(LATER_KEY);
  } catch {
    return null;
  }
}

const INSTALL_STEP: Record<"deb" | "tar", React.ReactNode> = {
  deb: <>Double-click the downloaded file to install it.</>,
  tar: (
    <>
      Extract the downloaded file and run <code className="font-mono-code">./install.sh</code> in it.
    </>
  ),
};

function MacSteps({ update }: { update: Update }) {
  return (
    <div className="space-y-3">
      <ol className="list-decimal space-y-3 pl-5">
        <li>Click the Chavanni icon in the menu bar, at the top of the screen.</li>
        <li>
          Choose <strong>Check for updates…</strong>
        </li>
        <li>
          Choose <strong>Update and restart</strong>. Chavanni closes and opens again by itself.
        </li>
      </ol>
      <p className="text-sm">
        If that doesn't work,{" "}
        <a className="text-accent underline" href={update.download_url ?? update.release_url}>
          download {update.version}
        </a>
        , quit Chavanni and install it over the old one.
      </p>
    </div>
  );
}

function AppSteps({ update, kind }: { update: Update; kind: "deb" | "tar" }) {
  return (
    <ol className="list-decimal space-y-3 pl-5">
      <li>
        <a className={buttonClass("primary", "sm")} href={update.download_url ?? update.release_url}>
          Download {update.version}
        </a>
      </li>
      <li>
        <strong>Quit Chavanni</strong> from its icon in the system tray.
        Closing this page isn't enough.
      </li>
      <li>{INSTALL_STEP[kind]}</li>
      <li>Open Chavanni.</li>
    </ol>
  );
}

function CommandSteps({ update }: { update: Update }) {
  const commands = update.commands.join("\n");
  const [copied, setCopied] = useState<"yes" | "failed" | null>(null);
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(commands);
      setCopied("yes");
    } catch {
      setCopied("failed"); // plain HTTP has no clipboard
    }
  };
  return (
    <div className="space-y-3">
      {update.kind === "docker" ? (
        <>
          <p>
            On the computer that runs Chavanni, go to the folder that has{" "}
            <code className="font-mono-code">docker-compose.yml</code>.
          </p>
          <p>
            <strong>First time only:</strong> make sure the <code className="font-mono-code">.env</code> file
            there has this line, without a # in front:
            <code className="mt-1 block break-all font-mono-code text-sm">{DOCKER_IMAGE_LINE}</code>
          </p>
          <p>Then run this in a terminal in that folder:</p>
        </>
      ) : (
        <p>Stop Chavanni, then run this in a terminal:</p>
      )}
      <pre
        tabIndex={0}
        aria-label="Update commands"
        className="overflow-x-auto rounded-box border border-rule bg-surface-sunken p-3 font-mono-code text-sm"
      >
        {commands}
      </pre>
      <div className="flex items-center gap-2">
        <Button size="sm" icon={copied === "yes" ? <Check /> : <Copy />} onClick={() => void copy()}>
          {copied === "yes" ? "Copied" : "Copy"}
        </Button>
        <span role="status" className="text-sm text-ink-muted">
          {copied === "failed" && "Couldn't copy. Select the text instead."}
        </span>
      </div>
      {update.kind === "docker" ? (
        <p>If you build the image yourself, see the full guide instead.</p>
      ) : (
        <p>Then start Chavanni the way you usually do.</p>
      )}
    </div>
  );
}

/** A line on Summary when a newer Chavanni is out, with the steps for this kind of install. */
export const UpdateNotice: React.FC = () => {
  const [update, setUpdate] = useState<Update | null>(null);
  const [later, setLater] = useState(savedLater);
  const [open, setOpen] = useState(false);

  useEffect(() => {
    let timer: number | undefined;
    let gone = false;
    const ask = async (again: boolean) => {
      try {
        const status = await apiJson<UpdateStatus>("/api/update");
        if (gone) return;
        setUpdate(status.update ?? null);
        if (status.checking && again) timer = window.setTimeout(() => void ask(false), ASK_AGAIN_MS);
      } catch {
        // Not knowing about an update is no reason to bother anyone.
      }
    };
    void ask(true);
    return () => {
      gone = true;
      window.clearTimeout(timer);
    };
  }, []);

  if (!update || update.version === later) return null;

  const dismiss = () => {
    setLater(update.version);
    try {
      localStorage.setItem(LATER_KEY, update.version);
    } catch {
      // Storage is blocked: hidden until the page is loaded again.
    }
  };

  return (
    <>
      <Callout
        title={`Chavanni ${update.version} is available`}
        action={
          <div className="flex flex-wrap justify-end gap-2">
            <Button size="sm" onClick={() => setOpen(true)}>
              How to update
            </Button>
            <Button size="sm" variant="ghost" onClick={dismiss}>
              Later
            </Button>
          </div>
        }
      />
      <Dialog
        open={open}
        onOpenChange={setOpen}
        title={`Update to Chavanni ${update.version}`}
        className="max-w-lg"
        footer={<Button onClick={() => setOpen(false)}>Close</Button>}
      >
        <div className="space-y-4 text-base">
          <p>Your data stays. Chavanni saves a backup before it changes anything.</p>
          {update.kind === "docker" || update.kind === "source" ? (
            <CommandSteps update={update} />
          ) : update.kind === "mac" ? (
            <MacSteps update={update} />
          ) : (
            <AppSteps update={update} kind={update.kind} />
          )}
          <p className="flex flex-wrap gap-x-4 gap-y-1 text-sm">
            <a className="text-accent underline" href={update.release_url} target="_blank" rel="noreferrer">
              What's new
            </a>
            <a className="text-accent underline" href={update.guide_url} target="_blank" rel="noreferrer">
              Full guide
            </a>
          </p>
        </div>
      </Dialog>
    </>
  );
};
