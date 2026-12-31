/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { useCallback, useEffect, useRef, useState } from "react";
// services
import type { TPostContent, TPostDraft } from "@/services/content-review.service";

/** LinkedIn's own limit. */
export const MAX_POST_TEXT = 3000;
const SAVE_DELAY = 1000;

/** `conflict` means that someone else saved another version in the meantime. */
export type TSaveStatus = "saved" | "unsaved" | "saving" | "failed" | "conflict";

export const countCharacters = (text: string): number => Array.from(text).length;

const getContent = (draft: TPostDraft): TPostContent => ({
  text: draft.text,
  attachment: draft.attachment,
  files: draft.files,
  link_url: draft.link_url,
  link_title: draft.link_title,
  link_description: draft.link_description,
});

type Props = {
  draft: TPostDraft;
  /** Reads what is stored now. */
  reload: () => Promise<TPostDraft | undefined>;
  /** Stores the content, unless `baseVersion` is not the stored version any more. */
  save: (content: TPostContent, baseVersion: string) => Promise<unknown>;
};

/** Saves the post a moment after each change, and when the editor closes. Never overwrites the work of someone else. */
export const usePostAutosave = (props: Props) => {
  const { draft, reload, save } = props;
  // states
  const [content, setContent] = useState<TPostContent>(() => getContent(draft));
  const [status, setStatus] = useState<TSaveStatus>("saved");
  // refs
  // what a request that is still running, or an upload, needs to know after the next render
  const session = useRef({
    latest: content,
    saved: content,
    version: draft.version,
    running: undefined as Promise<boolean> | undefined,
    hasConflict: false,
    timer: undefined as number | undefined,
  });

  const saveAll = useCallback(async (): Promise<boolean> => {
    const current = session.current;
    // there can be new changes by the time a request ends
    while (
      current.latest !== current.saved &&
      !current.hasConflict &&
      countCharacters(current.latest.text) <= MAX_POST_TEXT
    ) {
      const sent = current.latest;
      setStatus("saving");
      try {
        // oxlint-disable-next-line no-await-in-loop -- each request needs the version that the one before it returned
        const next = (await save(sent, current.version)) as TPostDraft;
        current.version = next.version;
        current.saved = sent;
        setStatus(current.latest === sent ? "saved" : "unsaved");
      } catch (error) {
        const code = (error as { code?: string } | undefined)?.code;
        current.hasConflict = code === "draft_changed";
        setStatus(current.hasConflict ? "conflict" : "failed");
        return false;
      }
    }
    return current.latest === current.saved;
  }, [save]);

  /** Save now. Tells whether everything is stored. */
  const flush = useCallback((): Promise<boolean> => {
    const current = session.current;
    window.clearTimeout(current.timer);
    current.running ??= saveAll().finally(() => {
      current.running = undefined;
    });
    return current.running;
  }, [saveAll]);

  const change = useCallback(
    (update: (content: TPostContent) => Partial<TPostContent>) => {
      const current = session.current;
      current.latest = { ...current.latest, ...update(current.latest) };
      setContent(current.latest);
      if (!current.hasConflict) setStatus("unsaved");
      window.clearTimeout(current.timer);
      current.timer = window.setTimeout(flush, SAVE_DELAY);
    },
    [flush]
  );

  /** After a conflict, go on with the version of the other person or with the own one. */
  const resolve = async (keepMine: boolean) => {
    const current = session.current;
    const newest = await reload();
    if (!newest) return;
    current.version = newest.version;
    current.hasConflict = false;
    if (keepMine) {
      await flush();
      return;
    }
    current.latest = getContent(newest);
    current.saved = current.latest;
    setContent(current.latest);
    setStatus("saved");
  };

  useEffect(
    () => () => {
      void flush();
    },
    [flush]
  );

  // closing the browser tab does not wait for a request
  useEffect(() => {
    if (status === "saved") return;
    const handleLeave = (event: BeforeUnloadEvent) => event.preventDefault();
    window.addEventListener("beforeunload", handleLeave);
    return () => window.removeEventListener("beforeunload", handleLeave);
  }, [status]);

  return { change, content, flush, resolve, status };
};
