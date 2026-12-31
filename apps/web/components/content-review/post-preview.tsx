/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

// plane imports
import { AnchorButton } from "@makeplane/propel/components/anchor-button";
import { Icon } from "@makeplane/propel/components/icon";
import { FileOutline, GlobeOutline } from "@makeplane/propel/icons";
import { API_BASE_URL } from "@plane/constants";
import { useTranslation } from "@plane/i18n";
import { cn } from "@plane/utils";
// services
import type { TPostContent, TPostFile } from "@/services/content-review.service";

const HASHTAG = /((?<![\p{L}\p{N}_])#[\p{L}\p{N}_]+)/u;

export const getPostFileUrl = (workspaceSlug: string, projectId: string, issueId: string, assetId: string): string =>
  `${API_BASE_URL}/api/workspaces/${workspaceSlug}/projects/${projectId}/issues/${issueId}/post-draft/files/${assetId}/`;

const getHostname = (url: string): string => {
  try {
    return new URL(url).hostname.replace(/^www\./, "");
  } catch {
    return url;
  }
};

type TImagesProps = {
  files: TPostFile[];
  getUrl: (assetId: string) => string;
};

/** LinkedIn shows up to five images at once, and how many more there are. */
function Images({ files, getUrl }: TImagesProps) {
  const shown = files.slice(0, 5);
  const more = files.length - shown.length;

  return (
    <div className={cn("grid gap-0.5", files.length > 1 && "grid-cols-2")}>
      {shown.map((file, index) => (
        <div
          key={file.asset_id}
          className={cn(
            "relative overflow-hidden bg-layer-1",
            index === 0 && files.length % 2 === 1 && "col-span-full"
          )}
        >
          <img
            src={getUrl(file.asset_id)}
            alt={file.alt_text}
            className={cn("w-full object-cover", files.length === 1 ? "max-h-128" : "h-48")}
          />
          {more > 0 && index === shown.length - 1 && (
            <span className="absolute inset-0 grid place-items-center bg-backdrop text-h4-semibold text-on-color">
              +{more}
            </span>
          )}
        </div>
      ))}
    </div>
  );
}

type Props = {
  issueId: string;
  post: TPostContent;
  projectId: string;
  workspaceSlug: string;
};

/** The post as it will look on LinkedIn, for the writer, the reviewer, and whoever publishes it. */
export function PostPreview(props: Props) {
  const { issueId, post, projectId, workspaceSlug } = props;
  // hooks
  const { t } = useTranslation();
  // derived values
  const getUrl = (assetId: string) => getPostFileUrl(workspaceSlug, projectId, issueId, assetId);
  const [file] = post.files;

  return (
    <article
      aria-label={t("content_review.editor.preview")}
      className="max-w-xl overflow-hidden rounded-lg border border-subtle bg-surface-1"
    >
      <p className="p-4 text-body-sm-regular break-words whitespace-pre-wrap text-primary">
        {post.text.trim() ? (
          // every second part is a hashtag
          post.text
            .trimEnd()
            .split(HASHTAG)
            .map((part, index) =>
              index % 2 === 1 ? (
                // oxlint-disable-next-line react/no-array-index-key -- the parts have nothing else that is unique
                <span key={index} className="font-semibold text-accent-primary">
                  {part}
                </span>
              ) : (
                part
              )
            )
        ) : (
          <span className="text-tertiary">{t("content_review.editor.no_text")}</span>
        )}
      </p>
      {post.attachment === "images" && post.files.length > 0 && <Images files={post.files} getUrl={getUrl} />}
      {post.attachment === "video" && file && (
        // oxlint-disable-next-line jsx-a11y/media-has-caption -- LinkedIn gets the file as it is, without captions
        <video controls preload="metadata" src={getUrl(file.asset_id)} className="max-h-128 w-full bg-layer-1" />
      )}
      {post.attachment === "video" && file && (
        <p className="border-t border-subtle bg-layer-1 px-4 py-3 text-body-sm-semibold break-words text-primary">
          {file.alt_text || file.name}
        </p>
      )}
      {post.attachment === "document" && file && (
        <div className="flex items-center gap-3 border-t border-subtle bg-layer-1 p-4">
          <Icon icon={FileOutline} />
          <span className="min-w-0 flex-1">
            <span className="block text-body-sm-semibold break-words text-primary">{file.alt_text || file.name}</span>
            {file.pages !== null && (
              <span className="text-caption-md-regular text-tertiary">
                {t("content_review.editor.pages", { count: file.pages })}
              </span>
            )}
          </span>
          <AnchorButton
            variant="secondary"
            size="sm"
            external
            href={`${getUrl(file.asset_id)}?download=1`}
            label={t("content_review.editor.open_document")}
          />
        </div>
      )}
      {post.attachment === "link" && post.link_url && (
        <a
          href={post.link_url}
          target="_blank"
          rel="noopener noreferrer"
          className="block border-t border-subtle bg-layer-1 hover:bg-layer-1-hover"
        >
          {file && <img src={getUrl(file.asset_id)} alt="" className="max-h-80 w-full object-cover" />}
          <span className="block space-y-0.5 p-4">
            <span className="block text-body-sm-semibold break-words text-primary">
              {post.link_title || t("content_review.editor.no_title")}
            </span>
            {post.link_description && (
              <span className="line-clamp-2 text-caption-md-regular break-words text-secondary">
                {post.link_description}
              </span>
            )}
            <span className="flex items-center gap-1 text-caption-md-regular text-tertiary">
              <Icon icon={GlobeOutline} />
              {getHostname(post.link_url)}
            </span>
          </span>
        </a>
      )}
    </article>
  );
}
