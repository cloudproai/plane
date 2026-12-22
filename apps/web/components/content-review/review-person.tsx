/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { observer } from "mobx-react";
// plane imports
import { useTranslation } from "@plane/i18n";
// components
import { ButtonAvatars } from "@/components/dropdowns/member/avatar";
// hooks
import { useMember } from "@/hooks/store/use-member";

type Props = {
  userId: string | null;
};

/** Avatar and name of a writer or reviewer. */
export const ReviewPerson = observer(function ReviewPerson(props: Props) {
  const { userId } = props;
  // hooks
  const { t } = useTranslation();
  const { getUserDetails } = useMember();
  // derived values
  const name = (userId && getUserDetails(userId)?.display_name) || t("unknown_user");

  return (
    <span className="flex min-w-0 items-center gap-1.5">
      <ButtonAvatars showTooltip userIds={userId} size="xs" />
      <span className="truncate">{name}</span>
    </span>
  );
});
