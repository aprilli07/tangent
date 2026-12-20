package dev.tangent.api.trail;

/** Which kinds of media (bits in the order of {@code MediaPicker.KINDS}) each concept has attached. */
@FunctionalInterface
public interface MediaKinds {

	MediaKinds NONE = id -> 0;

	int kinds(long conceptId);
}
