# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""What the numbers of a LinkedIn post are worth, and from when they count on the leaderboard."""

# Python imports
from bisect import bisect_right
from datetime import timedelta
from zoneinfo import ZoneInfo

# Django imports
from django.utils import timezone

# Weeks start on Monday in Nepal, and the leaderboard gets its new numbers in the morning there
NEPAL = ZoneInfo("Asia/Kathmandu")
# The ages at which a post is measured
DAY_1, DAY_7 = timedelta(days=1), timedelta(days=7)

# A post reaches a level with at least this many impressions, or this engagement rate in percent. The settings have
# the points: one number for posts below the first level, then one per level.
IMPRESSION_LEVELS = (100, 500, 1_000, 2_500, 5_000)
ENGAGEMENT_LEVELS = (2, 4, 6)
# With fewer impressions, one like would already be a high rate
MIN_ENGAGEMENT_IMPRESSIONS = 100


def points_for(counts, settings):
    """The points for the impressions and for the engagement of one post."""
    impressions = counts["impressions"]
    interactions = counts["likes"] + counts["comments"] + counts["shares"]
    impression_points = settings.impression_points[bisect_right(IMPRESSION_LEVELS, impressions)]
    if impressions < MIN_ENGAGEMENT_IMPRESSIONS:
        return impression_points, 0
    # Whole numbers, so that exactly 2 % is never a little less
    level = sum(interactions * 100 >= percent * impressions for percent in ENGAGEMENT_LEVELS)
    return impression_points, settings.engagement_points[level]


def last_time(hour, now):
    """The last time it was this hour in Nepal."""
    now = now.astimezone(NEPAL)
    moment = now.replace(hour=hour, minute=0, second=0, microsecond=0)
    return moment if moment <= now else moment - timedelta(days=1)


def last_refresh(settings, now=None):
    """When the leaderboard last got new numbers. The ones that were read later count from the next time on."""
    refresh = last_time(settings.refresh_hour, now or timezone.now())
    # With a later hour, the last time can be further back than what the board already showed
    return max(refresh, settings.refreshed_before_change or refresh)


def earned_points(post, refreshed_at):
    """
    The points of a post on the leaderboard: (impressions, engagement, status). They are None while there are no
    numbers. The first numbers are provisional, the ones of day 7 are final.
    """
    if post is None:
        return None, None, "not_connected"
    if post.published_at + DAY_7 < post.page.tracked_since:
        # LinkedIn only has today's numbers, and all posts are measured at the same age
        return None, None, "not_measured"
    if post.day7_read_at and post.day7_read_at <= refreshed_at:
        return post.day7_impression_points, post.day7_engagement_points, "final"
    if post.day1_read_at and post.day1_read_at <= refreshed_at:
        return post.day1_impression_points, post.day1_engagement_points, "provisional"
    return None, None, "waiting"
