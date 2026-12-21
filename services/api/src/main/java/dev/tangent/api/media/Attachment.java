package dev.tangent.api.media;

/**
 * A video, paper or museum object shown on a trail step.
 *
 * @param kind {@code video}, {@code paper} or {@code object}
 * @param url the item's own page: open it there (YouTube videos may only be watched on YouTube or
 *        in its embedded player)
 * @param mediaUrl a thumbnail or image; null for papers
 * @param attribution who made or holds it, as the source asks to be credited
 * @param confidence how sure the linker is that the item is about the step's concept, 0–1
 */
public record Attachment(long contentId, long conceptId, String source, String kind, String title,
		String description, String url, String mediaUrl, String license, String attribution, double confidence) {
}
