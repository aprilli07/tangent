package dev.tangent.api.feed;

import java.util.List;
import java.util.UUID;

/**
 * @param id names this list in the app's feed_view and feed_open events; null if there are no trails yet
 * @param personal whether any of it was chosen for this person
 */
public record Feed(UUID id, boolean personal, List<FeedCard> trails) {
}
