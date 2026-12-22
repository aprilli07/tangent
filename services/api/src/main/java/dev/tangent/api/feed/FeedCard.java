package dev.tangent.api.feed;

import java.util.List;
import java.util.UUID;

/**
 * A trail on the start screen, ready to open at /trail/{trailId}.
 *
 * @param reason why it's here, worded for the reader
 * @param stops titles of the steps after the first
 */
public record FeedCard(UUID trailId, String title, String reason, List<String> stops, String thumbnailUrl) {
}
