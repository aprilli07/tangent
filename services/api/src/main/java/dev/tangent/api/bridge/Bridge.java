package dev.tangent.api.bridge;

/**
 * "Why this connects" text for one hop of a trail, from {@code srcId} to {@code dstId}.
 *
 * @param status {@code ready} (text set), {@code none} (the two summaries don't support a
 *        connection, so the card shows no bridge) or {@code pending} (not generated yet: fetch
 *        {@code GET /api/bridges?src=&dst=}, which waits for it)
 */
public record Bridge(long srcId, long dstId, String status, String text) {

	public static Bridge pending(long srcId, long dstId) {
		return new Bridge(srcId, dstId, "pending", null);
	}

	public static Bridge of(long srcId, long dstId, String text) {
		return new Bridge(srcId, dstId, text == null ? "none" : "ready", text);
	}
}
