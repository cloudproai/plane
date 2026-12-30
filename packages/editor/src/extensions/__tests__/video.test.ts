/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { convertHTMLToMarkdown, isCommentEmpty } from "@plane/utils";
import { describe, expect, it, vi } from "vitest";
import { ECustomImageStatus } from "@/extensions/custom-image/types";
import { getEditorContentWithReplacedAssets } from "@/helpers/parser";
import { processAssetDuplication } from "@/helpers/paste-asset";
import {
  convertBase64StringToBinaryData,
  convertHTMLDocumentToAllFormats,
  getAllDocumentFormatsFromDocumentEditorBinaryData,
} from "@/helpers/yjs-utils";

const ASSET_ID = "0f8fad5b-d9cb-469f-a165-70867728950e";
const COPY_ID = "7c9e6679-7425-40de-944b-e07fc1f90ae7";
const HTML = `<p>text</p><video-component id="block" src="${ASSET_ID}" name="demo.mp4"></video-component>`;

const getVideo = (html: string) => new DOMParser().parseFromString(html, "text/html").querySelector("video-component");

describe("video block", () => {
  it.each(["rich", "document"] as const)("stays in the content that the live server converts (%s)", (variant) => {
    const { description_html, description_json } = convertHTMLDocumentToAllFormats({ document_html: HTML, variant });

    expect(getVideo(description_html)?.getAttribute("src")).toBe(ASSET_ID);
    expect(getVideo(description_html)?.getAttribute("name")).toBe("demo.mp4");
    expect(JSON.stringify(description_json)).toContain('"videoComponent"');
  });

  it("stays in a page that is loaded from its stored state", () => {
    const { description_binary } = convertHTMLDocumentToAllFormats({ document_html: HTML, variant: "document" });
    const page = getAllDocumentFormatsFromDocumentEditorBinaryData(
      new Uint8Array(convertBase64StringToBinaryData(description_binary)),
      false
    );

    expect(getVideo(page.contentHTML)?.getAttribute("src")).toBe(ASSET_ID);
  });

  it("gets its own copy of the file when it is pasted", () => {
    const video = getVideo(processAssetDuplication(HTML).processedHtml);

    expect(video?.getAttribute("status")).toBe(ECustomImageStatus.DUPLICATING);
    expect(video?.getAttribute("id")).not.toBe("block");
  });

  it("gets its own copy of the file when the work item is copied", async () => {
    const duplicateAssetService = vi.fn().mockResolvedValue({ [ASSET_ID]: COPY_ID });
    const { description_html } = await getEditorContentWithReplacedAssets({
      descriptionHTML: HTML,
      entityId: "entity",
      entityType: "ISSUE_DESCRIPTION" as never,
      projectId: "project",
      variant: "rich",
      duplicateAssetService,
    });

    expect(duplicateAssetService.mock.calls[0][0].asset_ids).toEqual([ASSET_ID]);
    expect(getVideo(description_html)?.getAttribute("src")).toBe(COPY_ID);
  });

  it("is enough for a comment", () => {
    expect(isCommentEmpty(`<video-component src="${ASSET_ID}"></video-component>`)).toBe(false);
    expect(isCommentEmpty("<p></p>")).toBe(true);
  });

  it("becomes a link in Markdown", () => {
    const markdown = convertHTMLToMarkdown({
      description_html: HTML,
      metaData: {
        file_assets: [{ id: ASSET_ID, name: ASSET_ID, url: "https://example.com/video" }],
        user_mentions: [],
      },
    });

    expect(markdown).toContain("[demo.mp4](https://example.com/video)");
  });
});
