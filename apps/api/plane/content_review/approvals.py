# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""What an approval means later on. This module only depends on the models, so that everything else can use it."""

# Module imports
from .models import ReviewDecision


def get_kept_score(reviews):
    """
    The score that work keeps when it comes back after its approval, so that the same piece is never scored twice. None
    when it needs a score. `reviews` are all reviews of the work item, the newest first.
    """
    scored = next((review for review in reviews if not review.is_check), None)
    return scored.score if scored and scored.decision == ReviewDecision.APPROVED else None
