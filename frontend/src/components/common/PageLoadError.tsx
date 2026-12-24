import React, { useEffect, useState } from "react";
import { RightPanel } from "../shell/RightPanel";
import { Button, Card } from "../ui";

interface PageLoadErrorBoundaryProps {
  /** Changing this value clears a previous load error (for example when the user switches tabs). */
  resetKey?: string;
  /** Show the error in the slide-over panel on phones instead of beside the page. */
  panel?: { title: string; onClose: () => void };
  children: React.ReactNode;
}

interface PageLoadErrorBoundaryState {
  error: Error | null;
}

async function serverAnswers(): Promise<boolean> {
  try {
    await fetch("/api/auth/status");
    return true;
  } catch {
    return false;
  }
}

/** Says why the page's files are missing: the server is away, or they were replaced. */
const PageLoadErrorCard: React.FC<{ inPanel: boolean }> = ({ inPanel }) => {
  const [away, setAway] = useState(false);
  const [checking, setChecking] = useState(false);
  useEffect(() => {
    let gone = false;
    void serverAnswers().then((answers) => {
      if (!gone) setAway(!answers);
    });
    return () => {
      gone = true;
    };
  }, []);
  // A browser can remember that a file didn't load, so only a reload gets it for certain. Without
  // the server a reload would lose the app too.
  const tryAgain = async () => {
    setChecking(true);
    const answers = await serverAnswers();
    setChecking(false);
    setAway(!answers);
    if (answers) window.location.reload();
  };
  return (
    <Card
      role="alert"
      className={`p-6 space-y-3 text-center ${inPanel ? "" : "max-w-xl mx-auto"}`}
    >
      <h2 className="text-lg font-semibold text-ink">
        {away ? "Chavanni can't be reached" : "This page could not be loaded"}
      </h2>
      <p className="text-base text-ink-muted leading-relaxed">
        {away
          ? "Check that the server is running, then try again."
          : "The connection may have dropped, or an update replaced the app files while this tab was open. Reload the page to continue."}
      </p>
      <Button variant="primary" loading={checking} onClick={() => void tryAgain()}>
        {away ? "Try again" : "Reload page"}
      </Button>
    </Card>
  );
};

/**
 * Catches a failed page/chunk import (for example an old tab asking for a file an update replaced)
 * and shows a clear message with a reload button instead of a blank screen.
 */
export class PageLoadErrorBoundary extends React.Component<
  PageLoadErrorBoundaryProps,
  PageLoadErrorBoundaryState
> {
  state: PageLoadErrorBoundaryState = { error: null };

  static getDerivedStateFromError(error: Error): PageLoadErrorBoundaryState {
    return { error };
  }

  componentDidCatch(error: Error) {
    console.error("Page failed to load", error);
  }

  componentDidUpdate(prevProps: PageLoadErrorBoundaryProps) {
    if (this.state.error && prevProps.resetKey !== this.props.resetKey) {
      this.setState({ error: null });
    }
  }

  render() {
    if (!this.state.error) return this.props.children;
    const message = <PageLoadErrorCard inPanel={Boolean(this.props.panel)} />;
    if (!this.props.panel) return message;
    return (
      <RightPanel open title={this.props.panel.title} onClose={this.props.panel.onClose}>
        {message}
      </RightPanel>
    );
  }
}
