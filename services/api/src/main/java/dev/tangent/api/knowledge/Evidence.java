package dev.tangent.api.knowledge;

import java.util.Locale;

/** Something that happened between a person and a concept, and says something about what they know. */
public enum Evidence {

	/** "Know it" on a card or in onboarding. */
	SAYS_KNOWN,
	/** "New to me" in onboarding. */
	SAYS_NEW,
	/** Its card was on screen. */
	VIEWED,
	/** Its card was swiped away too fast to read. */
	SKIPPED,
	/** They finished a trail it was in. */
	FINISHED,
	/** They opened the article, or the video, paper or object about it. */
	READ;

	String kind() {
		return name().toLowerCase(Locale.ROOT);
	}

	static Evidence of(String kind) {
		return valueOf(kind.toUpperCase(Locale.ROOT));
	}
}
