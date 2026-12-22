package dev.tangent.api.feed;

import java.util.List;

/** @param personal whether any of it was chosen for this person */
public record Feed(boolean personal, List<FeedCard> trails) {
}
